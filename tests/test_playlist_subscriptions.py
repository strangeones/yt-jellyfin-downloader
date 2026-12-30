import asyncio
import json
import os
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi.testclient import TestClient

from backend import auth
from backend import main
from backend import subscriptions
from backend.subscriptions import (
    SubscriptionManager,
    extract_youtube_playlist_id,
    is_youtube_playlist_url,
    normalize_subscription_url,
)


class TestPlaylistSubscriptions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.sub_file = os.path.join(self.temp_dir.name, "subscriptions.json")
        self.state_file = os.path.join(self.temp_dir.name, "queue_state.json")
        self.manager = SubscriptionManager(file_path=self.sub_file)

        self.auth_temp_dir = tempfile.TemporaryDirectory()
        auth_file = os.path.join(self.auth_temp_dir.name, "auth.json")
        with patch.object(auth, "get_auth_file_path", return_value=auth_file):
            auth.setup_credentials("testuser", "testpassword123")
            token = auth.create_session("testuser")
            self.session_cookie = {"session_token": token}

        self.sub_patcher = patch.object(subscriptions, "subscription_manager", self.manager)
        self.sub_patcher.start()

        self.env_patcher = patch.dict(
            os.environ,
            {
                "QUEUE_STATE_FILE_PATH": self.state_file,
                "YOUTUBE_MEDIA_DIR": "/jellyfin/youtube",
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

        self.client = TestClient(main.app, cookies=self.session_cookie)

    async def asyncTearDown(self):
        main.shutting_down = False
        tasks = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
        for t in tasks:
            t.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        self.sub_patcher.stop()
        self.env_patcher.stop()
        self.temp_dir.cleanup()
        self.auth_temp_dir.cleanup()

    def test_playlist_url_detection_and_normalization(self):
        pl_url = "https://www.youtube.com/playlist?list=PL_YARD_123"
        watch_list_url = "https://www.youtube.com/watch?v=abc123&list=PL_YARD_123&index=2"
        channel_url = "https://www.youtube.com/@TheYard/videos"

        self.assertEqual(extract_youtube_playlist_id(pl_url), "PL_YARD_123")
        self.assertEqual(extract_youtube_playlist_id(watch_list_url), "PL_YARD_123")
        self.assertEqual(extract_youtube_playlist_id(channel_url), "")

        self.assertTrue(is_youtube_playlist_url(pl_url))
        self.assertTrue(is_youtube_playlist_url(watch_list_url))
        self.assertFalse(is_youtube_playlist_url(channel_url))

        self.assertEqual(
            normalize_subscription_url(watch_list_url),
            "https://www.youtube.com/playlist?list=PL_YARD_123",
        )
        self.assertEqual(
            normalize_subscription_url("youtube.com/playlist?list=PL_YARD_123/"),
            "https://www.youtube.com/playlist?list=PL_YARD_123",
        )
        self.assertEqual(
            normalize_subscription_url(channel_url),
            "https://www.youtube.com/@TheYard",
        )

    async def test_extract_playlist_metadata(self):
        rss_xml = (
            b'<?xml version="1.0" encoding="UTF-8"?>'
            b'<feed xmlns="http://www.w3.org/2005/Atom">'
            b"<title>The Yard Podcast</title>"
            b"</feed>"
        )
        html_bytes = b'<meta property="og:image" content="https://i.ytimg.com/vi/ep1/hqdefault.jpg">'

        def fake_urlopen(req, timeout=10):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            resp = MagicMock()
            resp.__enter__ = MagicMock(return_value=resp)
            resp.__exit__ = MagicMock(return_value=False)
            if "feeds/videos.xml" in url:
                resp.read = MagicMock(return_value=rss_xml)
            else:
                resp.read = MagicMock(return_value=html_bytes)
            return resp

        with patch("urllib.request.urlopen", side_effect=fake_urlopen):
            meta = await subscriptions.extract_channel_metadata(
                "https://www.youtube.com/playlist?list=PL_YARD_123"
            )

        self.assertEqual(meta["title"], "The Yard Podcast")
        self.assertEqual(meta["subscription_type"], "playlist")
        self.assertEqual(meta["playlist_id"], "PL_YARD_123")
        self.assertEqual(meta["platform"], "youtube")
        self.assertEqual(meta["avatar_url"], "https://i.ytimg.com/vi/ep1/hqdefault.jpg")
        self.assertEqual(meta["url"], "https://www.youtube.com/playlist?list=PL_YARD_123")

    def test_create_playlist_subscription_api_and_dedup(self):
        mock_meta = {
            "title": "The Yard: Full Episodes",
            "avatar_url": "https://example.com/yard.jpg",
            "channel_id": "",
            "playlist_id": "PL_YARD_123",
            "subscription_type": "playlist",
            "platform": "youtube",
            "url": "https://www.youtube.com/playlist?list=PL_YARD_123",
        }
        initial_items = [
            {"id": "ep1", "url": "https://www.youtube.com/watch?v=ep1", "title": "Ep 1"},
            {"id": "ep2", "url": "https://www.youtube.com/watch?v=ep2", "title": "Ep 2"},
        ]

        with patch("backend.subscriptions.extract_channel_metadata", new=AsyncMock(return_value=mock_meta)), \
             patch("backend.subscriptions.check_subscription_new_videos", new=AsyncMock(return_value=initial_items)):
            res = self.client.post(
                "/api/subscriptions",
                json={"url": "https://www.youtube.com/playlist?list=PL_YARD_123"},
            )
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertEqual(data["subscription_type"], "playlist")
            self.assertEqual(data["playlist_id"], "PL_YARD_123")
            self.assertEqual(data["playlist_folder"], "The Yard_ Full Episodes")
            self.assertEqual(data["seen_ids"], ["ep1", "ep2"])

            # Equivalent watch+list URL deduplicates to the same subscription
            res2 = self.client.post(
                "/api/subscriptions",
                json={"url": "https://www.youtube.com/watch?v=ep2&list=PL_YARD_123"},
            )
            self.assertEqual(res2.status_code, 200)
            self.assertEqual(res2.json()["id"], data["id"])

    async def test_check_subscription_new_videos_playlist_rss_and_fallback(self):
        sub = {
            "id": "sub_pl_1",
            "url": "https://www.youtube.com/playlist?list=PL_YARD_123",
            "platform": "youtube",
            "subscription_type": "playlist",
            "playlist_id": "PL_YARD_123",
        }

        # Case 1: < 15 items in RSS -> uses RSS directly without yt-dlp fallback
        rss_small = [{"id": f"v{i}", "url": f"https://www.youtube.com/watch?v=v{i}", "title": f"V{i}"} for i in range(3)]
        with patch("backend.subscriptions._check_youtube_playlist_rss_sync", return_value=rss_small), \
             patch("backend.subscriptions._check_ytdlp_playlist_fallback", new=AsyncMock()) as mock_fb:
            items = await subscriptions.check_subscription_new_videos(sub)
            self.assertEqual(len(items), 3)
            mock_fb.assert_not_called()

        # Case 2: >= 15 items in RSS -> falls back to full yt-dlp playlist scan
        rss_full = [{"id": f"v{i}", "url": f"https://www.youtube.com/watch?v=v{i}", "title": f"V{i}"} for i in range(15)]
        ytdlp_full = [{"id": f"v{i}", "url": f"https://www.youtube.com/watch?v=v{i}", "title": f"V{i}"} for i in range(42)]
        with patch("backend.subscriptions._check_youtube_playlist_rss_sync", return_value=rss_full), \
             patch("backend.subscriptions._check_ytdlp_playlist_fallback", new=AsyncMock(return_value=ytdlp_full)) as mock_fb:
            items = await subscriptions.check_subscription_new_videos(sub)
            self.assertEqual(len(items), 42)
            mock_fb.assert_called_once()

    async def test_new_playlist_episode_routes_to_playlist_folder(self):
        sub = await self.manager.add_subscription(
            url="https://www.youtube.com/playlist?list=PL_YARD_123",
            title="The Yard Podcast",
            platform="youtube",
            subscription_type="playlist",
            playlist_id="PL_YARD_123",
            playlist_folder="The Yard Podcast",
        )
        await self.manager.add_seen_ids(sub["id"], ["ep1", "ep2"])
        sub = await self.manager.get_subscription(sub["id"])

        feed_items = [
            {"id": "ep1", "url": "https://www.youtube.com/watch?v=ep1", "title": "Episode 1"},
            {"id": "ep2", "url": "https://www.youtube.com/watch?v=ep2", "title": "Episode 2"},
            {"id": "ep3", "url": "https://www.youtube.com/watch?v=ep3", "title": "Episode 3"},
        ]

        with patch("backend.subscriptions.check_subscription_new_videos", new=AsyncMock(return_value=feed_items)):
            count = await main.check_and_enqueue_subscription(sub)

        self.assertEqual(count, 1)
        self.assertEqual(len(main.queued_tasks), 1)
        queued = main.queued_tasks[0]
        self.assertEqual(queued["url"], "https://www.youtube.com/watch?v=ep3")
        self.assertEqual(queued["playlist_folder"], "The Yard Podcast")
        self.assertEqual(queued["playlist_title"], "The Yard Podcast")

        # Verify download_worker routes this new episode into /jellyfin/youtube/The Yard Podcast/
        mock_proc = MagicMock()
        mock_proc.stdout.readline = AsyncMock(return_value=b"")
        mock_proc.wait = AsyncMock(return_value=0)
        mock_proc.returncode = 0

        with patch("asyncio.create_subprocess_exec", new=AsyncMock(return_value=mock_proc)) as mock_exec, \
             patch("os.makedirs") as mock_makedirs:
            worker = asyncio.create_task(main.download_worker())
            await main.queue.join()
            worker.cancel()
            try:
                await worker
            except asyncio.CancelledError:
                pass

        mock_makedirs.assert_called_with("/jellyfin/youtube/The Yard Podcast", exist_ok=True)
        cmd = mock_exec.call_args[0]
        o_idx = cmd.index("-o")
        self.assertTrue(cmd[o_idx + 1].startswith("/jellyfin/youtube/The Yard Podcast/"))

    def test_normalize_schedule_day_and_should_check(self):
        from datetime import datetime

        self.assertEqual(subscriptions.normalize_schedule_day("Thursday"), "thursday")
        self.assertEqual(subscriptions.normalize_schedule_day("  MONDAY "), "monday")
        self.assertIsNone(subscriptions.normalize_schedule_day(""))
        self.assertIsNone(subscriptions.normalize_schedule_day(None))
        with self.assertRaises(ValueError):
            subscriptions.normalize_schedule_day("funday")

        # 2026-12-31 is a Thursday (weekday == 3)
        thursday_before_10pm = datetime(2026, 12, 31, 21, 59, 0)
        thursday_at_10pm = datetime(2026, 12, 31, 22, 0, 0)
        thursday_after_10pm = datetime(2026, 12, 31, 22, 5, 0)
        wednesday_at_10pm = datetime(2026, 12, 30, 22, 0, 0)
        next_thursday_before_10pm = datetime(2027, 1, 7, 21, 59, 0)
        next_thursday_at_10pm = datetime(2027, 1, 7, 22, 0, 0)

        # Daily (86400s)
        daily_sub = {
            "enabled": True,
            "interval_seconds": 86400,
            "last_checked": "2026-12-30T12:00:00",
        }
        self.assertFalse(subscriptions.should_check_subscription(daily_sub, now=datetime(2026, 12, 30, 23, 0, 0)))
        self.assertTrue(subscriptions.should_check_subscription(daily_sub, now=thursday_at_10pm))

        # Weekly without specific day (604800s, defaults to 10:00 PM GMT)
        weekly_any_sub = {
            "enabled": True,
            "interval_seconds": 604800,
            "schedule_day": "",
            "last_checked": "2026-12-31T22:00:01",
        }
        self.assertFalse(subscriptions.should_check_subscription(weekly_any_sub, now=datetime(2027, 1, 5, 22, 0, 0)))
        self.assertFalse(subscriptions.should_check_subscription(weekly_any_sub, now=next_thursday_before_10pm))
        self.assertTrue(subscriptions.should_check_subscription(weekly_any_sub, now=next_thursday_at_10pm))

        # Weekly with specific day = thursday (defaults to 10:00 PM GMT)
        weekly_thu_sub = {
            "enabled": True,
            "interval_seconds": 604800,
            "schedule_day": "thursday",
            "last_checked": "2026-12-24T22:00:05",
        }
        # Wrong day -> False
        self.assertFalse(subscriptions.should_check_subscription(weekly_thu_sub, now=wednesday_at_10pm))
        # Right day, before 10pm GMT -> False
        self.assertFalse(subscriptions.should_check_subscription(weekly_thu_sub, now=thursday_before_10pm))
        # Right day, at 10pm GMT, last checked last week -> True
        self.assertTrue(subscriptions.should_check_subscription(weekly_thu_sub, now=thursday_at_10pm))
        # Right day, already checked at 22:00:01 today -> False
        weekly_thu_sub["last_checked"] = "2026-12-31T22:00:01"
        self.assertFalse(subscriptions.should_check_subscription(weekly_thu_sub, now=thursday_after_10pm))
        # Next week on Thursday: before 10pm -> False, at 10pm -> True
        self.assertFalse(subscriptions.should_check_subscription(weekly_thu_sub, now=next_thursday_before_10pm))
        self.assertTrue(subscriptions.should_check_subscription(weekly_thu_sub, now=next_thursday_at_10pm))

    def test_weekly_schedule_day_api_create_and_update(self):
        mock_meta = {
            "title": "The Yard Podcast",
            "avatar_url": "",
            "channel_id": "",
            "playlist_id": "PL_YARD_123",
            "subscription_type": "playlist",
            "platform": "youtube",
            "url": "https://www.youtube.com/playlist?list=PL_YARD_123",
        }
        with patch("backend.subscriptions.extract_channel_metadata", new=AsyncMock(return_value=mock_meta)), \
             patch("backend.subscriptions.check_subscription_new_videos", new=AsyncMock(return_value=[])):
            bad_res = self.client.post(
                "/api/subscriptions",
                json={
                    "url": "https://www.youtube.com/playlist?list=PL_YARD_123",
                    "interval_seconds": 604800,
                    "schedule_day": "notaday",
                },
            )
            self.assertEqual(bad_res.status_code, 400)

            res = self.client.post(
                "/api/subscriptions",
                json={
                    "url": "https://www.youtube.com/playlist?list=PL_YARD_123",
                    "interval_seconds": 604800,
                    "schedule_day": "Thursday",
                },
            )
            self.assertEqual(res.status_code, 200)
            data = res.json()
            self.assertEqual(data["interval_seconds"], 604800)
            self.assertEqual(data["schedule_day"], "thursday")

            # Switch to daily (86400) clears schedule_day
            patch_res = self.client.patch(
                f"/api/subscriptions/{data['id']}",
                json={"interval_seconds": 86400},
            )
            self.assertEqual(patch_res.status_code, 200)
            self.assertEqual(patch_res.json()["interval_seconds"], 86400)
            self.assertEqual(patch_res.json()["schedule_day"], "")


if __name__ == "__main__":
    unittest.main()
