"""Unit tests for Network I/O and ClientSession lifecycle management."""

import asyncio
import os
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import aiohttp

from pokerparser.scrapers.network.http_client import HttpFetcher
from pokerparser.scrapers.base import BaseScraper
from pokerparser.scrapers.manager import ScraperManager, create_default_scrapers
from pokerparser.services.tournament_service import TournamentService
from pokerparser.bot.ui.assets import AssetManager
from pokerparser.domain.poker_room import PokerRoom
from pokerparser.config.settings import Settings
from pokerparser.bootstrap import create_bot


class TestNetworkLifecycle(unittest.IsolatedAsyncioTestCase):
    """Test suite verifying shared ClientSession injection and AssetManager async I/O."""

    async def asyncSetUp(self):
        self.temp_dir = tempfile.mkdtemp()

    async def asyncTearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    async def test_http_fetcher_session_property(self):
        """Test HttpFetcher session getter and setter."""
        fetcher = HttpFetcher()
        self.assertIsNone(fetcher.session)

        dummy_session = MagicMock(spec=aiohttp.ClientSession)
        fetcher.session = dummy_session
        self.assertIs(fetcher.session, dummy_session)

    async def test_session_propagation_chain(self):
        """Test session propagation from TournamentService -> ScraperManager -> BaseScraper -> HttpFetcher."""
        scraper1 = BaseScraper(url="https://example.com/1")
        scraper2 = BaseScraper(url="https://example.com/2")
        manager = ScraperManager(scrapers=[scraper1, scraper2])
        service = TournamentService(scraper_manager=manager)

        self.assertIsNone(scraper1.fetcher.session)
        self.assertIsNone(scraper2.fetcher.session)

        dummy_session = MagicMock(spec=aiohttp.ClientSession)
        service.set_session(dummy_session)

        self.assertIs(scraper1.fetcher.session, dummy_session)
        self.assertIs(scraper2.fetcher.session, dummy_session)

    async def test_http_fetcher_uses_shared_session(self):
        """Test that HttpFetcher.fetch_text uses the shared session when provided."""
        fetcher = HttpFetcher()
        mock_session = MagicMock(spec=aiohttp.ClientSession)
        mock_session.closed = False

        mock_response = AsyncMock()
        mock_response.raise_for_status = MagicMock()
        mock_response.text = AsyncMock(return_value="<html>Mock Content</html>")

        mock_get_ctx = AsyncMock()
        mock_get_ctx.__aenter__.return_value = mock_response
        mock_get_ctx.__aexit__.return_value = None
        mock_session.get.return_value = mock_get_ctx

        fetcher.session = mock_session
        result = await fetcher.fetch_text("https://test-poker.com")

        self.assertEqual(result, "<html>Mock Content</html>")
        mock_session.get.assert_called_once()

    async def test_asset_manager_session_and_existing_logo(self):
        """Test AssetManager logo check when logo already exists locally."""
        asset_mgr = AssetManager(base_dir=self.temp_dir)
        dummy_session = MagicMock(spec=aiohttp.ClientSession)
        asset_mgr.session = dummy_session
        self.assertIs(asset_mgr.session, dummy_session)

        room = PokerRoom.from_raw("PokerStars")
        expected_path = asset_mgr.get_logo_path(room)

        with open(expected_path, "wb") as f:
            f.write(b"PNG_DATA")

        path = await asset_mgr.ensure_logo(room)
        self.assertEqual(path, expected_path)
        self.assertTrue(os.path.exists(expected_path))

    async def test_asset_manager_downloads_logo_with_shared_session(self):
        """Test AssetManager downloads logo via shared session when not present."""
        asset_mgr = AssetManager(base_dir=self.temp_dir)
        mock_session = MagicMock(spec=aiohttp.ClientSession)
        mock_session.closed = False

        mock_response = AsyncMock()
        mock_response.status = 200
        mock_response.read = AsyncMock(return_value=b"DOWNLOADED_PNG")

        mock_get_ctx = AsyncMock()
        mock_get_ctx.__aenter__.return_value = mock_response
        mock_get_ctx.__aexit__.return_value = None
        mock_session.get.return_value = mock_get_ctx

        asset_mgr.session = mock_session
        room = PokerRoom.from_raw("GGPoker")
        expected_path = asset_mgr.get_logo_path(room)

        path = await asset_mgr.ensure_logo(room)
        self.assertEqual(path, expected_path)
        self.assertTrue(os.path.exists(expected_path))
        with open(expected_path, "rb") as f:
            self.assertEqual(f.read(), b"DOWNLOADED_PNG")

    async def test_asset_manager_failed_download_caching(self):
        """Test AssetManager caches failed logo downloads to prevent hammering CDN."""
        asset_mgr = AssetManager(base_dir=self.temp_dir, max_concurrency=2)
        mock_session = MagicMock()
        mock_session.closed = False

        mock_resp = AsyncMock()
        mock_resp.status = 404
        mock_ctx = AsyncMock()
        mock_ctx.__aenter__.return_value = mock_resp
        mock_ctx.__aexit__.return_value = None
        mock_session.get.return_value = mock_ctx

        asset_mgr.session = mock_session
        room = PokerRoom.from_raw("UnknownRoom404")

        path1 = await asset_mgr.ensure_logo(room)
        self.assertIsNone(path1)
        mock_session.get.assert_called_once()

        path2 = await asset_mgr.ensure_logo(room)
        self.assertIsNone(path2)
        mock_session.get.assert_called_once()

    async def test_bot_session_lifecycle(self):
        """Test PokerBot creates session in setup_hook and closes it on close()."""
        cfg = Settings(discord_token="test_token", dry_run=True, db_file=os.path.join(self.temp_dir, "test.db"))
        bot = create_bot(cfg)

        self.assertIsNone(bot.http_session)
        with patch.object(bot, "load_extension", new=AsyncMock()), \
             patch.object(bot.database, "init_db", new=AsyncMock()):
            await bot.setup_hook()
            self.assertIsNotNone(bot.http_session)
            self.assertFalse(bot.http_session.closed)
            self.assertIs(bot.tournament_service.scraper_manager.scrapers[0].fetcher.session, bot.http_session)
            self.assertIs(bot.component_builder.asset_manager.session, bot.http_session)

            await bot.close()
            self.assertTrue(bot.http_session.closed)

    def test_create_default_scrapers_factory(self):
        """Test create_default_scrapers builds scrapers configured from URLs."""
        scrapers = create_default_scrapers(
            url_password="https://custom-pw.com",
            url_pass="https://custom-pass.com",
            timezone="Europe/Budapest",
        )
        self.assertEqual(len(scrapers), 2)
        self.assertEqual(scrapers[0].url, "https://custom-pw.com")
        self.assertEqual(scrapers[1].url, "https://custom-pass.com")

    async def test_asset_manager_concurrent_coalescing_and_bytes_cache(self):
        """Test concurrent ensure_logo_bytes calls coalesce download and serve subsequent reads from memory."""
        asset_mgr = AssetManager(base_dir=self.temp_dir)
        mock_session = MagicMock(spec=aiohttp.ClientSession)
        mock_session.closed = False

        async def slow_read():
            await asyncio.sleep(0.02)
            return b"CONCURRENT_PNG"

        mock_response = AsyncMock()
        mock_response.status = 200
        mock_response.read = AsyncMock(side_effect=slow_read)

        mock_get_ctx = AsyncMock()
        mock_get_ctx.__aenter__.return_value = mock_response
        mock_get_ctx.__aexit__.return_value = None
        mock_session.get.return_value = mock_get_ctx

        asset_mgr.session = mock_session
        room = PokerRoom.from_raw("PartyPoker")

        results = await asyncio.gather(*(asset_mgr.ensure_logo_bytes(room) for _ in range(4)))
        mock_session.get.assert_called_once()
        for res in results:
            self.assertIsNotNone(res)
            self.assertEqual(res[1], b"CONCURRENT_PNG")

        # Remove file on disk: subsequent call should still hit in-memory byte cache
        os.remove(asset_mgr.get_logo_path(room))
        cached = await asset_mgr.ensure_logo_bytes(room)
        self.assertIsNotNone(cached)
        self.assertEqual(cached[1], b"CONCURRENT_PNG")

    async def test_asset_manager_transient_failure_expires_after_ttl(self):
        """Test transient HTTP 500 failures expire after TTL while 404 stays cached."""
        asset_mgr = AssetManager(base_dir=self.temp_dir)
        mock_session = MagicMock()
        mock_session.closed = False

        mock_resp = AsyncMock()
        mock_resp.status = 500
        mock_resp.raise_for_status = MagicMock(side_effect=aiohttp.ClientError("500"))
        mock_ctx = AsyncMock()
        mock_ctx.__aenter__.return_value = mock_resp
        mock_ctx.__aexit__.return_value = None
        mock_session.get.return_value = mock_ctx

        asset_mgr.session = mock_session
        room = PokerRoom.from_raw("TransientRoom")

        with patch("pokerparser.bot.ui.assets.time.monotonic", return_value=1000.0):
            self.assertIsNone(await asset_mgr.ensure_logo(room))
            self.assertEqual(mock_session.get.call_count, 1)
            # Within TTL -> skipped
            self.assertIsNone(await asset_mgr.ensure_logo(room))
            self.assertEqual(mock_session.get.call_count, 1)

        # Past TTL -> retried
        with patch("pokerparser.bot.ui.assets.time.monotonic", return_value=1400.0):
            self.assertIsNone(await asset_mgr.ensure_logo(room))
            self.assertEqual(mock_session.get.call_count, 2)

    async def test_asset_manager_uses_fetcher_browser_headers(self):
        """Test AssetManager delegates headers to HttpFetcher instead of forcing bare Mozilla/5.0."""
        asset_mgr = AssetManager(base_dir=self.temp_dir)
        mock_session = MagicMock(spec=aiohttp.ClientSession)
        mock_session.closed = False

        mock_response = AsyncMock()
        mock_response.status = 200
        mock_response.read = AsyncMock(return_value=b"PNG")
        mock_ctx = AsyncMock()
        mock_ctx.__aenter__.return_value = mock_response
        mock_ctx.__aexit__.return_value = None
        mock_session.get.return_value = mock_ctx

        asset_mgr.session = mock_session
        await asset_mgr.ensure_logo("GGPoker")

        sent_headers = mock_session.get.call_args.kwargs["headers"]
        self.assertNotEqual(sent_headers["User-Agent"], "Mozilla/5.0")
        self.assertGreater(len(sent_headers["User-Agent"]), 20)


if __name__ == "__main__":
    unittest.main()
