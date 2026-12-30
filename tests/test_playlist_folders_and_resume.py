import asyncio
import json
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

os.environ["AUTH_DISABLED"] = "true"

from backend import main
from backend import queue_state


class TestPlaylistFoldersAndResume(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state_file = os.path.join(self.temp_dir.name, "queue_state.json")
        self.env_patcher = patch.dict(
            os.environ,
            {
                "QUEUE_STATE_FILE_PATH": self.state_file,
                "DOWNLOAD_MAX_RETRIES": "3",
                "DOWNLOAD_RETRY_BASE_DELAY": "0",
                "DOWNLOAD_RETRY_MAX_DELAY": "1",
            },
        )
        self.env_patcher.start()

        main.queue = asyncio.Queue()
        main.state_lock = asyncio.Lock()
        main.queued_tasks = []
        main.history = []
        main.pending_playlists = []
        main.current_task = None
        main.active_process = None
        main.shutting_down = False

    async def asyncTearDown(self):
        main.shutting_down = False
        tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.env_patcher.stop()
        self.temp_dir.cleanup()

    # -------------------------------------------------------------------------
    # Folder Sanitization & Media Directory Routing
    # -------------------------------------------------------------------------
    def test_sanitize_folder_name(self):
        self.assertEqual(main.sanitize_folder_name("My Cool Playlist"), "My Cool Playlist")
        self.assertEqual(
            main.sanitize_folder_name('Tech: "Reviews" <2026> / Part 1? * | \\'),
            "Tech_ _Reviews_ _2026_ _ Part 1_ _ _ _",
        )
        self.assertEqual(main.sanitize_folder_name("../../etc/passwd"), "____etc_passwd")
        self.assertEqual(main.sanitize_folder_name("...   ..."), "YouTube Playlist")
        self.assertEqual(main.sanitize_folder_name(""), "YouTube Playlist")
        self.assertEqual(main.sanitize_folder_name(None), "YouTube Playlist")
        long_name = "A" * 200
        self.assertEqual(len(main.sanitize_folder_name(long_name)), 120)

    def test_get_media_dir_with_playlist_folder(self):
        env_clean = {
            k: v
            for k, v in os.environ.items()
            if k not in ("MEDIA_DIR", "TIKTOK_MEDIA_DIR", "YOUTUBE_MEDIA_DIR")
        }
        with patch.dict(os.environ, env_clean, clear=True):
            self.assertEqual(
                main.get_media_dir("https://www.youtube.com/watch?v=abc", "Science Videos"),
                "/app/media/Science Videos",
            )
            # Traversal attempt is sanitized
            self.assertEqual(
                main.get_media_dir("https://www.youtube.com/watch?v=abc", "../../evil"),
                "/app/media/____evil",
            )
            # TikTok ignores playlist_folder
            self.assertEqual(
                main.get_media_dir("https://www.tiktok.com/@user/video/123", "Some Playlist"),
                "/app/media/tiktok",
            )

        with patch.dict(os.environ, {"MEDIA_DIR": "/mnt/jellyfin"}):
            self.assertEqual(
                main.get_media_dir("https://www.youtube.com/watch?v=abc", "Playlist One"),
                "/mnt/jellyfin/Playlist One",
            )

        with patch.dict(os.environ, {"YOUTUBE_MEDIA_DIR": "/mnt/yt"}):
            self.assertEqual(
                main.get_media_dir("https://www.youtube.com/watch?v=abc", "Playlist Two"),
                "/mnt/yt/Playlist Two",
            )

    # -------------------------------------------------------------------------
    # Playlist Fetching Sets Playlist Folder
    # -------------------------------------------------------------------------
    async def test_fetch_playlist_sets_youtube_playlist_folder(self):
        payload = {
            "id": "PL12345",
            "title": "Python: Deep Dive / 2026",
            "entries": [
                {"id": "vid1", "title": "Episode 1"},
                {"id": "vid2", "title": "Episode 2"},
            ],
        }
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = AsyncMock(return_value=(json.dumps(payload).encode("utf-8"), b""))

        with patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=mock_proc)):
            await main.fetch_playlist("https://www.youtube.com/playlist?list=PL12345")

        self.assertEqual(len(main.queued_tasks), 2)
        for t in main.queued_tasks:
            self.assertEqual(t["playlist_title"], "Python: Deep Dive / 2026")
            self.assertEqual(t["playlist_folder"], "Python_ Deep Dive _ 2026")
        self.assertEqual(main.pending_playlists, [])

    async def test_fetch_playlist_tiktok_omits_playlist_folder(self):
        payload = {
            "id": "col123",
            "title": "TikTok Collection",
            "entries": [
                {"id": "7106594312292453675", "uploader": "creator", "title": "Clip 1"},
            ],
        }
        mock_proc = MagicMock()
        mock_proc.returncode = 0
        mock_proc.communicate = AsyncMock(return_value=(json.dumps(payload).encode("utf-8"), b""))

        with patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=mock_proc)):
            await main.fetch_playlist("https://www.tiktok.com/@creator/collection/col123")

        self.assertEqual(len(main.queued_tasks), 1)
        self.assertNotIn("playlist_folder", main.queued_tasks[0])

    # -------------------------------------------------------------------------
    # Worker Output Path & yt-dlp Resume Flags
    # -------------------------------------------------------------------------
    async def test_download_worker_playlist_folder_and_resume_flags(self):
        mock_proc = MagicMock()
        mock_proc.stdout.readline = AsyncMock(return_value=b"")
        mock_proc.wait = AsyncMock(return_value=0)
        mock_proc.returncode = 0

        task = {
            "id": "task_pl_1",
            "url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
            "title": "Video 1",
            "playlist_title": "My Playlist",
            "playlist_folder": "My Playlist",
            "metadata_fetched": True,
            "cancelled": False,
        }

        with patch.dict(os.environ, {"YOUTUBE_MEDIA_DIR": "/jellyfin/yt"}), \
             patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=mock_proc)) as mock_exec, \
             patch("os.makedirs") as mock_makedirs:
            await main.queue.put(task)
            worker = asyncio.create_task(main.download_worker())
            await main.queue.join()
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass

            mock_makedirs.assert_called_with("/jellyfin/yt/My Playlist", exist_ok=True)
            cmd = mock_exec.call_args[0]
            self.assertIn("--continue", cmd)
            self.assertIn("--part", cmd)
            self.assertIn("--retries", cmd)
            self.assertIn("--fragment-retries", cmd)
            self.assertIn("--retry-sleep", cmd)
            o_idx = cmd.index("-o")
            self.assertTrue(cmd[o_idx + 1].startswith("/jellyfin/yt/My Playlist/"))
            self.assertEqual(task["status"], "completed")

    # -------------------------------------------------------------------------
    # Transient Network Error Retries vs Permanent Errors & Cancellation
    # -------------------------------------------------------------------------
    async def test_transient_network_error_retries_and_succeeds(self):
        call_count = 0

        def make_proc(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            proc = MagicMock()
            if call_count < 3:
                lines = [
                    b"ERROR: Unable to download webpage: Temporary failure in name resolution\n",
                    b"",
                ]
                proc.stdout.readline = AsyncMock(side_effect=lines)
                proc.wait = AsyncMock(return_value=1)
                proc.returncode = 1
            else:
                proc.stdout.readline = AsyncMock(return_value=b"")
                proc.wait = AsyncMock(return_value=0)
                proc.returncode = 0
            return proc

        task = {
            "id": "task_retry_ok",
            "url": "https://www.youtube.com/watch?v=abc123",
            "title": "Flaky Video",
            "metadata_fetched": True,
            "cancelled": False,
        }

        with patch("asyncio.create_subprocess_exec", side_effect=make_proc), \
             patch("os.makedirs"):
            await main.queue.put(task)
            worker = asyncio.create_task(main.download_worker())
            await main.queue.join()
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass

        self.assertEqual(call_count, 3)
        self.assertEqual(task["status"], "completed")
        self.assertEqual(task["retry_count"], 2)
        self.assertNotIn("error", task)

    async def test_permanent_error_does_not_retry(self):
        call_count = 0

        def make_proc(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            proc = MagicMock()
            proc.stdout.readline = AsyncMock(
                side_effect=[b"ERROR: [youtube] abc: Video unavailable\n", b""]
            )
            proc.wait = AsyncMock(return_value=1)
            proc.returncode = 1
            return proc

        task = {
            "id": "task_perm_err",
            "url": "https://www.youtube.com/watch?v=abc",
            "title": "Unavailable Video",
            "metadata_fetched": True,
            "cancelled": False,
        }

        with patch("asyncio.create_subprocess_exec", side_effect=make_proc), \
             patch("os.makedirs"):
            await main.queue.put(task)
            worker = asyncio.create_task(main.download_worker())
            await main.queue.join()
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass

        self.assertEqual(call_count, 1)
        self.assertEqual(task["status"], "failed")
        self.assertIn("Video unavailable", task["error"])

    async def test_cancellation_during_retry_backoff(self):
        def make_proc(*args, **kwargs):
            proc = MagicMock()
            proc.stdout.readline = AsyncMock(
                side_effect=[b"ERROR: Connection reset by peer\n", b""]
            )
            proc.wait = AsyncMock(return_value=1)
            proc.returncode = 1
            return proc

        task = {
            "id": "task_cancel_retry",
            "url": "https://www.youtube.com/watch?v=cancelme",
            "title": "Cancel Retry",
            "metadata_fetched": True,
            "cancelled": False,
        }

        with patch.dict(os.environ, {"DOWNLOAD_RETRY_BASE_DELAY": "10"}), \
             patch("asyncio.create_subprocess_exec", side_effect=make_proc), \
             patch("os.makedirs"):
            await main.queue.put(task)
            worker = asyncio.create_task(main.download_worker())

            while task.get("status") != "retrying":
                await asyncio.sleep(0.01)

            task["cancelled"] = True
            await main.queue.join()
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass

        self.assertEqual(task["status"], "cancelled")

    # -------------------------------------------------------------------------
    # Persistence, Restart Recovery & Graceful Shutdown
    # -------------------------------------------------------------------------
    async def test_container_restart_restores_queue_and_playlists(self):
        saved_current = {
            "id": "cur_1",
            "url": "https://www.youtube.com/watch?v=cur1",
            "status": "downloading",
            "title": "Interrupted Video",
            "playlist_title": "Course",
            "playlist_folder": "Course",
            "metadata_fetched": True,
            "cancelled": False,
        }
        saved_queued = [
            {
                "id": "q_1",
                "url": "https://www.youtube.com/watch?v=q1",
                "status": "queued",
                "title": "Queued Video",
                "metadata_fetched": True,
                "cancelled": False,
            }
        ]
        saved_history = [
            {
                "id": "h_1",
                "url": "https://www.youtube.com/watch?v=h1",
                "status": "completed",
                "title": "Done Video",
            }
        ]
        saved_playlists = ["https://www.youtube.com/playlist?list=PL_RESUME"]

        self.assertTrue(
            queue_state.save_queue_state(
                saved_current, saved_queued, saved_history, saved_playlists
            )
        )

        # Simulate fresh process state after container restart
        main.queue = asyncio.Queue()
        main.queued_tasks = []
        main.history = []
        main.pending_playlists = []
        main.current_task = None

        with patch("backend.main.fetch_playlist", new=AsyncMock()) as mock_fetch_pl:
            await main.restore_queue_state()
            await asyncio.sleep(0)

            self.assertEqual(len(main.queued_tasks), 2)
            self.assertEqual(main.queued_tasks[0]["id"], "cur_1")
            self.assertEqual(main.queued_tasks[0]["status"], "queued")
            self.assertEqual(main.queued_tasks[0]["eta"], "Resuming...")
            self.assertEqual(main.queued_tasks[0]["playlist_folder"], "Course")
            self.assertEqual(main.queued_tasks[1]["id"], "q_1")
            self.assertEqual(len(main.history), 1)
            self.assertEqual(main.history[0]["id"], "h_1")
            mock_fetch_pl.assert_called_once_with("https://www.youtube.com/playlist?list=PL_RESUME")

    async def test_graceful_shutdown_preserves_current_task_on_disk(self):
        proc_terminated = asyncio.Event()
        mock_proc = MagicMock()
        mock_proc.returncode = None

        def do_terminate():
            mock_proc.returncode = -15
            proc_terminated.set()

        mock_proc.terminate = MagicMock(side_effect=do_terminate)

        async def mock_wait():
            await proc_terminated.wait()
            return -15

        async def slow_readline():
            await proc_terminated.wait()
            return b""

        mock_proc.wait = AsyncMock(side_effect=mock_wait)
        mock_proc.stdout.readline = slow_readline

        task = {
            "id": "task_shutdown",
            "url": "https://www.youtube.com/watch?v=shutdown1",
            "title": "In Progress",
            "metadata_fetched": True,
            "cancelled": False,
        }

        with patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=mock_proc)), \
             patch("os.makedirs"):
            await main.queue.put(task)
            worker = asyncio.create_task(main.download_worker())

            while main.active_process is None:
                await asyncio.sleep(0.01)

            await main.shutdown_event()
            await main.queue.join()
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass

        # Should not be marked failed/cancelled or moved to history
        self.assertEqual(task["status"], "downloading")
        self.assertEqual(main.history, [])

        persisted = queue_state.load_queue_state()
        self.assertIsNotNone(persisted["current"])
        self.assertEqual(persisted["current"]["id"], "task_shutdown")

    def test_corrupted_queue_state_recovers_cleanly(self):
        with open(self.state_file, "w", encoding="utf-8") as f:
            f.write("{not valid json!!!")

        loaded = queue_state.load_queue_state()
        self.assertEqual(
            loaded,
            {"current": None, "queued": [], "history": [], "pending_playlists": []},
        )


if __name__ == "__main__":
    unittest.main()
