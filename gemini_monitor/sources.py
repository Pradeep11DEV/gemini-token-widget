"""Incremental log discovery, parsing, and real-time aggregation for Gemini models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import glob
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

from .models import (
    HourlyBucket,
    ModelSummary,
    ProjectSummary,
    SessionMetadata,
    SessionSummary,
    TokenBucket,
    TokenEvent,
    UsageSnapshot,
    WindowedMetrics,
    format_model_name,
    parse_timestamp,
)


ANTIGRAVITY_VARIANTS = ("antigravity", "antigravity-cli", "antigravity-ide")
_PBTXT_TITLE_RE = re.compile(r'title\s*:\s*"((?:[^"\\]|\\.)*)"')
_USER_REQ_RE = re.compile(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", re.DOTALL)


def _any_basename(path_str: str) -> str:
    """Return final folder/file component across both Windows and POSIX separators."""
    trimmed = (path_str or "").strip().rstrip("\\/")
    if not trimmed:
        return ""
    return re.split(r"[\\/]", trimmed)[-1] or trimmed


def _decode_workspace_uri(raw_uri: str) -> Tuple[str, str]:
    """Extract (project_name, clean_path) from workspace_uris field."""
    text = (raw_uri or "").strip()
    if not text:
        return "", ""
    candidates: List[str] = []
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                candidates = [str(x).strip() for x in parsed if str(x).strip()]
        except json.JSONDecodeError:
            pass
    if not candidates:
        candidates = [part.strip() for part in text.split(",") if part.strip()]
    if not candidates:
        return "", ""

    first = candidates[0]
    if first.startswith("file://"):
        parsed_uri = urlparse(first)
        path_str = unquote(parsed_uri.path or "")
        # Windows file:///d:/foo -> d:/foo
        if len(path_str) >= 3 and path_str[0] == "/" and path_str[2] == ":":
            path_str = path_str[1:]
        clean_path = os.path.normpath(path_str) if path_str else first
    else:
        clean_path = os.path.normpath(unquote(first))

    name = _any_basename(clean_path) or clean_path
    return name, clean_path


def _clean_user_prompt_title(content: object) -> str:
    """Derive a compact fallback session title from the first USER_INPUT content."""
    if not isinstance(content, str):
        return ""
    m = _USER_REQ_RE.search(content)
    snippet = m.group(1) if m else content
    # Strip remaining XML-like tags
    snippet = re.sub(r"<[^>]+>", " ", snippet)
    line = " ".join(snippet.split()).strip()
    if not line:
        return ""
    return (line[:58] + "...") if len(line) > 61 else line


def _safe_int(value: object) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


@dataclass
class _TranscriptFileCache:
    """Cached parse state for an append-only Antigravity transcript.jsonl file."""

    mtime_ns: int = 0
    size: int = 0
    byte_offset: int = 0
    events: List[TokenEvent] = field(default_factory=list)
    fallback_title: str = ""
    last_mtime_sec: float = 0.0


@dataclass
class _CliFileCache:
    """Cached parse state for a Gemini CLI chat session file."""

    mtime_ns: int = 0
    size: int = 0
    events: List[TokenEvent] = field(default_factory=list)
    last_mtime_sec: float = 0.0
    fallback_title: str = ""


class UsageDataEngine:
    """Watches local Antigravity and Gemini CLI logs incrementally and produces usage snapshots."""

    def __init__(self, gemini_root: Optional[Path] = None) -> None:
        self.gemini_root = Path(gemini_root) if gemini_root else (Path.home() / ".gemini")
        self._transcript_cache: Dict[str, _TranscriptFileCache] = {}
        self._cli_cache: Dict[str, _CliFileCache] = {}
        self._db_mtimes: Dict[str, Tuple[int, int, int, int]] = {}
        self._db_metadata: Dict[str, SessionMetadata] = {}
        self._annotations_cache: Dict[str, Tuple[int, str]] = {}
        self._projects_json_sig: Tuple[int, int] = (0, 0)
        self._cli_projects_by_slug: Dict[str, str] = {}
        self._last_total_by_mode: Dict[str, int] = {}

    def _discover_antigravity_dirs(self) -> List[Path]:
        found: List[Path] = []
        for variant in ANTIGRAVITY_VARIANTS:
            p = self.gemini_root / variant
            if p.is_dir():
                found.append(p)
        return found

    def _refresh_projects_json(self) -> None:
        proj_file = self.gemini_root / "projects.json"
        if not proj_file.is_file():
            self._cli_projects_by_slug.clear()
            return
        try:
            st = proj_file.stat()
        except OSError:
            return
        sig = (st.st_mtime_ns, st.st_size)
        if sig == self._projects_json_sig:
            return
        try:
            data = json.loads(proj_file.read_text(encoding="utf-8"))
            mapping = data.get("projects", {})
            if isinstance(mapping, dict):
                self._cli_projects_by_slug = {
                    str(slug): str(path) for path, slug in mapping.items() if slug
                }
            self._projects_json_sig = sig
        except (OSError, json.JSONDecodeError):
            pass

    def _refresh_antigravity_db(self, ag_dir: Path) -> None:
        db_path = ag_dir / "conversation_summaries.db"
        if not db_path.is_file():
            return
        wal_path = Path(str(db_path) + "-wal")
        try:
            db_st = db_path.stat()
            wal_st = wal_path.stat() if wal_path.is_file() else None
            sig = (
                db_st.st_mtime_ns,
                db_st.st_size,
                wal_st.st_mtime_ns if wal_st else 0,
                wal_st.st_size if wal_st else 0,
            )
        except OSError:
            return
        key = str(db_path)
        if self._db_mtimes.get(key) == sig:
            return

        uri = f"file:{db_path.as_posix()}?mode=ro"
        conn: Optional[sqlite3.Connection] = None
        try:
            conn = sqlite3.connect(uri, uri=True, timeout=0.5)
            cur = conn.cursor()
            rows = cur.execute(
                """
                SELECT conversation_id, title, preview, workspace_uris, status,
                       project_id, parent_conversation_id, not_fully_idle,
                       last_modified_time, app_data_dir
                FROM conversation_summaries
                """
            ).fetchall()
            source_name = ag_dir.name
            for row in rows:
                (
                    conv_id,
                    title,
                    preview,
                    workspace_uris,
                    status,
                    project_id,
                    parent_id,
                    not_fully_idle,
                    last_modified,
                    app_data_dir,
                ) = row
                if not conv_id:
                    continue
                proj_name, proj_path = _decode_workspace_uri(workspace_uris)
                if not proj_name:
                    pid = (project_id or "").strip()
                    if pid and pid != "outside-of-project":
                        proj_name = pid
                        proj_path = pid
                    else:
                        proj_name = "Outside Project"
                        proj_path = "Standalone / Global"
                clean_title = (title or "").strip() or (preview or "").strip()
                is_active = bool(not_fully_idle) or ("RUNNING" in str(status or "").upper())
                self._db_metadata[conv_id] = SessionMetadata(
                    session_id=conv_id,
                    source=app_data_dir or source_name,
                    title=clean_title,
                    project_id=(project_id or "").strip() or "outside-of-project",
                    project_name=proj_name,
                    project_path=proj_path,
                    parent_session_id=(parent_id or "").strip(),
                    root_session_id=conv_id,
                    is_active=is_active,
                    status=str(status or ""),
                    last_updated=parse_timestamp(last_modified),
                )
            self._db_mtimes[key] = sig
        except sqlite3.Error:
            # Keep previous metadata if SQLite is momentarily locked
            pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except sqlite3.Error:
                    pass

    def _read_annotation_title(self, ag_dir: Path, conv_id: str) -> str:
        pbtxt = ag_dir / "annotations" / f"{conv_id}.pbtxt"
        if not pbtxt.is_file():
            return ""
        try:
            mtime_ns = pbtxt.stat().st_mtime_ns
        except OSError:
            return ""
        key = str(pbtxt)
        cached = self._annotations_cache.get(key)
        if cached and cached[0] == mtime_ns:
            return cached[1]
        try:
            text = pbtxt.read_text(encoding="utf-8", errors="ignore")
            m = _PBTXT_TITLE_RE.search(text)
            title = m.group(1).encode("utf-8").decode("unicode_escape") if m else ""
        except (OSError, UnicodeDecodeError):
            title = ""
        self._annotations_cache[key] = (mtime_ns, title)
        return title

    def _parse_transcript_line(
        self,
        raw_line: bytes,
        source_name: str,
        session_id: str,
        cache: _TranscriptFileCache,
    ) -> Optional[TokenEvent]:
        text = raw_line.decode("utf-8", errors="ignore").strip()
        if not text:
            return None
        try:
            obj = json.loads(text)
        except json.JSONDecodeError:
            return None
        if not isinstance(obj, dict):
            return None

        if not cache.fallback_title and obj.get("type") == "USER_INPUT":
            cache.fallback_title = _clean_user_prompt_title(obj.get("content"))

        has_tokens = any(
            k in obj for k in ("input_tokens", "output_tokens", "cache_read_tokens")
        )
        if not has_tokens:
            return None

        ts = parse_timestamp(obj.get("created_at"))
        if ts is None:
            return None

        raw_model = obj.get("model")
        model_id = str(raw_model).strip() if raw_model else "untagged-legacy"
        if not model_id:
            model_id = "untagged-legacy"

        return TokenEvent(
            source=source_name,
            session_id=session_id,
            root_session_id=session_id,
            model_id=model_id,
            timestamp=ts,
            input_tokens=_safe_int(obj.get("input_tokens")),
            cache_read_tokens=_safe_int(obj.get("cache_read_tokens")),
            output_tokens=_safe_int(obj.get("output_tokens")),
            step_type=str(obj.get("type") or "MODEL"),
        )

    def _sync_antigravity_transcripts(self, ag_dir: Path) -> int:
        brain_dir = ag_dir / "brain"
        if not brain_dir.is_dir():
            return 0
        pattern = str(brain_dir / "*" / ".system_generated" / "logs" / "transcript.jsonl")
        paths = glob.glob(pattern)
        source_name = ag_dir.name
        for path_str in paths:
            p = Path(path_str)
            session_id = p.parents[2].name
            try:
                st = p.stat()
            except OSError:
                continue
            cache = self._transcript_cache.get(path_str)
            if cache is None:
                cache = _TranscriptFileCache()
                self._transcript_cache[path_str] = cache

            cache.last_mtime_sec = st.st_mtime
            if st.st_mtime_ns == cache.mtime_ns and st.st_size == cache.size:
                continue

            # If file was truncated or rewritten, start fresh
            if st.st_size < cache.byte_offset:
                cache.byte_offset = 0
                cache.events.clear()
                cache.fallback_title = ""

            try:
                with p.open("rb") as f:
                    f.seek(cache.byte_offset)
                    chunk = f.read()
                if chunk:
                    last_nl = chunk.rfind(b"\n")
                    if last_nl >= 0:
                        complete_bytes = chunk[: last_nl + 1]
                        cache.byte_offset += len(complete_bytes)
                        for raw_line in complete_bytes.splitlines():
                            ev = self._parse_transcript_line(
                                raw_line, source_name, session_id, cache
                            )
                            if ev is not None:
                                cache.events.append(ev)
                cache.mtime_ns = st.st_mtime_ns
                cache.size = st.st_size
            except OSError:
                continue
        return len(paths)

    def _parse_cli_message_list(
        self,
        messages: object,
        session_id: str,
        fallback_ts: datetime,
    ) -> Tuple[List[TokenEvent], str]:
        events: List[TokenEvent] = []
        fallback_title = ""
        if not isinstance(messages, list):
            return events, fallback_title
        for msg in messages:
            if not isinstance(msg, dict):
                continue
            msg_type = str(msg.get("type") or "").lower()
            if not fallback_title and msg_type == "user":
                content = msg.get("content") or msg.get("text") or msg.get("message")
                if isinstance(content, list):
                    content = " ".join(
                        str(item.get("text", "")) if isinstance(item, dict) else str(item)
                        for item in content
                    )
                fallback_title = _clean_user_prompt_title(content)

            tokens = msg.get("tokens")
            if not isinstance(tokens, dict):
                continue
            ts = parse_timestamp(msg.get("timestamp")) or fallback_ts
            raw_model = msg.get("model")
            model_id = str(raw_model).strip() if raw_model else "gemini-cli-untagged"
            cached = _safe_int(tokens.get("cached"))
            inp = _safe_int(tokens.get("input"))
            # Gemini CLI records either fresh input or total prompt input + cached;
            # keep exact input/cached/output/thought/tool fields cleanly.
            if inp >= cached and tokens.get("total") is not None:
                tot = _safe_int(tokens.get("total"))
                out_plus_misc = (
                    _safe_int(tokens.get("output"))
                    + _safe_int(tokens.get("thought"))
                    + _safe_int(tokens.get("tool"))
                )
                # If total == input + output (+ thought/tool), then cached is a subset of input.
                if tot == inp + out_plus_misc and cached > 0:
                    inp = max(0, inp - cached)

            events.append(
                TokenEvent(
                    source="gemini-cli",
                    session_id=session_id,
                    root_session_id=session_id,
                    model_id=model_id,
                    timestamp=ts,
                    input_tokens=inp,
                    cache_read_tokens=cached,
                    output_tokens=_safe_int(tokens.get("output")),
                    thought_tokens=_safe_int(tokens.get("thought")),
                    tool_tokens=_safe_int(tokens.get("tool")),
                    step_type="GEMINI_CLI",
                )
            )
        return events, fallback_title

    def _sync_gemini_cli_logs(self) -> int:
        tmp_dir = self.gemini_root / "tmp"
        if not tmp_dir.is_dir():
            return 0
        self._refresh_projects_json()
        patterns = [
            str(tmp_dir / "*" / "chats" / "*.jsonl"),
            str(tmp_dir / "*" / "chats" / "*.json"),
        ]
        paths: List[str] = []
        for pat in patterns:
            paths.extend(glob.glob(pat))

        for path_str in paths:
            p = Path(path_str)
            project_slug = p.parents[1].name
            try:
                st = p.stat()
            except OSError:
                continue
            cache = self._cli_cache.get(path_str)
            if cache is None:
                cache = _CliFileCache()
                self._cli_cache[path_str] = cache
            cache.last_mtime_sec = st.st_mtime
            if st.st_mtime_ns == cache.mtime_ns and st.st_size == cache.size:
                continue

            fallback_ts = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
            session_id = f"cli:{project_slug}:{p.stem}"
            events: List[TokenEvent] = []
            fallback_title = ""
            try:
                raw = p.read_text(encoding="utf-8", errors="ignore")
                if p.suffix.lower() == ".json":
                    data = json.loads(raw)
                    if isinstance(data, dict):
                        sid = str(data.get("sessionId") or p.stem)
                        session_id = f"cli:{project_slug}:{sid}"
                        events, fallback_title = self._parse_cli_message_list(
                            data.get("messages"), session_id, fallback_ts
                        )
                else:
                    state: Dict[str, object] = {}
                    flat_messages: List[dict] = []
                    for line in raw.splitlines():
                        line = line.strip()
                        if not line:
                            continue
                        try:
                            obj = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if not isinstance(obj, dict):
                            continue
                        if "$set" in obj and isinstance(obj["$set"], dict):
                            state.update(obj["$set"])
                        elif "messages" in obj and isinstance(obj["messages"], list):
                            state.update(obj)
                        elif "sessionId" in obj and "kind" in obj:
                            state.update(obj)
                        elif "tokens" in obj:
                            flat_messages.append(obj)
                    sid = str(state.get("sessionId") or p.stem)
                    session_id = f"cli:{project_slug}:{sid}"
                    if isinstance(state.get("messages"), list):
                        events, fallback_title = self._parse_cli_message_list(
                            state["messages"], session_id, fallback_ts
                        )
                    elif flat_messages:
                        events, fallback_title = self._parse_cli_message_list(
                            flat_messages, session_id, fallback_ts
                        )

                # Attach CLI session metadata
                proj_path = self._cli_projects_by_slug.get(project_slug, project_slug)
                proj_name = _any_basename(proj_path) or project_slug
                self._db_metadata[session_id] = SessionMetadata(
                    session_id=session_id,
                    source="gemini-cli",
                    title=fallback_title or p.stem,
                    project_id=project_slug,
                    project_name=proj_name,
                    project_path=proj_path,
                    root_session_id=session_id,
                    is_active=(time.time() - st.st_mtime) <= 60.0,
                    status="CLI_ACTIVE" if (time.time() - st.st_mtime) <= 60.0 else "CLI_IDLE",
                    last_updated=fallback_ts,
                )
                cache.events = events
                cache.fallback_title = fallback_title
                cache.mtime_ns = st.st_mtime_ns
                cache.size = st.st_size
            except (OSError, json.JSONDecodeError):
                continue
        return len(paths)

    def _resolve_root_session_id(self, session_id: str) -> str:
        seen = set()
        cur = session_id
        while cur in self._db_metadata and cur not in seen:
            seen.add(cur)
            parent = self._db_metadata[cur].parent_session_id
            if not parent or parent == cur:
                break
            cur = parent
        return cur

    def sync(self) -> int:
        """Scan and incrementally parse all local Gemini log sources. Returns watched file count."""
        watched = 0
        for ag_dir in self._discover_antigravity_dirs():
            self._refresh_antigravity_db(ag_dir)
            watched += self._sync_antigravity_transcripts(ag_dir)
        watched += self._sync_gemini_cli_logs()
        return watched

    def build_snapshot(
        self,
        last_hours: float = 6.0,
        metric_mode: str = "all",
        group_subagents: bool = True,
        show_untagged: bool = True,
        now: Optional[datetime] = None,
    ) -> UsageSnapshot:
        """Sync incremental logs and aggregate Total, Today, and Last-X-Hours views."""
        watched_files = self.sync()
        ag_dirs = self._discover_antigravity_dirs()

        now_utc = (now.astimezone(timezone.utc) if now else datetime.now(timezone.utc))
        now_local = now_utc.astimezone()
        local_midnight = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
        today_start_utc = local_midnight.astimezone(timezone.utc)
        last_x_start_utc = now_utc - timedelta(hours=float(last_hours))

        overall = WindowedMetrics()
        model_map: Dict[str, ModelSummary] = {}
        session_map: Dict[str, SessionSummary] = {}
        project_map: Dict[str, ProjectSummary] = {}

        # Hourly timeline for the last 24 hours (or up to min(48, max(24, ceil(last_hours))))
        chart_hours = int(min(48, max(24, int(last_hours) if last_hours <= 48 else 24)))
        current_hour_local = now_local.replace(minute=0, second=0, microsecond=0)
        hourly_buckets: List[HourlyBucket] = []
        hour_index: Dict[datetime, HourlyBucket] = {}
        for offset in range(chart_hours - 1, -1, -1):
            h_start = current_hour_local - timedelta(hours=offset)
            bucket = HourlyBucket(label=h_start.strftime("%H:%M"), start_local=h_start)
            hourly_buckets.append(bucket)
            hour_index[h_start] = bucket

        # Map session_id -> file freshness for LIVE status
        session_recent_mtime: Dict[str, float] = {}
        session_fallback_title: Dict[str, str] = {}
        all_events: List[TokenEvent] = []

        for cache in self._transcript_cache.values():
            if not cache.events:
                continue
            sid = cache.events[0].session_id
            session_recent_mtime[sid] = max(
                session_recent_mtime.get(sid, 0.0), cache.last_mtime_sec
            )
            if cache.fallback_title and sid not in session_fallback_title:
                session_fallback_title[sid] = cache.fallback_title
            all_events.extend(cache.events)

        for cache in self._cli_cache.values():
            if not cache.events:
                continue
            sid = cache.events[0].session_id
            session_recent_mtime[sid] = max(
                session_recent_mtime.get(sid, 0.0), cache.last_mtime_sec
            )
            all_events.extend(cache.events)

        now_epoch = now_utc.timestamp()
        last_event_time: Optional[datetime] = None

        def get_session_meta(sid: str, fallback_source: str) -> SessionMetadata:
            meta = self._db_metadata.get(sid)
            if meta is not None:
                if not meta.title:
                    # Try annotation pbtxt or transcript fallback title
                    for ag_dir in ag_dirs:
                        ann = self._read_annotation_title(ag_dir, sid)
                        if ann:
                            meta.title = ann
                            break
                    if not meta.title:
                        meta.title = session_fallback_title.get(sid, "")
                return meta

            # No DB entry yet (brand new conversation!)
            ann_title = ""
            for ag_dir in ag_dirs:
                ann_title = self._read_annotation_title(ag_dir, sid)
                if ann_title:
                    break
            title = ann_title or session_fallback_title.get(sid, "") or f"Session {sid[:8]}"
            return SessionMetadata(
                session_id=sid,
                source=fallback_source,
                title=title,
                project_id="outside-of-project",
                project_name="Outside Project",
                project_path="Standalone / Global",
                root_session_id=sid,
                is_active=False,
            )

        subagent_parents_seen: Dict[str, set[str]] = {}

        for ev in all_events:
            if not show_untagged and ev.model_id == "untagged-legacy":
                continue

            if last_event_time is None or ev.timestamp > last_event_time:
                last_event_time = ev.timestamp

            is_today = ev.timestamp >= today_start_utc
            is_last_x = ev.timestamp >= last_x_start_utc

            # Determine session grouping (root vs individual subagent)
            root_id = (
                self._resolve_root_session_id(ev.session_id)
                if group_subagents
                else ev.session_id
            )
            display_sid = root_id
            raw_meta = get_session_meta(ev.session_id, ev.source)
            root_meta = get_session_meta(display_sid, ev.source)

            is_child = ev.session_id != display_sid
            if is_child:
                subagent_parents_seen.setdefault(display_sid, set()).add(ev.session_id)

            # Determine active state (DB active flag or file written in last 60s)
            raw_mtime = session_recent_mtime.get(ev.session_id, 0.0)
            root_mtime = session_recent_mtime.get(display_sid, 0.0)
            is_live = (
                raw_meta.is_active
                or root_meta.is_active
                or (now_epoch - max(raw_mtime, root_mtime)) <= 60.0
            )

            proj_name = root_meta.project_name or "Outside Project"
            proj_path = root_meta.project_path or "Standalone / Global"
            proj_key = proj_path.lower() if proj_path else proj_name.lower()

            # 1. Overall
            overall.add(ev, is_today, is_last_x)

            # 2. By Model
            ms = model_map.get(ev.model_id)
            if ms is None:
                ms = ModelSummary(
                    model_id=ev.model_id,
                    display_name=format_model_name(ev.model_id),
                )
                model_map[ev.model_id] = ms
            ms.metrics.add(ev, is_today, is_last_x)
            ms.session_ids.add(display_sid)
            ms.project_names.add(proj_name)
            if ms.last_used is None or ev.timestamp > ms.last_used:
                ms.last_used = ev.timestamp

            # 3. By Session
            ss = session_map.get(display_sid)
            if ss is None:
                ss_title = root_meta.title or f"Session {display_sid[:8]}"
                ss = SessionSummary(
                    session_id=display_sid,
                    title=ss_title,
                    source=root_meta.source or ev.source,
                    project_name=proj_name,
                    project_path=proj_path,
                    is_active=is_live,
                )
                session_map[display_sid] = ss
            else:
                if is_live:
                    ss.is_active = True
            ss.metrics.add(ev, is_today, is_last_x)
            ss.models_used.setdefault(ev.model_id, WindowedMetrics()).add(
                ev, is_today, is_last_x
            )
            sub_label = "Main Agent" if not is_child else f"Subagent {ev.session_id[:8]}"
            ss.subagent_breakdown.setdefault(sub_label, WindowedMetrics()).add(
                ev, is_today, is_last_x
            )
            if ss.first_seen is None or ev.timestamp < ss.first_seen:
                ss.first_seen = ev.timestamp
            if ss.last_seen is None or ev.timestamp > ss.last_seen:
                ss.last_seen = ev.timestamp

            # 4. By Project
            ps = project_map.get(proj_key)
            if ps is None:
                ps = ProjectSummary(
                    project_key=proj_key,
                    project_name=proj_name,
                    project_path=proj_path,
                )
                project_map[proj_key] = ps
            ps.source_types.add(ev.source)
            ps.metrics.add(ev, is_today, is_last_x)
            ps.session_ids.add(display_sid)
            ps.models_used.setdefault(ev.model_id, WindowedMetrics()).add(
                ev, is_today, is_last_x
            )
            if ps.last_seen is None or ev.timestamp > ps.last_seen:
                ps.last_seen = ev.timestamp

            # 5. Hourly chart bucket
            ev_hour_local = ev.timestamp.astimezone().replace(
                minute=0, second=0, microsecond=0
            )
            hb = hour_index.get(ev_hour_local)
            if hb is not None:
                tok = ev.metric_total(metric_mode)
                hb.total += tok
                hb.by_model[ev.model_id] = hb.by_model.get(ev.model_id, 0) + tok

        for sid, child_ids in subagent_parents_seen.items():
            if sid in session_map:
                session_map[sid].subagent_count = len(child_ids)

        models_sorted = sorted(
            model_map.values(),
            key=lambda m: (
                m.metrics.today.total(metric_mode),
                m.metrics.total.total(metric_mode),
            ),
            reverse=True,
        )
        sessions_sorted = sorted(
            session_map.values(),
            key=lambda s: (
                1 if s.is_active else 0,
                s.last_seen.timestamp() if s.last_seen else 0.0,
            ),
            reverse=True,
        )
        projects_sorted = sorted(
            project_map.values(),
            key=lambda p: p.metrics.total.total(metric_mode),
            reverse=True,
        )

        cur_grand_total = overall.total.total(metric_mode)
        prev_total = self._last_total_by_mode.get(metric_mode)
        if prev_total is None:
            delta = 0
        else:
            delta = max(0, cur_grand_total - prev_total)
        self._last_total_by_mode[metric_mode] = cur_grand_total

        active_count = sum(1 for s in sessions_sorted if s.is_active)

        return UsageSnapshot(
            generated_at=now_utc,
            last_hours=last_hours,
            metric_mode=metric_mode,
            overall=overall,
            models=models_sorted,
            sessions=sessions_sorted,
            projects=projects_sorted,
            hourly_buckets=hourly_buckets,
            active_sessions_count=active_count,
            total_files_watched=watched_files,
            last_event_time=last_event_time,
            recent_delta_tokens=delta,
        )
