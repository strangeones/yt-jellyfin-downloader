import asyncio
import os
import re
import secrets
import json
import subprocess
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, date
from typing import List, Optional, Dict, Any
from fastapi import FastAPI, HTTPException, Request, Response, Query
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from backend import auth
from backend import subscriptions
from backend import queue_state

AUTO_UPDATE_YTDLP = os.getenv("AUTO_UPDATE_YTDLP", "false").lower() == "true"

app = FastAPI()

WHITELIST_PATHS = {
    "/",
    "/index.html",
    "/style.css",
    "/app.js",
    "/favicon.ico",
    "/api/auth/status",
    "/api/auth/login",
    "/api/auth/setup",
    "/api/auth/logout",
}

STATIC_EXTENSIONS = (
    ".css", ".js", ".png", ".jpg", ".jpeg", ".gif",
    ".svg", ".ico", ".woff", ".woff2", ".ttf", ".eot", ".map"
)

def is_request_whitelisted(path: str) -> bool:
    if path in WHITELIST_PATHS:
        return True
    if path.startswith("/static/"):
        return True
    if any(path.endswith(ext) for ext in STATIC_EXTENSIONS):
        return True
    return False

class CacheControlledStaticFiles(StaticFiles):
    async def get_response(self, path: str, scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
        return response

@app.middleware("http")
async def session_auth_middleware(request: Request, call_next):
    # Allow whitelisted frontend assets and public auth endpoints
    if is_request_whitelisted(request.url.path):
        response = await call_next(request)
        if request.url.path in WHITELIST_PATHS or any(request.url.path.endswith(ext) for ext in STATIC_EXTENSIONS):
            response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"
        return response

    # Validate session cookie for protected endpoints
    session_token = request.cookies.get("session_token")
    username = auth.validate_session(session_token) if session_token else None

    if not username:
        return JSONResponse(
            status_code=401,
            content={"detail": "Unauthorized", "authenticated": False}
        )

    # Attach authenticated user to request state
    request.state.user = username
    return await call_next(request)

class LoginRequest(BaseModel):
    username: str
    password: str

class SetupRequest(BaseModel):
    username: str
    password: str

class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str

class DownloadRequest(BaseModel):
    url: Optional[str] = None
    is_playlist: bool = False
    items: Optional[List[Dict[str, Any]]] = None

class ChannelScanRequest(BaseModel):
    url: str
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    media_types: Optional[List[str]] = ["all"]

class ChannelQueryRequest(BaseModel):
    url: Optional[str] = None
    channel: Optional[str] = None
    handle: Optional[str] = None
    channel_id: Optional[str] = None
    id: Optional[str] = None
    q: Optional[str] = None

class SubscriptionCreateRequest(BaseModel):
    url: str
    interval_seconds: Optional[int] = None
    schedule_day: Optional[str] = None

class SubscriptionUpdateRequest(BaseModel):
    enabled: Optional[bool] = None
    interval_seconds: Optional[int] = None
    title: Optional[str] = None
    schedule_day: Optional[str] = None

queue = asyncio.Queue()
current_task = None
queued_tasks = []
history = []
pending_playlists: List[str] = []
active_process = None
state_lock = None
shutting_down = False

def is_valid_youtube_url(url: str) -> bool:
    pattern = r'^(https?://)?([a-zA-Z0-9-]+\.)*(youtube\.com|youtu\.be)/.+$'
    return bool(re.match(pattern, (url or '').strip()))

def is_valid_tiktok_url(url: str) -> bool:
    pattern = r'^(https?://)?([a-zA-Z0-9-]+\.)*(tiktok\.com)/.+$'
    return bool(re.match(pattern, (url or '').strip()))

def is_valid_media_url(url: str) -> bool:
    return is_valid_youtube_url(url) or is_valid_tiktok_url(url)

def get_ytdlp_base_args(url: Optional[str] = None) -> List[str]:
    args = []
    cookies_path = os.getenv("COOKIES_FILE", "/app/data/cookies.txt")
    if os.path.exists(cookies_path):
        args.extend(["--cookies", cookies_path])
    if url and ("tiktok.com" in url):
        impersonate_client = os.getenv("TIKTOK_IMPERSONATE")
        if impersonate_client:
            args.extend(["--impersonate", impersonate_client])
    return args

def format_size(bytes_size):
    if not bytes_size:
        return "Unknown size"
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if bytes_size < 1024:
            return f"{bytes_size:.2f}{unit}"
        bytes_size /= 1024
    return f"{bytes_size:.2f}PB"

async def fetch_metadata(task):
    try:
        cmd = ["yt-dlp", "-J", "--no-playlist"] + get_ytdlp_base_args(task.get('url')) + [task['url']]
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, stderr = await proc.communicate()
        if proc.returncode == 0:
            info = json.loads(stdout)
            raw_title = info.get('title') or info.get('description') or 'Unknown Title'
            task['title'] = raw_title.strip()
            size_bytes = info.get('filesize') or info.get('filesize_approx')
            if size_bytes:
                task['size'] = format_size(size_bytes)
            else:
                task['size'] = "Unknown size"
        else:
            task['title'] = "Unknown Title"
            if stderr:
                err_msg = stderr.decode('utf-8').strip()
                task['error'] = err_msg.split('\n')[-1] if err_msg else "Unknown metadata error"
    except Exception as e:
        task['title'] = "Error fetching metadata"
        task['error'] = str(e)
    finally:
        task['metadata_fetched'] = True
        persist_state_unlocked()

async def fetch_playlist(url: str):
    if state_lock:
        async with state_lock:
            if url not in pending_playlists:
                pending_playlists.append(url)
            persist_state_unlocked()
    else:
        if url not in pending_playlists:
            pending_playlists.append(url)
        persist_state_unlocked()

    try:
        cmd = ["yt-dlp", "--flat-playlist", "--yes-playlist", "-J"]
        if "youtube.com" in url or "youtu.be" in url:
            cmd.extend(["--compat-options", "no-youtube-unavailable-videos"])
        cmd.extend(get_ytdlp_base_args(url))
        cmd.append(url)

        info = None
        for attempt in range(1, 4):
            if shutting_down:
                return
            proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            stdout, _ = await proc.communicate()
            if proc.returncode == 0 and stdout:
                info = json.loads(stdout)
                break
            if attempt < 3 and not shutting_down:
                _, base_delay, _ = _get_retry_config()
                retry_delay = min(15.0, (base_delay if base_delay > 0 else 0.0) * attempt)
                if retry_delay > 0:
                    await asyncio.sleep(retry_delay)

        if info:
            playlist_title = (info.get('title') or info.get('playlist_title') or '').strip()
            playlist_id = str(info.get('id') or '').strip()
            if is_valid_youtube_url(url):
                playlist_folder = sanitize_folder_name(playlist_title or playlist_id or "YouTube Playlist")
            else:
                playlist_folder = None

            entries = info.get('entries', [])
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                video_url = entry.get('url') or entry.get('webpage_url')
                if not video_url and entry.get('id'):
                    if "tiktok" in url or "tiktok" in str(entry.get('extractor', '')):
                        uploader = entry.get('uploader') or entry.get('uploader_id')
                        if uploader and not uploader.startswith('@'):
                            uploader = f"@{uploader}"
                        video_url = f"https://www.tiktok.com/{uploader}/video/{entry['id']}" if uploader else f"https://www.tiktok.com/video/{entry['id']}"
                    else:
                        video_url = f"https://www.youtube.com/watch?v={entry['id']}"
                    
                if video_url:
                    task_id = secrets.token_hex(8)
                    task = {
                        "id": task_id,
                        "url": video_url,
                        "status": "queued",
                        "added_at": datetime.now().isoformat(),
                        "title": entry.get('title') or 'Unknown Title',
                        "size": "Calculating...",
                        "progress": 0.0,
                        "eta": "",
                        "cancelled": False,
                        "metadata_fetched": True
                    }
                    if playlist_folder:
                        task["playlist_title"] = playlist_title or playlist_folder
                        task["playlist_folder"] = playlist_folder

                    duplicate = False
                    if state_lock:
                        async with state_lock:
                            existing = ([current_task] if current_task else []) + queued_tasks
                            duplicate = any(
                                t.get("url") == video_url and t.get("playlist_folder") == playlist_folder and not t.get("cancelled")
                                for t in existing
                            )
                            if not duplicate:
                                queued_tasks.append(task)
                                persist_state_unlocked()
                    else:
                        existing = ([current_task] if current_task else []) + queued_tasks
                        duplicate = any(
                            t.get("url") == video_url and t.get("playlist_folder") == playlist_folder and not t.get("cancelled")
                            for t in existing
                        )
                        if not duplicate:
                            queued_tasks.append(task)
                            persist_state_unlocked()

                    if not duplicate:
                        await queue.put(task)
                    # We intentionally skip launching fetch_metadata(task) here to 
                    # safely queue mix items without spawning hundreds of subprocesses.
    except Exception as e:
        print(f"Error fetching playlist: {e}")
    finally:
        if not shutting_down:
            if state_lock:
                async with state_lock:
                    if url in pending_playlists:
                        pending_playlists.remove(url)
                    persist_state_unlocked()
            else:
                if url in pending_playlists:
                    pending_playlists.remove(url)
                persist_state_unlocked()

async def update_yt_dlp():
    if not AUTO_UPDATE_YTDLP:
        print("yt-dlp auto-update is disabled by default. Set AUTO_UPDATE_YTDLP=true to enable.")
        return
    while True:
        try:
            print("Updating yt-dlp...")
            process = await asyncio.create_subprocess_exec(
                "pip", "install", "-U", "yt-dlp",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            await process.communicate()
        except Exception as e:
            print(f"Failed to update yt-dlp: {e}")
        await asyncio.sleep(86400) # Update daily

def sanitize_folder_name(name: Optional[str], fallback: str = "YouTube Playlist") -> str:
    if not name or not isinstance(name, str):
        return fallback
    # Strip ASCII control characters
    cleaned = re.sub(r'[\x00-\x1f\x7f]', '', name)
    # Replace filesystem-unsafe characters
    cleaned = re.sub(r'[<>:"/\\|?*]', '_', cleaned)
    # Neutralize path traversal sequences
    cleaned = cleaned.replace('..', '_')
    # Collapse whitespace and strip leading/trailing spaces and dots
    cleaned = re.sub(r'\s+', ' ', cleaned).strip(' .')
    # Enforce reasonable folder name length
    cleaned = cleaned[:120].strip(' .')
    if not cleaned or not cleaned.strip(' ._'):
        return fallback
    return cleaned

def get_media_dir(url: str, playlist_folder: Optional[str] = None) -> str:
    media_base_dir = os.getenv("MEDIA_DIR", "/app/media")
    if is_valid_tiktok_url(url):
        return os.getenv("TIKTOK_MEDIA_DIR", os.path.join(media_base_dir, "tiktok"))
    yt_dir = os.getenv("YOUTUBE_MEDIA_DIR", media_base_dir)
    if playlist_folder:
        safe_folder = sanitize_folder_name(playlist_folder, fallback="")
        if safe_folder:
            return os.path.join(yt_dir, safe_folder)
    return yt_dir

def persist_state_unlocked():
    queue_state.save_queue_state(current_task, queued_tasks, history, pending_playlists)

async def persist_state():
    if state_lock:
        async with state_lock:
            persist_state_unlocked()
    else:
        persist_state_unlocked()

PERMANENT_ERROR_PATTERNS = (
    "video unavailable",
    "private video",
    "this video has been removed",
    "members-only",
    "unsupported url",
    "account associated with this video has been terminated",
    "copyright claim",
    "sign in to confirm your age",
    "uploader has not made this video available",
    "this live event will begin",
)

def is_permanent_download_error(error_text: str) -> bool:
    if not error_text:
        return False
    lowered = error_text.lower()
    return any(pat in lowered for pat in PERMANENT_ERROR_PATTERNS)

def _get_retry_config() -> tuple:
    try:
        max_retries = max(0, int(os.getenv("DOWNLOAD_MAX_RETRIES", "5")))
    except ValueError:
        max_retries = 5
    try:
        base_delay = max(0.0, float(os.getenv("DOWNLOAD_RETRY_BASE_DELAY", "5")))
    except ValueError:
        base_delay = 5.0
    try:
        max_delay = max(base_delay, float(os.getenv("DOWNLOAD_RETRY_MAX_DELAY", "120")))
    except ValueError:
        max_delay = max(base_delay, 120.0)
    return max_retries, base_delay, max_delay

async def download_worker():
    global current_task, active_process, state_lock
    while True:
        task = await queue.get()
        if task.get('cancelled'):
            queue.task_done()
            continue
            
        while not task.get('metadata_fetched', False) and not task.get('cancelled') and not shutting_down:
            await asyncio.sleep(0.5)
            
        if task.get('cancelled'):
            queue.task_done()
            continue

        if shutting_down:
            queue.task_done()
            continue
            
        if state_lock:
            async with state_lock:
                current_task = task
                if task in queued_tasks:
                    queued_tasks.remove(task)
                task['status'] = 'downloading'
                persist_state_unlocked()
        else:
            current_task = task
            if task in queued_tasks:
                queued_tasks.remove(task)
            task['status'] = 'downloading'
            persist_state_unlocked()
            
        task['expected_files'] = 1
        task['current_file_index'] = 0
        
        try:
            media_dir = get_media_dir(task["url"], task.get("playlist_folder"))
            os.makedirs(media_dir, exist_ok=True)
            
            cmd = [
                "yt-dlp",
                "--newline",
                "--no-playlist",
                "--continue",
                "--part",
                "--retries", os.getenv("YTDLP_RETRIES", "10"),
                "--fragment-retries", os.getenv("YTDLP_FRAGMENT_RETRIES", "10"),
                "--retry-sleep", "exp=1:30",
                "--write-info-json",
                "--write-thumbnail",
                "--embed-metadata",
                "--socket-timeout", "30",
                "--no-overwrites",
            ] + get_ytdlp_base_args(task['url']) + [
                "-o", f"{media_dir}/%(uploader,channel,creator,uploader_id)s - %(upload_date)s - %(title,id).120s [%(id)s].%(ext)s",
                task['url']
            ]

            while True:
                task['expected_files'] = 1
                task['current_file_index'] = 0
                error_lines: List[str] = []

                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT
                )
                
                if state_lock:
                    async with state_lock:
                        active_process = proc
                        if task.get('cancelled') or shutting_down:
                            try:
                                active_process.terminate()
                            except Exception:
                                pass
                else:
                    active_process = proc
                    if task.get('cancelled') or shutting_down:
                        try:
                            active_process.terminate()
                        except Exception:
                            pass
                
                async def read_output():
                    while True:
                        line = await proc.stdout.readline()
                        if not line:
                            break
                        line = line.decode('utf-8', errors='replace').strip()
                        if not line:
                            continue

                        if "ERROR:" in line:
                            error_lines.append(line)
                        
                        if line.startswith("[info]"):
                            format_match = re.search(r'Downloading \d+ format\(s\):\s*(.+)', line)
                            if format_match:
                                task['expected_files'] = len(format_match.group(1).split('+'))
                                
                        elif line.startswith("[download] Destination:"):
                            if not re.search(r'\.(webp|jpg|png|vtt|srt|json)$', line, re.IGNORECASE):
                                task['current_file_index'] += 1
                            
                        elif "has already been downloaded" in line:
                            if not re.search(r'\.(webp|jpg|png|vtt|srt|json)( \(.+\))?$', line, re.IGNORECASE):
                                task['current_file_index'] += 1
                                
                        elif line.startswith("[Merger]") or line.startswith("[Metadata]") or line.startswith("[ExtractAudio]") or line.startswith("[VideoConvertor]") or line.startswith("[ThumbnailsConvertor]"):
                            task['progress'] = 100.0
                            task['eta'] = "Processing media..."
                            
                        elif line.startswith("[download]"):
                            perc_match = re.search(r'([0-9\.]+)%', line)
                            if perc_match:
                                raw_progress = float(perc_match.group(1))
                                expected = task.get('expected_files', 1)
                                current = task.get('current_file_index', 1)
                                
                                if current == 0:
                                    current = 1
                                    
                                if current > expected:
                                    expected = current
                                    
                                base_progress = (current - 1) * 100.0
                                task['progress'] = round((base_progress + raw_progress) / expected, 1)
                                
                            size_match = re.search(r'of\s+~?\s*([0-9\.]+[a-zA-Z]+)', line)
                            if size_match:
                                if task.get('size') in ('Calculating...', 'Unknown size', 'Unknown'):
                                    task['size'] = size_match.group(1)
                                
                            eta_match = re.search(r'ETA\s+([0-9:]+)', line)
                            if eta_match:
                                task['eta'] = eta_match.group(1)
                                
                read_task = asyncio.create_task(read_output())
                wait_task = asyncio.create_task(proc.wait())
                
                done, pending = await asyncio.wait(
                    [read_task, wait_task], 
                    return_when=asyncio.FIRST_COMPLETED
                )
                
                if wait_task in done:
                    read_task.cancel()
                    try:
                        await read_task
                    except asyncio.CancelledError:
                        pass
                else:
                    await wait_task
                
                if task.get('cancelled'):
                    task['status'] = 'cancelled'
                    break
                if shutting_down:
                    break
                if proc.returncode == 0:
                    task['status'] = 'completed'
                    task['progress'] = 100.0
                    task['eta'] = "00:00"
                    task.pop('error', None)
                    break

                last_error = error_lines[-1] if error_lines else "Download failed or was interrupted."
                max_retries, base_delay, max_delay = _get_retry_config()
                retry_count = int(task.get('retry_count', 0))

                if not is_permanent_download_error(last_error) and retry_count < max_retries and not task.get('cancelled') and not shutting_down:
                    retry_count += 1
                    task['retry_count'] = retry_count
                    delay = min(max_delay, base_delay * (2 ** (retry_count - 1)))
                    delay_secs = int(round(delay))
                    task['status'] = 'retrying'
                    task['eta'] = f"Retrying in {delay_secs}s..."
                    task['error'] = f"{last_error} (Retry {retry_count}/{max_retries} in {delay_secs}s)"
                    await persist_state()

                    if delay > 0:
                        elapsed = 0.0
                        while elapsed < delay and not task.get('cancelled') and not shutting_down:
                            step = min(0.2, delay - elapsed)
                            await asyncio.sleep(step)
                            elapsed += step

                    if task.get('cancelled'):
                        task['status'] = 'cancelled'
                        break
                    if shutting_down:
                        break

                    task['status'] = 'downloading'
                    task['eta'] = "Resuming..."
                    task.pop('error', None)
                    await persist_state()
                    continue
                else:
                    task['status'] = 'failed'
                    task['error'] = last_error
                    break
                
        except Exception as e:
            if not task.get('cancelled') and not shutting_down:
                task['status'] = 'failed'
                task['error'] = str(e)
        finally:
            proc_to_wait = None
            if shutting_down:
                if state_lock:
                    async with state_lock:
                        if active_process and active_process.returncode is None:
                            try:
                                active_process.terminate()
                                proc_to_wait = active_process
                            except Exception:
                                pass
                else:
                    if active_process and active_process.returncode is None:
                        try:
                            active_process.terminate()
                            proc_to_wait = active_process
                        except Exception:
                            pass
                if proc_to_wait:
                    try:
                        await asyncio.wait_for(proc_to_wait.wait(), timeout=5.0)
                    except Exception:
                        pass
                queue.task_done()
            else:
                if state_lock:
                    async with state_lock:
                        if active_process and active_process.returncode is None:
                            try:
                                active_process.terminate()
                                proc_to_wait = active_process
                            except Exception:
                                pass
                        task['completed_at'] = datetime.now().isoformat()
                        history.insert(0, task)
                        if len(history) > 50:
                            history.pop()
                        current_task = None
                        active_process = None
                        persist_state_unlocked()
                else:
                    if active_process and active_process.returncode is None:
                        try:
                            active_process.terminate()
                            proc_to_wait = active_process
                        except Exception:
                            pass
                    task['completed_at'] = datetime.now().isoformat()
                    history.insert(0, task)
                    if len(history) > 50:
                        history.pop()
                    current_task = None
                    active_process = None
                    persist_state_unlocked()
                
                if proc_to_wait:
                    try:
                        await asyncio.wait_for(proc_to_wait.wait(), timeout=5.0)
                    except Exception:
                        pass
                queue.task_done()

process_queue = download_worker

async def restore_queue_state():
    """Restore interrupted downloads, queued tasks, history, and pending playlists from disk."""
    state = queue_state.load_queue_state()
    restored_history = [t for t in state.get("history", []) if isinstance(t, dict)][:50]

    tasks_to_resume: List[Dict[str, Any]] = []
    saved_current = state.get("current")
    if isinstance(saved_current, dict) and not saved_current.get("cancelled"):
        saved_current["status"] = "queued"
        saved_current["cancelled"] = False
        saved_current["eta"] = "Resuming..."
        saved_current.pop("error", None)
        tasks_to_resume.append(saved_current)

    for qt in state.get("queued", []):
        if isinstance(qt, dict) and not qt.get("cancelled"):
            qt["status"] = "queued"
            qt["cancelled"] = False
            qt.pop("error", None)
            tasks_to_resume.append(qt)

    seen_ids = set()
    unique_tasks: List[Dict[str, Any]] = []
    for t in tasks_to_resume:
        tid = t.get("id")
        if tid and tid in seen_ids:
            continue
        if tid:
            seen_ids.add(tid)
        if not t.get("id"):
            t["id"] = secrets.token_hex(8)
        unique_tasks.append(t)

    saved_playlists = [
        u for u in state.get("pending_playlists", [])
        if isinstance(u, str) and is_valid_media_url(u)
    ]

    if state_lock:
        async with state_lock:
            history[:] = restored_history
            queued_tasks[:] = unique_tasks
            pending_playlists[:] = saved_playlists
            persist_state_unlocked()
    else:
        history[:] = restored_history
        queued_tasks[:] = unique_tasks
        pending_playlists[:] = saved_playlists
        persist_state_unlocked()

    for t in unique_tasks:
        await queue.put(t)
        if not t.get("metadata_fetched", True):
            asyncio.create_task(fetch_metadata(t))

    for pl_url in saved_playlists:
        asyncio.create_task(fetch_playlist(pl_url))

@app.on_event("startup")
async def startup_event():
    global state_lock, shutting_down
    shutting_down = False
    state_lock = asyncio.Lock()
    auth.auto_migrate_or_init()
    await restore_queue_state()
    asyncio.create_task(update_yt_dlp())
    asyncio.create_task(download_worker())
    asyncio.create_task(auto_monitor_loop())

@app.on_event("shutdown")
async def shutdown_event():
    global shutting_down
    shutting_down = True
    proc_to_wait = None
    if state_lock:
        async with state_lock:
            persist_state_unlocked()
            if active_process and active_process.returncode is None:
                try:
                    active_process.terminate()
                    proc_to_wait = active_process
                except Exception:
                    pass
    else:
        persist_state_unlocked()
        if active_process and active_process.returncode is None:
            try:
                active_process.terminate()
                proc_to_wait = active_process
            except Exception:
                pass
    if proc_to_wait:
        try:
            await asyncio.wait_for(proc_to_wait.wait(), timeout=5.0)
        except Exception:
            pass

# ---------------------------------------------------------------------------
# Authentication Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/auth/status")
async def auth_status(request: Request):
    session_token = request.cookies.get("session_token")
    username = auth.validate_session(session_token) if session_token else None
    setup_req = auth.is_setup_required()
    return {
        "authenticated": username is not None,
        "username": username,
        "setup_required": setup_req
    }

@app.post("/api/auth/login")
async def auth_login(req: LoginRequest, response: Response):
    if auth.is_setup_required():
        raise HTTPException(status_code=400, detail="Initial setup required. Please configure admin credentials first.")

    username = req.username.strip()
    if not auth.authenticate(username, req.password):
        raise HTTPException(status_code=401, detail="Invalid username or password.")

    token = auth.create_session(username)
    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=30 * 24 * 3600,
        path="/"
    )
    return {"success": True, "username": username}

@app.post("/api/auth/setup")
async def auth_setup(req: SetupRequest, response: Response):
    if not auth.is_setup_required():
        raise HTTPException(status_code=400, detail="Setup has already been completed.")

    username = req.username.strip()
    password = req.password
    if not username:
        raise HTTPException(status_code=400, detail="Username cannot be empty.")
    if not password:
        raise HTTPException(status_code=400, detail="Password cannot be empty.")

    auth.setup_credentials(username, password)
    token = auth.create_session(username)
    response.set_cookie(
        key="session_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=30 * 24 * 3600,
        path="/"
    )
    return {"success": True, "username": username}

@app.post("/api/auth/logout")
async def auth_logout(request: Request, response: Response):
    session_token = request.cookies.get("session_token")
    if session_token:
        auth.delete_session(session_token)
    response.delete_cookie(key="session_token", path="/")
    return {"success": True, "message": "Logged out successfully"}

@app.post("/api/auth/change-password")
async def auth_change_password(req: ChangePasswordRequest, request: Request, response: Response):
    session_token = request.cookies.get("session_token")
    username = auth.validate_session(session_token) if session_token else None
    if not username:
        raise HTTPException(status_code=401, detail="Unauthorized")

    if not auth.verify_user_password(username, req.current_password):
        raise HTTPException(status_code=400, detail="Current password is incorrect.")

    new_password = req.new_password
    if not new_password:
        raise HTTPException(status_code=400, detail="New password cannot be empty.")

    auth.change_password(username, new_password)
    # Refresh session with new token
    auth.delete_session(session_token)
    new_token = auth.create_session(username)
    response.set_cookie(
        key="session_token",
        value=new_token,
        httponly=True,
        samesite="lax",
        max_age=30 * 24 * 3600,
        path="/"
    )
    return {"success": True, "message": "Password updated successfully"}

# ---------------------------------------------------------------------------
# YouTube Scraper Helpers & Channel Parsers
# ---------------------------------------------------------------------------

def normalize_channel_url(input_str: str) -> str:
    s = (input_str or "").strip()
    if not s:
        return ""
    if s.startswith("http://") or s.startswith("https://") or s.startswith("www.") or "youtube.com/" in s or "youtu.be/" in s or "tiktok.com/" in s:
        if not s.startswith("http://") and not s.startswith("https://"):
            s = f"https://{s}"
    elif s.startswith("@"):
        s = f"https://www.youtube.com/{s}"
    elif s.startswith("UC") and len(s) == 24:
        s = f"https://www.youtube.com/channel/{s}"
    else:
        s = f"https://www.youtube.com/@{s}"
    if "tiktok.com" not in s:
        s = re.sub(r'/(videos|playlists|shorts|featured|streams|podcasts|posts|community|about)/?$', '', s.rstrip('/'))
    else:
        s = s.rstrip('/')
    return s


def extract_yt_initial_data(html: str) -> Optional[dict]:
    for pattern in (r'var ytInitialData\s*=\s*', r'window\["ytInitialData"\]\s*=\s*', r'ytInitialData\s*=\s*'):
        m = re.search(pattern, html)
        if m:
            start_pos = m.end()
            start_brace = html.find('{', start_pos - 1)
            if start_brace != -1:
                try:
                    data, _ = json.JSONDecoder().raw_decode(html[start_brace:])
                    return data
                except Exception:
                    pass
    idx = html.find('ytInitialData')
    if idx != -1:
        start_brace = html.find('{', idx)
        if start_brace != -1:
            try:
                data, _ = json.JSONDecoder().raw_decode(html[start_brace:])
                return data
            except Exception:
                pass
    return None


def _fetch_youtube_html_sync(url: str) -> str:
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/115.0.0.0 Safari/537.36',
        'Accept-Language': 'en-US,en;q=0.9',
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return resp.read().decode('utf-8', errors='ignore')


async def fetch_youtube_html(url: str) -> str:
    return await asyncio.to_thread(_fetch_youtube_html_sync, url)


def extract_channel_metadata(data: dict) -> dict:
    meta = data.get('metadata', {}).get('channelMetadataRenderer', {})
    channel_title = meta.get('title')
    channel_id = meta.get('externalId')
    channel_url = meta.get('channelUrl') or meta.get('vanityChannelUrl')
    avatar_list = meta.get('avatar', {}).get('thumbnails', [])
    avatar = avatar_list[-1].get('url') if avatar_list else ''
    
    if not channel_title:
        header = data.get('header', {})
        for hk in ('pageHeaderRenderer', 'c4TabbedHeaderRenderer', 'carouselHeaderRenderer'):
            hr = header.get(hk, {})
            if hr:
                channel_title = hr.get('pageTitle') or hr.get('title', {}).get('simpleText')
                if not channel_title and 'title' in hr and isinstance(hr['title'], dict):
                    runs = hr['title'].get('runs', [])
                    if runs:
                        channel_title = runs[0].get('text')
                if not avatar:
                    hr_avatar = hr.get('avatar', {}).get('thumbnails', [])
                    if hr_avatar and isinstance(hr_avatar, list):
                        avatar = hr_avatar[-1].get('url')
    
    if not channel_title:
        channel_title = data.get('microformat', {}).get('microformatDataRenderer', {}).get('title')
        
    return {
        'title': channel_title or 'YouTube Channel',
        'channel_id': channel_id or '',
        'channel_url': channel_url or '',
        'avatar': avatar or ''
    }


def parse_video_item(item: Any, channel_name: str = '') -> Optional[dict]:
    if not isinstance(item, dict):
        return None
    if 'richItemRenderer' in item:
        item = item['richItemRenderer'].get('content', {})
    if 'lockupViewModel' in item:
        lvm = item['lockupViewModel']
        content_type = lvm.get('contentType', '')
        if content_type and 'VIDEO' not in content_type and 'SHORTS' not in content_type:
            return None
        vid_id = lvm.get('contentId')
        if not vid_id:
            on_tap = lvm.get('rendererContext', {}).get('commandContext', {}).get('onTap', {})
            vid_id = on_tap.get('innertubeCommand', {}).get('watchEndpoint', {}).get('videoId')
        if not vid_id:
            return None
            
        meta = lvm.get('metadata', {}).get('lockupMetadataViewModel', {})
        title = meta.get('title', {}).get('content', '')
        if not title:
            title = lvm.get('rendererContext', {}).get('accessibilityContext', {}).get('label', '')
            
        duration = ''
        img = lvm.get('contentImage', {}).get('thumbnailViewModel', {})
        if not img:
            img = lvm.get('contentImage', {}).get('collectionThumbnailViewModel', {}).get('primaryThumbnail', {}).get('thumbnailViewModel', {})
            
        overlays = img.get('overlays', [])
        for ov in overlays:
            bottom_ov = ov.get('thumbnailBottomOverlayViewModel', {})
            badges = bottom_ov.get('badges', [])
            for b in badges:
                badge_vm = b.get('thumbnailBadgeViewModel', {})
                if badge_vm.get('text'):
                    duration = badge_vm.get('text')
                    break
            if duration:
                break
                
        sources = img.get('image', {}).get('sources', [])
        thumb = sources[-1].get('url') if sources else f'https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg'
        
        views = ''
        published = ''
        cmvm = meta.get('metadata', {}).get('contentMetadataViewModel', {})
        if not cmvm:
            cmvm = meta.get('contentMetadataViewModel', {})
        rows = cmvm.get('metadataRows', [])
        for row in rows:
            parts = row.get('metadataParts', [])
            for part in parts:
                txt = part.get('text', {}).get('content', '')
                if 'view' in txt.lower():
                    views = txt
                elif 'ago' in txt.lower() or 'stream' in txt.lower() or 'premier' in txt.lower():
                    published = txt
                    
        return {
            'type': 'video',
            'id': vid_id,
            'url': f'https://www.youtube.com/watch?v={vid_id}',
            'title': title,
            'duration': duration,
            'thumbnail': thumb,
            'views': views,
            'published': published,
            'channel': channel_name
        }

    renderer = item.get('videoRenderer') or item.get('gridVideoRenderer')
    if renderer:
        vid_id = renderer.get('videoId')
        if not vid_id:
            return None
        title = renderer.get('title', {}).get('runs', [{}])[0].get('text') or renderer.get('title', {}).get('simpleText', '')
        duration = renderer.get('lengthText', {}).get('simpleText') or renderer.get('thumbnailOverlays', [{}])[0].get('thumbnailOverlayTimeStatusRenderer', {}).get('text', {}).get('simpleText', '')
        thumbs = renderer.get('thumbnail', {}).get('thumbnails', [])
        thumb = thumbs[-1].get('url') if thumbs else f'https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg'
        views = renderer.get('viewCountText', {}).get('simpleText') or renderer.get('shortViewCountText', {}).get('simpleText', '')
        published = renderer.get('publishedTimeText', {}).get('simpleText', '')
        byline = renderer.get('longBylineText', {}).get('runs', [{}])[0].get('text', '') or renderer.get('shortBylineText', {}).get('runs', [{}])[0].get('text', '')
        return {
            'type': 'video',
            'id': vid_id,
            'url': f'https://www.youtube.com/watch?v={vid_id}',
            'title': title,
            'duration': duration,
            'thumbnail': thumb,
            'views': views,
            'published': published,
            'channel': channel_name or byline
        }
    return None


def parse_playlist_item(item: Any, channel_name: str = '') -> Optional[dict]:
    if not isinstance(item, dict):
        return None
    if 'richItemRenderer' in item:
        item = item['richItemRenderer'].get('content', {})
    if 'lockupViewModel' in item:
        lvm = item['lockupViewModel']
        content_type = lvm.get('contentType', '')
        if content_type and 'PLAYLIST' not in content_type:
            return None
        pl_id = lvm.get('contentId')
        if not pl_id:
            on_tap = lvm.get('rendererContext', {}).get('commandContext', {}).get('onTap', {})
            pl_id = on_tap.get('innertubeCommand', {}).get('watchEndpoint', {}).get('playlistId')
        if not pl_id:
            return None
            
        meta = lvm.get('metadata', {}).get('lockupMetadataViewModel', {})
        title = meta.get('title', {}).get('content', '')
        if not title:
            title = lvm.get('rendererContext', {}).get('accessibilityContext', {}).get('label', '')
            
        video_count = ''
        img = lvm.get('contentImage', {}).get('collectionThumbnailViewModel', {}).get('primaryThumbnail', {}).get('thumbnailViewModel', {})
        if not img:
            img = lvm.get('contentImage', {}).get('thumbnailViewModel', {})
            
        overlays = img.get('overlays', []) if isinstance(img, dict) else []
        if not overlays:
            overlays = lvm.get('contentImage', {}).get('collectionThumbnailViewModel', {}).get('overlays', [])
        if not overlays:
            overlays = lvm.get('contentImage', {}).get('overlays', [])
        for ov in overlays:
            badge_ov = ov.get('thumbnailOverlayBadgeViewModel', {})
            for b in badge_ov.get('thumbnailBadges', []):
                b_vm = b.get('thumbnailBadgeViewModel', {})
                if b_vm.get('text'):
                    video_count = b_vm.get('text')
                    break
            if video_count:
                break
                
        if not video_count:
            cmvm = meta.get('metadata', {}).get('contentMetadataViewModel', {}) or meta.get('contentMetadataViewModel', {})
            for row in cmvm.get('metadataRows', []):
                for part in row.get('metadataParts', []):
                    txt = part.get('text', {}).get('content', '')
                    if 'video' in txt.lower():
                        video_count = txt
                        break
                if video_count:
                    break
                
        sources = img.get('image', {}).get('sources', [])
        thumb = sources[-1].get('url') if sources else ''
        
        return {
            'type': 'playlist',
            'id': pl_id,
            'url': f'https://www.youtube.com/playlist?list={pl_id}',
            'title': title,
            'video_count': video_count,
            'thumbnail': thumb,
            'channel': channel_name
        }

    renderer = item.get('gridPlaylistRenderer') or item.get('playlistRenderer')
    if renderer:
        pl_id = renderer.get('playlistId')
        if not pl_id:
            return None
        title = renderer.get('title', {}).get('runs', [{}])[0].get('text') or renderer.get('title', {}).get('simpleText', '')
        thumbs = renderer.get('thumbnail', {}).get('thumbnails', [])
        thumb = thumbs[-1].get('url') if thumbs else ''
        video_count = renderer.get('videoCountShortText', {}).get('simpleText') or renderer.get('videoCountText', {}).get('runs', [{}])[0].get('text') or renderer.get('videoCount', '')
        byline = renderer.get('longBylineText', {}).get('runs', [{}])[0].get('text', '') or renderer.get('shortBylineText', {}).get('runs', [{}])[0].get('text', '')
        return {
            'type': 'playlist',
            'id': pl_id,
            'url': f'https://www.youtube.com/playlist?list={pl_id}',
            'title': title,
            'video_count': str(video_count),
            'thumbnail': thumb,
            'channel': channel_name or byline
        }
    return None


def extract_videos_from_tab_content(content: dict, channel_name: str = "") -> List[dict]:
    videos = []
    seen_ids = set()

    def add_video(item):
        parsed = parse_video_item(item, channel_name=channel_name)
        if parsed and parsed.get('id') and parsed['id'] not in seen_ids:
            seen_ids.add(parsed['id'])
            videos.append(parsed)

    if 'richGridRenderer' in content:
        for it in content['richGridRenderer'].get('contents', []):
            add_video(it)

    if 'sectionListRenderer' in content:
        for s in content['sectionListRenderer'].get('contents', []):
            isr = s.get('itemSectionRenderer', {})
            for it in isr.get('contents', []):
                if 'gridRenderer' in it:
                    for git in it['gridRenderer'].get('items', []):
                        add_video(git)
                else:
                    add_video(it)

    if 'gridRenderer' in content:
        for git in content['gridRenderer'].get('items', []):
            add_video(git)

    return videos


def extract_playlists_from_tab_content(content: dict, channel_name: str = "") -> List[dict]:
    playlists = []
    seen_ids = set()

    def add_playlist(item):
        parsed = parse_playlist_item(item, channel_name=channel_name)
        if parsed and parsed.get('id') and parsed['id'] not in seen_ids:
            seen_ids.add(parsed['id'])
            playlists.append(parsed)

    if 'sectionListRenderer' in content:
        for s in content['sectionListRenderer'].get('contents', []):
            isr = s.get('itemSectionRenderer', {})
            for it in isr.get('contents', []):
                if 'gridRenderer' in it:
                    for git in it['gridRenderer'].get('items', []):
                        add_playlist(git)
                else:
                    add_playlist(it)

    if 'richGridRenderer' in content:
        for it in content['richGridRenderer'].get('contents', []):
            add_playlist(it)

    if 'gridRenderer' in content:
        for git in content['gridRenderer'].get('items', []):
            add_playlist(it)

    return playlists


def find_tab_content(data: dict, tab_names: tuple) -> tuple:
    tabs = data.get('contents', {}).get('twoColumnBrowseResultsRenderer', {}).get('tabs', [])
    for t in tabs:
        tr = t.get('tabRenderer', {})
        title = (tr.get('title') or '').strip().lower()
        if any(name.lower() in title for name in tab_names):
            return tr.get('content', {}), tr.get('title')
    
    for t in tabs:
        tr = t.get('tabRenderer', {})
        if tr.get('selected'):
            return tr.get('content', {}), tr.get('title')
            
    for t in tabs:
        tr = t.get('tabRenderer', {})
        if tr.get('content'):
            return tr.get('content', {}), tr.get('title')
            
    return {}, None


def format_duration(dur: Any) -> str:
    if dur is None:
        return ""
    if isinstance(dur, (int, float)):
        try:
            sec = int(dur)
            h = sec // 3600
            m = (sec % 3600) // 60
            s = sec % 60
            if h > 0:
                return f"{h}:{m:02d}:{s:02d}"
            return f"{m}:{s:02d}"
        except (ValueError, TypeError):
            return str(dur)
    return str(dur)


async def fetch_and_parse_channel_videos(channel_input: str) -> dict:
    base_url = normalize_channel_url(channel_input)
    if not base_url:
        raise HTTPException(status_code=400, detail="Invalid channel URL or identifier.")
        
    is_tiktok = "tiktok.com" in base_url
    target_url = base_url if is_tiktok else f"{base_url}/videos"
    cmd = ["python3", "-m", "yt_dlp", "--flat-playlist", "-J", "--playlist-end", "500"] + get_ytdlp_base_args(target_url) + [target_url]
    
    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to execute yt-dlp: {str(e)}")

    if res.returncode != 0 and target_url != base_url:
        cmd_fallback = ["python3", "-m", "yt_dlp", "--flat-playlist", "-J", "--playlist-end", "500"] + get_ytdlp_base_args(base_url) + [base_url]
        try:
            res_fallback = subprocess.run(
                cmd_fallback,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True
            )
            if res_fallback.returncode == 0 and res_fallback.stdout.strip():
                res = res_fallback
        except Exception:
            pass

    if res.returncode != 0:
        err = (res.stderr or "").lower()
        platform_name = "TikTok" if is_tiktok else "YouTube"
        if "404" in err or "not found" in err:
            raise HTTPException(status_code=404, detail=f"Channel not found on {platform_name}.")
        err_msg = (res.stderr or "").strip()[:200]
        raise HTTPException(status_code=502, detail=f"Failed to fetch channel from {platform_name}: {err_msg}")

    try:
        stdout = (res.stdout or "").strip()
        start_brace = stdout.find("{")
        end_brace = stdout.rfind("}")
        if start_brace != -1 and end_brace != -1:
            data = json.loads(stdout[start_brace:end_brace + 1])
        else:
            data = json.loads(stdout)
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to parse yt-dlp response: {str(e)}")

    if not data or not isinstance(data, dict):
        return {
            "channel": "YouTube Channel",
            "channel_id": "",
            "channel_url": base_url,
            "avatar": "",
            "count": 0,
            "videos": [],
            "items": [],
            "results": []
        }

    channel_name = data.get("channel") or data.get("uploader") or data.get("title") or "YouTube Channel"
    if channel_name.endswith(" - Videos"):
        channel_name = channel_name[:-9]
        
    channel_id = data.get("channel_id") or data.get("id") or ""
    channel_url = data.get("channel_url") or data.get("uploader_url") or base_url

    avatar = ""
    thumbnails = data.get("thumbnails") or []
    if isinstance(thumbnails, list):
        for thumb in reversed(thumbnails):
            if isinstance(thumb, dict) and thumb.get("id") in ("avatar_uncropped", "avatar"):
                avatar = thumb.get("url") or ""
                break
        if not avatar:
            for thumb in reversed(thumbnails):
                if isinstance(thumb, dict) and thumb.get("height") and thumb.get("width") and thumb["height"] == thumb["width"]:
                    avatar = thumb.get("url") or ""
                    break
        if not avatar and thumbnails and isinstance(thumbnails[-1], dict):
            avatar = thumbnails[-1].get("url") or ""

    raw_entries = data.get("entries") or []
    videos = []
    seen_ids = set()

    for entry in raw_entries:
        if not isinstance(entry, dict):
            continue
        vid_id = entry.get("id") or ""
        video_url = entry.get("url") or ""

        if not vid_id and video_url:
            m = re.search(r"(?:v=|/v/|youtu\.be/|/shorts/)([\w-]{11})", video_url)
            if m:
                vid_id = m.group(1)

        if not vid_id:
            continue

        if vid_id in seen_ids:
            continue
        seen_ids.add(vid_id)

        if not video_url or not video_url.startswith("http"):
            if is_tiktok:
                uploader = entry.get("uploader") or entry.get("uploader_id") or channel_name
                if uploader and not uploader.startswith("@"):
                    uploader = f"@{uploader}"
                video_url = f"https://www.tiktok.com/{uploader}/video/{vid_id}" if uploader else f"https://www.tiktok.com/video/{vid_id}"
            else:
                video_url = f"https://www.youtube.com/watch?v={vid_id}"

        title = entry.get("title") or ""

        # Duration
        dur = entry.get("duration")
        duration_str = entry.get("duration_string") or format_duration(dur)

        # Thumbnail
        thumb = entry.get("thumbnail") or ""
        if not thumb:
            entry_thumbs = entry.get("thumbnails") or []
            if isinstance(entry_thumbs, list) and entry_thumbs:
                for t in reversed(entry_thumbs):
                    if isinstance(t, dict) and t.get("url"):
                        thumb = t["url"]
                        break
        if not thumb:
            if not is_tiktok:
                thumb = f"https://i.ytimg.com/vi/{vid_id}/hqdefault.jpg"

        videos.append({
            "id": vid_id,
            "url": video_url,
            "title": title,
            "duration": duration_str,
            "thumbnail": thumb,
            "type": "video"
        })

    return {
        "channel": channel_name,
        "channel_id": channel_id,
        "channel_url": channel_url,
        "avatar": avatar,
        "count": len(videos),
        "videos": videos,
        "items": videos,
        "results": videos
    }


async def fetch_and_parse_channel_playlists(channel_input: str) -> dict:
    base_url = normalize_channel_url(channel_input)
    if not base_url:
        raise HTTPException(status_code=400, detail="Invalid channel URL or identifier.")
        
    if "tiktok.com" in base_url:
        return {
            "channel": "TikTok Creator",
            "channel_id": "",
            "channel_url": base_url,
            "count": 0,
            "playlists": []
        }
        
    target_url = f"{base_url}/playlists"
    try:
        html = await fetch_youtube_html(target_url)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise HTTPException(status_code=404, detail="Channel not found on YouTube.")
        raise HTTPException(status_code=502, detail=f"Failed to fetch channel from YouTube (HTTP {e.code}).")
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Failed to fetch channel from YouTube: {str(e)}")

    data = extract_yt_initial_data(html)
    if not data:
        try:
            html = await fetch_youtube_html(base_url)
            data = extract_yt_initial_data(html)
        except Exception:
            pass

    if not data:
        return {
            "channel": "YouTube Channel",
            "channel_id": "",
            "channel_url": base_url,
            "avatar": "",
            "count": 0,
            "playlists": [],
            "items": [],
            "results": []
        }

    channel_meta = extract_channel_metadata(data)
    channel_name = channel_meta.get('title') or 'YouTube Channel'
    
    tab_content, _ = find_tab_content(data, ('Playlists',))
    playlists = extract_playlists_from_tab_content(tab_content, channel_name=channel_name)
    
    if not playlists:
        tabs = data.get('contents', {}).get('twoColumnBrowseResultsRenderer', {}).get('tabs', [])
        for t in tabs:
            tc = t.get('tabRenderer', {}).get('content', {})
            if tc:
                pls = extract_playlists_from_tab_content(tc, channel_name=channel_name)
                if pls:
                    playlists = pls
                    break

    return {
        "channel": channel_name,
        "channel_id": channel_meta.get('channel_id', ''),
        "channel_url": channel_meta.get('channel_url') or base_url,
        "avatar": channel_meta.get('avatar', ''),
        "count": len(playlists),
        "playlists": playlists,
        "items": playlists,
        "results": playlists
    }


# ---------------------------------------------------------------------------
# Search & Channel Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/search")
async def search_youtube(q: str = Query(...)):
    if not q.strip():
        raise HTTPException(status_code=400, detail="Query cannot be empty")
    
    try:
        url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(q)}"
        html = await fetch_youtube_html(url)
        
        data = extract_yt_initial_data(html)
        if not data:
            match = re.search(r'var ytInitialData = (\{.*?\});</script>', html)
            if match:
                data = json.loads(match.group(1))
                
        if not data:
            return {"results": []}
            
        # Navigate through the JSON structure safely
        contents = []
        try:
            primary_contents = data['contents']['twoColumnSearchResultsRenderer']['primaryContents']['sectionListRenderer']['contents']
            for section in primary_contents:
                if 'itemSectionRenderer' in section:
                    contents.extend(section['itemSectionRenderer']['contents'])
        except KeyError:
            return {"results": []}
            
        results = []
        for item in contents:
            if 'videoRenderer' in item:
                vr = item['videoRenderer']
                try:
                    results.append({
                        'type': 'video',
                        'id': vr['videoId'],
                        'url': f"https://www.youtube.com/watch?v={vr['videoId']}",
                        'title': vr['title']['runs'][0]['text'],
                        'channel': vr.get('longBylineText', {}).get('runs', [{}])[0].get('text', ''),
                        'duration': vr.get('lengthText', {}).get('simpleText', ''),
                        'thumbnail': vr['thumbnail']['thumbnails'][-1]['url']
                    })
                except (KeyError, IndexError):
                    continue
            elif 'channelRenderer' in item:
                cr = item['channelRenderer']
                try:
                    results.append({
                        'type': 'channel',
                        'id': cr['channelId'],
                        'url': f"https://www.youtube.com/channel/{cr['channelId']}",
                        'title': cr['title']['simpleText'],
                        'channel': cr['title']['simpleText'],
                        'handle': cr.get('subscriberCountText', {}).get('simpleText', ''),
                        'thumbnail': cr['thumbnail']['thumbnails'][-1]['url']
                    })
                except (KeyError, IndexError):
                    continue
            elif 'lockupViewModel' in item:
                lvm = item['lockupViewModel']
                try:
                    ctype = lvm.get('contentType', '')
                    content_id = lvm.get('contentId', '')
                    meta = lvm.get('metadata', {}).get('lockupMetadataViewModel', {})
                    title = meta.get('title', {}).get('content', '')
                    img = lvm.get('contentImage', {}).get('thumbnailViewModel', {})
                    sources = img.get('image', {}).get('sources', [])
                    thumb = sources[-1].get('url') if sources else ''
                    
                    if 'CHANNEL' in ctype:
                        results.append({
                            'type': 'channel',
                            'id': content_id,
                            'url': f"https://www.youtube.com/channel/{content_id}",
                            'title': title,
                            'channel': title,
                            'handle': '',
                            'thumbnail': thumb
                        })
                    elif 'VIDEO' in ctype or content_id:
                        duration = ''
                        overlays = img.get('overlays', [])
                        for ov in overlays:
                            badges = ov.get('thumbnailBottomOverlayViewModel', {}).get('badges', [])
                            for b in badges:
                                txt = b.get('thumbnailBadgeViewModel', {}).get('text')
                                if txt:
                                    duration = txt
                                    break
                            if duration:
                                break
                        results.append({
                            'type': 'video',
                            'id': content_id,
                            'url': f"https://www.youtube.com/watch?v={content_id}",
                            'title': title,
                            'channel': '',
                            'duration': duration,
                            'thumbnail': thumb or f"https://i.ytimg.com/vi/{content_id}/hqdefault.jpg"
                        })
                except Exception:
                    continue
                    
        return {"results": results[:15]}
        
    except Exception as e:
        print(f"Search error: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/channel/videos")
async def get_channel_videos(
    url: Optional[str] = Query(None),
    channel: Optional[str] = Query(None),
    handle: Optional[str] = Query(None),
    channel_id: Optional[str] = Query(None),
    id: Optional[str] = Query(None),
    q: Optional[str] = Query(None)
):
    inp = url or channel or handle or channel_id or id or q
    if not inp or not inp.strip():
        raise HTTPException(status_code=400, detail="Channel URL, handle, or ID is required.")
    return await fetch_and_parse_channel_videos(inp)


@app.post("/api/channel/videos")
async def post_channel_videos(req: ChannelQueryRequest):
    inp = req.url or req.channel or req.handle or req.channel_id or req.id or req.q
    if not inp or not inp.strip():
        raise HTTPException(status_code=400, detail="Channel URL, handle, or ID is required.")
    return await fetch_and_parse_channel_videos(inp)


@app.get("/api/channel/playlists")
async def get_channel_playlists(
    url: Optional[str] = Query(None),
    channel: Optional[str] = Query(None),
    handle: Optional[str] = Query(None),
    channel_id: Optional[str] = Query(None),
    id: Optional[str] = Query(None),
    q: Optional[str] = Query(None)
):
    inp = url or channel or handle or channel_id or id or q
    if not inp or not inp.strip():
        raise HTTPException(status_code=400, detail="Channel URL, handle, or ID is required.")
    return await fetch_and_parse_channel_playlists(inp)


@app.post("/api/channel/playlists")
async def post_channel_playlists(req: ChannelQueryRequest):
    inp = req.url or req.channel or req.handle or req.channel_id or req.id or req.q
    if not inp or not inp.strip():
        raise HTTPException(status_code=400, detail="Channel URL, handle, or ID is required.")
    return await fetch_and_parse_channel_playlists(inp)

@app.get("/api/playlist-info")
async def get_playlist_info(url: str):
    if not is_valid_media_url(url):
        raise HTTPException(status_code=400, detail="Invalid media URL. Must be from YouTube or TikTok.")
    
    cmd = ["yt-dlp", "--flat-playlist", "--yes-playlist", "-J"]
    if "youtube.com" in url or "youtu.be" in url:
        cmd.extend(["--compat-options", "no-youtube-unavailable-videos"])
    cmd.extend(get_ytdlp_base_args(url))
    cmd.append(url)
    try:
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        stdout, stderr = await proc.communicate()
        
        if proc.returncode == 0:
            info = json.loads(stdout)
            count = info.get('playlist_count')
            if count is None:
                entries = info.get('entries', [])
                count = len(entries)
                
            title = info.get('title', 'Unknown Playlist')
            return {"count": count, "title": title}
        else:
            raise HTTPException(status_code=400, detail="Could not fetch playlist info")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

def parse_date_string(date_str: str) -> date:
    cleaned = date_str.strip()
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y/%m/%d", "%Y.%m.%d"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"Unable to parse date string '{date_str}'. Expected format: YYYY-MM-DD or YYYYMMDD.")

def extract_entry_date(entry: dict) -> Optional[date]:
    upload_date = entry.get('upload_date')
    if upload_date and isinstance(upload_date, str) and len(upload_date) == 8 and upload_date.isdigit():
        try:
            return datetime.strptime(upload_date, "%Y%m%d").date()
        except ValueError:
            pass
    ts = entry.get('timestamp') or entry.get('release_timestamp')
    if ts is not None:
        try:
            return datetime.fromtimestamp(float(ts)).date()
        except Exception:
            pass
    return None

async def resolve_entry_date(entry: dict) -> Optional[date]:
    d = extract_entry_date(entry)
    if d is not None:
        return d
    video_url = entry.get('url') or entry.get('webpage_url')
    if not video_url and entry.get('id'):
        if "tiktok" in str(entry.get('extractor', '')) or "tiktok" in str(entry.get('webpage_url', '')):
            video_url = f"https://www.tiktok.com/video/{entry['id']}"
        else:
            video_url = f"https://www.youtube.com/watch?v={entry['id']}"
    if not video_url:
        return None
    try:
        cmd = ["yt-dlp", "-J", "--no-playlist"] + get_ytdlp_base_args(video_url) + [video_url]
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await proc.communicate()
        if proc.returncode == 0:
            info = json.loads(stdout)
            if 'upload_date' in info:
                entry['upload_date'] = info['upload_date']
            if 'timestamp' in info:
                entry['timestamp'] = info['timestamp']
            return extract_entry_date(entry)
    except Exception:
        pass
    return None

async def find_boundary_index_pid(
    entries: list,
    target_date: date,
    is_upper_bound: bool,
    min_step_threshold_days: float = 1.0,
    kp: float = 0.65,
    ki: float = 0.05,
    kd: float = 0.25
) -> int:
    n = len(entries)
    if n == 0:
        return 0

    date_0 = await resolve_entry_date(entries[0])
    date_last = await resolve_entry_date(entries[-1])

    if is_upper_bound:
        # First index where date <= target_date (newest qualifying item)
        if date_0 is not None and date_0 <= target_date:
            return 0
        if date_last is not None and date_last > target_date:
            return n
    else:
        # First index where date < target_date (boundary where items become too old)
        if date_0 is not None and date_0 < target_date:
            return 0
        if date_last is not None and date_last >= target_date:
            return n

    low = 0
    high = n - 1
    curr = (low + high) // 2
    integral = 0.0
    prev_error = 0.0

    max_iterations = (n.bit_length() + 2) * 2
    iteration = 0

    while low + 1 < high and iteration < max_iterations:
        iteration += 1
        date_curr = await resolve_entry_date(entries[curr])

        if date_curr is None:
            curr = (low + high) // 2
            continue

        # Measure temporal delta in days:
        temporal_delta_days = float((date_curr - target_date).days)

        if is_upper_bound:
            if date_curr <= target_date:
                high = curr
            else:
                low = curr
        else:
            if date_curr < target_date:
                high = curr
            else:
                low = curr

        if low + 1 >= high:
            break

        # Apply minimum 1-day step threshold to avoid hourly oscillation
        if abs(temporal_delta_days) < min_step_threshold_days:
            error = 0.0
        else:
            error = temporal_delta_days

        # PID step computation
        integral += error
        integral = max(-30.0, min(30.0, integral))  # Anti-windup
        derivative = error - prev_error
        prev_error = error

        pid_output = kp * error + ki * integral + kd * derivative

        date_low = await resolve_entry_date(entries[low])
        date_high = await resolve_entry_date(entries[high])
        if date_low and date_high and date_low > date_high:
            bracket_span_days = max(1.0, float((date_low - date_high).days))
            density = float(high - low) / bracket_span_days
        else:
            density = 1.0

        pid_step = pid_output * density

        mid = (low + high) // 2
        if abs(temporal_delta_days) < min_step_threshold_days:
            next_idx = mid
        else:
            pid_target = int(round(curr + pid_step))
            pid_clamped = max(low + 1, min(high - 1, pid_target))
            # Guaranteed logarithmic bracket shrinkage blended with PID guidance
            next_idx = int(round(0.5 * pid_clamped + 0.5 * mid))
            next_idx = max(low + 1, min(high - 1, next_idx))

        curr = next_idx

    return high

def format_channel_entries(entries: list, channel_url: Optional[str] = None) -> list:
    result_items = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        vid_id = entry.get('id')
        url = entry.get('url') or entry.get('webpage_url')
        if not url and vid_id:
            is_tiktok = (
                (bool(channel_url) and "tiktok" in channel_url.lower())
                or "tiktok" in str(entry.get('extractor', '')).lower()
                or "tiktok" in str(entry.get('webpage_url', '')).lower()
            )
            if is_tiktok:
                uploader = entry.get('uploader') or entry.get('uploader_id')
                if uploader and not uploader.startswith('@'):
                    uploader = f"@{uploader}"
                url = f"https://www.tiktok.com/{uploader}/video/{vid_id}" if uploader else f"https://www.tiktok.com/video/{vid_id}"
            else:
                url = f"https://www.youtube.com/watch?v={vid_id}"
        if url:
            d = extract_entry_date(entry)
            d_str = d.strftime("%Y-%m-%d") if d else ""
            result_items.append({
                "id": vid_id or "",
                "url": url,
                "title": entry.get('title') or 'Unknown Title',
                "upload_date": d_str
            })
    return result_items

async def scan_entries_date_range_pid(entries: list, date_from: date, date_to: date) -> list:
    if not entries:
        return []

    # Verify chronological descending order; reverse if channel tab is ascending
    d0 = await resolve_entry_date(entries[0])
    d_last = await resolve_entry_date(entries[-1])
    if d0 and d_last and d0 < d_last:
        entries = list(reversed(entries))

    # Resolve boundary indices
    start_idx = await find_boundary_index_pid(entries, date_to, is_upper_bound=True)
    end_idx = await find_boundary_index_pid(entries, date_from, is_upper_bound=False)

    if start_idx >= end_idx:
        return []

    # Slice target items
    target_entries = entries[start_idx:end_idx]
    return format_channel_entries(target_entries)

async def fetch_channel_tab_entries(tab_url: str):
    cmd = [
        "yt-dlp",
        "--flat-playlist",
        "--yes-playlist",
        "-J",
    ]
    if "youtube.com" in tab_url or "youtu.be" in tab_url:
        cmd.extend(["--compat-options", "no-youtube-unavailable-videos"])
    cmd.extend(get_ytdlp_base_args(tab_url))
    cmd.append(tab_url)
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
        )
        stdout, _ = await proc.communicate()
        if proc.returncode == 0:
            info = json.loads(stdout)
            title = info.get('channel') or info.get('uploader') or info.get('title') or ('TikTok Creator' if 'tiktok' in tab_url else 'YouTube Channel')
            entries = info.get('entries') or []
            return title, entries
    except Exception as e:
        print(f"Error fetching channel tab {tab_url}: {e}")
    return None, []

def determine_channel_tab_urls(url: str, media_types: Optional[List[str]]) -> List[str]:
    if "tiktok.com" in url:
        return [url]
    base_url = re.sub(r'/(videos|shorts|streams|featured)/?$', '', url.rstrip('/'))
    types = [t.lower() for t in (media_types or ['all'])]
    if 'all' in types:
        return [f"{base_url}/videos", f"{base_url}/shorts", f"{base_url}/streams"]
    
    urls = []
    if 'videos' in types:
        urls.append(f"{base_url}/videos")
    if 'shorts' in types:
        urls.append(f"{base_url}/shorts")
    if 'streams' in types:
        urls.append(f"{base_url}/streams")
    return urls if urls else [url]

async def scan_channel_date_range(request: ChannelScanRequest):
    if not is_valid_media_url(request.url):
        raise HTTPException(status_code=400, detail="Invalid channel URL. Must be from YouTube or TikTok.")

    raw_from = request.date_from.strip() if request.date_from and request.date_from.strip() else None
    raw_to = request.date_to.strip() if request.date_to and request.date_to.strip() else None

    tab_urls = determine_channel_tab_urls(request.url, request.media_types)
    all_matched_items = []
    channel_name = None
    found_any_tab = False

    # Default to all videos if no timeframe/dates are entered
    if not raw_from and not raw_to:
        for tab_url in tab_urls:
            title, entries = await fetch_channel_tab_entries(tab_url)
            if title and not channel_name:
                channel_name = title
            if entries:
                found_any_tab = True
                matched = format_channel_entries(entries, tab_url)
                all_matched_items.extend(matched)

        if not found_any_tab:
            title, entries = await fetch_channel_tab_entries(request.url)
            if title and not channel_name:
                channel_name = title
            if entries:
                matched = format_channel_entries(entries, request.url)
                all_matched_items.extend(matched)

        unique_items = []
        seen_ids = set()
        for item in all_matched_items:
            vid_id = item.get('id') or item.get('url')
            if vid_id and vid_id not in seen_ids:
                seen_ids.add(vid_id)
                unique_items.append(item)

        return {
            "channel_title": channel_name or "Channel",
            "count": len(unique_items),
            "date_from": raw_from or 'All time',
            "date_to": raw_to or 'Present',
            "items": unique_items
        }

    # One or both dates provided: default missing date_to to today, date_from to 2005-01-01
    effective_date_from = raw_from if raw_from else "2005-01-01"
    effective_date_to = raw_to if raw_to else date.today().strftime("%Y-%m-%d")

    try:
        target_date_from = parse_date_string(effective_date_from)
        target_date_to = parse_date_string(effective_date_to)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    if target_date_from > target_date_to:
        raise HTTPException(status_code=400, detail="From Date cannot be later than To Date.")

    for tab_url in tab_urls:
        title, entries = await fetch_channel_tab_entries(tab_url)
        if title and not channel_name:
            channel_name = title
        if entries:
            found_any_tab = True
            matched = await scan_entries_date_range_pid(entries, target_date_from, target_date_to)
            all_matched_items.extend(matched)

    if not found_any_tab:
        title, entries = await fetch_channel_tab_entries(request.url)
        if title and not channel_name:
            channel_name = title
        if entries:
            matched = await scan_entries_date_range_pid(entries, target_date_from, target_date_to)
            all_matched_items.extend(matched)

    unique_items = []
    seen_ids = set()
    for item in all_matched_items:
        vid_id = item.get('id') or item.get('url')
        if vid_id and vid_id not in seen_ids:
            seen_ids.add(vid_id)
            unique_items.append(item)

    return {
        "channel_title": channel_name or "Channel",
        "count": len(unique_items),
        "date_from": effective_date_from,
        "date_to": effective_date_to,
        "items": unique_items
    }

@app.post("/api/channel-scan")
async def channel_scan_endpoint(request: ChannelScanRequest):
    return await scan_channel_date_range(request)

@app.post("/api/download")
async def add_download(request: DownloadRequest):
    # Support batch channel items
    if request.items:
        queued_count = 0
        for item in request.items:
            video_url = item.get('url') or item.get('webpage_url')
            if not video_url and item.get('id'):
                if "tiktok" in str(item.get('extractor', '')) or "tiktok" in str(item.get('webpage_url', '')):
                    video_url = f"https://www.tiktok.com/video/{item['id']}"
                else:
                    video_url = f"https://www.youtube.com/watch?v={item['id']}"
            if video_url and is_valid_media_url(video_url):
                task_id = secrets.token_hex(8)
                task = {
                    "id": task_id,
                    "url": video_url,
                    "status": "queued",
                    "added_at": datetime.now().isoformat(),
                    "title": item.get('title') or 'Unknown Title',
                    "size": "Calculating...",
                    "progress": 0.0,
                    "eta": "",
                    "cancelled": False,
                    "metadata_fetched": True
                }
                if state_lock:
                    async with state_lock:
                        queued_tasks.append(task)
                        persist_state_unlocked()
                else:
                    queued_tasks.append(task)
                    persist_state_unlocked()
                await queue.put(task)
                queued_count += 1
        return {"message": f"Successfully queued {queued_count} videos", "count": queued_count}

    if not request.url or not is_valid_media_url(request.url):
        raise HTTPException(status_code=400, detail="Invalid media URL. Must be from YouTube or TikTok.")
        
    if request.is_playlist:
        if state_lock:
            async with state_lock:
                if request.url not in pending_playlists:
                    pending_playlists.append(request.url)
                persist_state_unlocked()
        else:
            if request.url not in pending_playlists:
                pending_playlists.append(request.url)
            persist_state_unlocked()
        asyncio.create_task(fetch_playlist(request.url))
        return {"message": "Parsing playlist in background...", "task_id": "playlist"}
        
    task_id = secrets.token_hex(8)
    task = {
        "id": task_id,
        "url": request.url,
        "status": "queued",
        "added_at": datetime.now().isoformat(),
        "title": "Fetching metadata...",
        "size": "Calculating...",
        "progress": 0.0,
        "eta": "",
        "cancelled": False,
        "metadata_fetched": False
    }
    
    if state_lock:
        async with state_lock:
            queued_tasks.append(task)
            persist_state_unlocked()
    else:
        queued_tasks.append(task)
        persist_state_unlocked()
        
    await queue.put(task)
    asyncio.create_task(fetch_metadata(task))
    
    return {"message": "Added to queue", "task_id": task_id}

@app.get("/api/status")
async def get_status():
    if state_lock:
        async with state_lock:
            return {
                "current": current_task,
                "queued": list(queued_tasks),
                "history": list(history)
            }
    else:
        return {
            "current": current_task,
            "queued": list(queued_tasks),
            "history": list(history)
        }

@app.delete("/api/cancel/{task_id}")
async def cancel_task(task_id: str):
    global active_process, current_task
    
    async with state_lock:
        for t in queued_tasks:
            if t['id'] == task_id:
                t['cancelled'] = True
                t['status'] = 'cancelled'
                queued_tasks.remove(t)
                history.insert(0, t)
                persist_state_unlocked()
                return {"message": "Queued task cancelled"}
                
        if current_task and current_task['id'] == task_id:
            current_task['cancelled'] = True
            persist_state_unlocked()
            if active_process and active_process.returncode is None:
                try:
                    active_process.terminate()
                except Exception:
                    pass
            return {"message": "Active task cancelled"}
            
    raise HTTPException(status_code=404, detail="Task not found")

# ---------------------------------------------------------------------------
# Auto-Monitor Subscriptions & Scheduler
# ---------------------------------------------------------------------------

async def enqueue_media_item(
    url: str,
    title: Optional[str] = None,
    playlist_folder: Optional[str] = None,
    playlist_title: Optional[str] = None,
):
    """Enqueue single video into existing download queue."""
    if not url or not is_valid_media_url(url):
        return
    task_id = secrets.token_hex(8)
    task = {
        "id": task_id,
        "url": url,
        "status": "queued",
        "added_at": datetime.now().isoformat(),
        "title": title or "Fetching metadata...",
        "size": "Calculating...",
        "progress": 0.0,
        "eta": "",
        "cancelled": False,
        "metadata_fetched": bool(title)
    }
    if playlist_folder:
        task["playlist_folder"] = playlist_folder
        task["playlist_title"] = playlist_title or playlist_folder
    if state_lock:
        async with state_lock:
            queued_tasks.append(task)
            persist_state_unlocked()
    else:
        queued_tasks.append(task)
        persist_state_unlocked()
    await queue.put(task)
    if not title:
        asyncio.create_task(fetch_metadata(task))


async def check_and_enqueue_subscription(sub: Dict[str, Any]) -> int:
    """Check a subscription for new unseen items and enqueue them."""
    sub_id = sub["id"]
    seen_ids = set(sub.get("seen_ids", []))
    items = await subscriptions.check_subscription_new_videos(sub)

    new_items = [it for it in items if it.get("id") and it["id"] not in seen_ids]
    if not new_items:
        await subscriptions.subscription_manager.update_subscription(
            sub_id,
            last_checked=datetime.utcnow().isoformat()
        )
        return 0

    new_ids = [it["id"] for it in new_items]
    await subscriptions.subscription_manager.add_seen_ids(sub_id, new_ids)

    platform = sub.get("platform") or subscriptions.detect_platform(sub.get("url", ""))
    is_playlist_sub = (
        sub.get("subscription_type") == "playlist"
        or bool(sub.get("playlist_id"))
        or subscriptions.is_youtube_playlist_url(sub.get("url", ""))
    )
    playlist_title: Optional[str] = None
    playlist_folder: Optional[str] = None
    if platform == "youtube" and is_playlist_sub:
        playlist_title = sub.get("title") or sub.get("playlist_id") or "YouTube Playlist"
        playlist_folder = sub.get("playlist_folder") or sanitize_folder_name(playlist_title)

    # Enqueue in chronological/oldest-to-newest order or received order
    for item in reversed(new_items):
        await enqueue_media_item(
            item["url"],
            item.get("title"),
            playlist_folder=playlist_folder,
            playlist_title=playlist_title,
        )

    return len(new_items)


async def auto_monitor_loop():
    """Background loop checking subscriptions when intervals elapse."""
    while True:
        try:
            subs = await subscriptions.subscription_manager.list_subscriptions()
            now_ts = datetime.utcnow().timestamp()

            for sub in subs:
                if subscriptions.should_check_subscription(sub):
                    try:
                        await check_and_enqueue_subscription(sub)
                    except Exception as e:
                        print(f"[AutoMonitor] Error checking subscription {sub.get('id')}: {e}")

        except Exception as e:
            print(f"[AutoMonitor] Scheduler loop error: {e}")

        await asyncio.sleep(5)


@app.get("/api/subscriptions")
async def get_subscriptions():
    return await subscriptions.subscription_manager.list_subscriptions()


@app.post("/api/subscriptions")
async def create_subscription(req: SubscriptionCreateRequest):
    raw_url = (req.url or "").strip()
    if not raw_url:
        raise HTTPException(status_code=400, detail="Creator or channel URL is required.")

    try:
        normalized_day = subscriptions.normalize_schedule_day(req.schedule_day)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    meta = await subscriptions.extract_channel_metadata(raw_url)
    playlist_folder = ""
    if meta.get("subscription_type") == "playlist" and meta.get("platform") == "youtube":
        playlist_folder = sanitize_folder_name(meta.get("title") or meta.get("playlist_id") or "YouTube Playlist")

    sub = await subscriptions.subscription_manager.add_subscription(
        url=meta.get("url") or raw_url,
        title=meta.get("title"),
        platform=meta.get("platform"),
        avatar_url=meta.get("avatar_url"),
        channel_id=meta.get("channel_id"),
        interval_seconds=req.interval_seconds,
        subscription_type=meta.get("subscription_type"),
        playlist_id=meta.get("playlist_id"),
        playlist_folder=playlist_folder,
        schedule_day=normalized_day,
    )
    # Immediately do an initial check to populate initial seen_ids without enqueuing entire backlog
    try:
        items = await subscriptions.check_subscription_new_videos(sub)
        if items:
            initial_ids = [it["id"] for it in items if it.get("id")]
            sub = await subscriptions.subscription_manager.add_seen_ids(sub["id"], initial_ids) or sub
    except Exception as e:
        print(f"[Subscriptions] Initial check error: {e}")

    return sub


@app.delete("/api/subscriptions/{sub_id}")
async def delete_subscription(sub_id: str):
    success = await subscriptions.subscription_manager.delete_subscription(sub_id)
    if not success:
        raise HTTPException(status_code=404, detail="Subscription not found.")
    return {"message": "Subscription deleted successfully"}


@app.patch("/api/subscriptions/{sub_id}")
async def update_subscription(sub_id: str, req: SubscriptionUpdateRequest):
    schedule_day_arg: Optional[str] = None
    if req.schedule_day is not None:
        try:
            schedule_day_arg = subscriptions.normalize_schedule_day(req.schedule_day) or ""
        except ValueError as ve:
            raise HTTPException(status_code=400, detail=str(ve))

    updated = await subscriptions.subscription_manager.update_subscription(
        sub_id=sub_id,
        enabled=req.enabled,
        interval_seconds=req.interval_seconds,
        title=req.title,
        schedule_day=schedule_day_arg,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Subscription not found.")
    return updated


@app.post("/api/subscriptions/{sub_id}/check")
async def trigger_subscription_check(sub_id: str):
    sub = await subscriptions.subscription_manager.get_subscription(sub_id)
    if not sub:
        raise HTTPException(status_code=404, detail="Subscription not found.")
    new_count = await check_and_enqueue_subscription(sub)
    updated_sub = await subscriptions.subscription_manager.get_subscription(sub_id)
    return {
        "message": f"Check completed. Found {new_count} new video(s).",
        "new_count": new_count,
        "subscription": updated_sub
    }


frontend_dir = "/app/frontend" if os.path.exists("/app/frontend") else os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.exists(frontend_dir):
    app.mount("/", CacheControlledStaticFiles(directory=frontend_dir, html=True), name="frontend")
