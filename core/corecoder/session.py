# SPDX-License-Identifier: MIT
"""Session persistence - save and resume conversations.

Claude Code maintains session state via QueryEngine (1295 lines).
CoreCoder distills this to: JSON dump of messages + model config.
"""

import json
import re
import time
import uuid
from pathlib import Path

def sessions_root() -> Path:
    """会话文件目录：outputs/sessions（可用 VISIONMIND_SESSIONS_DIR 覆盖）。"""
    try:
        from core.common.app_paths import sessions_dir
        return Path(sessions_dir())
    except Exception:
        return Path.home() / ".corecoder" / "sessions"


#: 兼容旧导入点（模块加载时求值；app_paths 在进程最早期即确定）
SESSIONS_DIR = sessions_root()

_legacy_migrated = False


def _migrate_legacy_sessions(root: Path) -> None:
    """把旧版 ~/.corecoder/sessions 的会话复制到新目录（每进程一次）。"""
    global _legacy_migrated
    if _legacy_migrated:
        return
    _legacy_migrated = True
    try:
        legacy = Path.home() / ".corecoder" / "sessions"
        if legacy.resolve() == root.resolve() or not legacy.is_dir():
            return
        root.mkdir(parents=True, exist_ok=True)
        import shutil
        for item in legacy.glob("*.json"):
            target = root / item.name
            if not target.exists():
                shutil.copy2(item, target)
    except Exception as exc:  # noqa: BLE001
        print(f"[Session] 迁移旧会话目录失败（已忽略）: {exc}")


_SAFE_SESSION_RE = re.compile(r"[^A-Za-z0-9._-]+")
_MAX_SESSION_ID_LEN = 100  # keep filenames comfortably under the OS limit


def _normalize_session_id(session_id: str | None) -> str:
    if not session_id:
        return _new_session_id()

    name = session_id.strip().replace("\\", "/").split("/")[-1]
    name = _SAFE_SESSION_RE.sub("-", name).strip(".-_")
    if len(name) > _MAX_SESSION_ID_LEN:
        name = name[:_MAX_SESSION_ID_LEN].strip(".-_")
    return name or _new_session_id()


def _new_session_id() -> str:
    return f"session_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"


def _session_path(session_id: str) -> Path:
    base = sessions_root()
    path = (base / f"{_normalize_session_id(session_id)}.json").resolve()
    root = base.resolve()
    if root != path.parent:
        raise ValueError("Invalid session id")
    return path


def save_session(messages: list[dict], model: str, session_id: str | None = None) -> str:
    """Save conversation to disk. Returns the session ID."""
    root = sessions_root()
    root.mkdir(parents=True, exist_ok=True)
    _migrate_legacy_sessions(root)

    session_id = _normalize_session_id(session_id)

    data = {
        "id": session_id,
        "model": model,
        "saved_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "messages": messages,
    }

    path = _session_path(session_id)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return session_id


def load_session(session_id: str) -> tuple[list[dict], str] | None:
    """Load a saved session. Returns (messages, model) or None."""
    path = _session_path(session_id)
    if not path.exists():
        return None

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data["messages"], data["model"]
    except (json.JSONDecodeError, KeyError, OSError):
        # a corrupt or truncated session file shouldn't crash resume
        return None


def list_sessions() -> list[dict]:
    """List available sessions, newest first."""
    root = sessions_root()
    if not root.exists():
        return []
    _migrate_legacy_sessions(root)

    sessions = []
    for f in sorted(root.glob("*.json"), reverse=True):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            # grab first user message as preview
            preview = ""
            for m in data.get("messages", []):
                if m.get("role") == "user" and m.get("content"):
                    preview = m["content"][:80]
                    break
            sessions.append({
                "id": data.get("id", f.stem),
                "model": data.get("model", "?"),
                "saved_at": data.get("saved_at", "?"),
                "preview": preview,
            })
        except (json.JSONDecodeError, KeyError):
            continue

    return sessions[:20]  # cap at 20
