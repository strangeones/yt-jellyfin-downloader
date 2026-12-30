import json
import os
import pathlib
import sys
import tempfile
from datetime import datetime
from typing import Any, Dict, List, Optional


TASK_PERSIST_KEYS = (
    "id",
    "url",
    "status",
    "added_at",
    "completed_at",
    "title",
    "size",
    "progress",
    "eta",
    "cancelled",
    "metadata_fetched",
    "error",
    "playlist_title",
    "playlist_folder",
    "retry_count",
)


def get_data_dir() -> str:
    """
    Resolve the persistent data directory:
    - QUEUE_DATA_DIR env variable if set
    - /app/data if running inside Docker container or exists
    - ./data relative to project root in local environments
    """
    env_dir = os.getenv("QUEUE_DATA_DIR")
    if env_dir:
        return os.path.abspath(env_dir)

    if os.path.isdir("/app/data") or (os.path.isdir("/app") and os.access("/app", os.W_OK)):
        return "/app/data"

    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_dir, "data")


def get_queue_state_file_path() -> str:
    """Resolve absolute path to queue_state.json."""
    env_path = os.getenv("QUEUE_STATE_FILE_PATH")
    if env_path:
        return os.path.abspath(env_path)
    return os.path.join(get_data_dir(), "queue_state.json")


def serialize_task(task: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Return a JSON-safe shallow copy of a task dictionary."""
    if not isinstance(task, dict):
        return None
    serialized: Dict[str, Any] = {}
    for key in TASK_PERSIST_KEYS:
        if key in task:
            serialized[key] = task[key]
    return serialized


def _empty_state() -> Dict[str, Any]:
    return {
        "current": None,
        "queued": [],
        "history": [],
        "pending_playlists": [],
    }


def save_queue_state(
    current_task: Optional[Dict[str, Any]],
    queued_tasks: List[Dict[str, Any]],
    history: List[Dict[str, Any]],
    pending_playlists: Optional[List[str]] = None,
    file_path: Optional[str] = None,
) -> bool:
    """
    Atomically persist queue state to disk.
    Uses pathlib.Path.mkdir instead of os.makedirs so unit tests mocking os.makedirs
    for media directory creation are not affected.
    """
    target_path = file_path or get_queue_state_file_path()
    data_dir = os.path.dirname(os.path.abspath(target_path))
    temp_path: Optional[str] = None

    try:
        pathlib.Path(data_dir).mkdir(parents=True, exist_ok=True)
        payload_dict = {
            "version": 1,
            "updated_at": datetime.now().isoformat(),
            "current": serialize_task(current_task),
            "queued": [
                s for s in (serialize_task(t) for t in (queued_tasks or [])) if s is not None
            ],
            "history": [
                s for s in (serialize_task(t) for t in (history or [])[:50]) if s is not None
            ],
            "pending_playlists": [
                str(u) for u in (pending_playlists or []) if isinstance(u, str) and u.strip()
            ],
        }
        payload = json.dumps(payload_dict, indent=2, ensure_ascii=False) + "\n"

        temp_fd, temp_path = tempfile.mkstemp(
            prefix="queue_state_",
            suffix=".tmp",
            dir=data_dir,
        )
        with os.fdopen(temp_fd, "w", encoding="utf-8") as f:
            f.write(payload)
        os.replace(temp_path, target_path)
        return True
    except Exception as e:
        print(f"[QueueState] Error saving queue state to {target_path}: {e}", file=sys.stderr)
        if temp_path and os.path.exists(temp_path):
            try:
                os.remove(temp_path)
            except Exception:
                pass
        return False


def load_queue_state(file_path: Optional[str] = None) -> Dict[str, Any]:
    """Load persisted queue state from disk, returning empty state if missing or invalid."""
    target_path = file_path or get_queue_state_file_path()
    if not os.path.isfile(target_path):
        return _empty_state()

    try:
        with open(target_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return _empty_state()

        current = data.get("current")
        if current is not None and not isinstance(current, dict):
            current = None

        queued = data.get("queued")
        if not isinstance(queued, list):
            queued = []
        else:
            queued = [t for t in queued if isinstance(t, dict)]

        history = data.get("history")
        if not isinstance(history, list):
            history = []
        else:
            history = [t for t in history if isinstance(t, dict)]

        pending_playlists = data.get("pending_playlists")
        if not isinstance(pending_playlists, list):
            pending_playlists = []
        else:
            pending_playlists = [u for u in pending_playlists if isinstance(u, str) and u.strip()]

        return {
            "current": current,
            "queued": queued,
            "history": history,
            "pending_playlists": pending_playlists,
        }
    except Exception as e:
        print(f"[QueueState] Error reading {target_path}: {e}", file=sys.stderr)
        return _empty_state()
