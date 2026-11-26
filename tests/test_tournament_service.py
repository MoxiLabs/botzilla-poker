"""Unit tests for TournamentService filtering, querying, and cache TTL."""

import asyncio
from datetime import date, datetime, time, timedelta
import unittest
from unittest.mock import AsyncMock, MagicMock

from pokerparser.domain.models import Tournament
from pokerparser.services.tournament_service import TournamentService


class TestTournamentService(unittest.IsolatedAsyncioTestCase):
    """Test suite verifying TournamentService filtering, querying, and caching."""

    async def test_tournament_service_filter_tournaments(self):
        """Test TournamentService filtering by poker room and min_prize threshold."""
        t1 = Tournament.from_raw("PS Small", "PokerStars", date(2026, 8, 28), time(10, 0), False, "$50")
        t2 = Tournament.from_raw("PS Big", "PokerStars", date(2026, 8, 28), time(12, 0), False, "$500")
        t3 = Tournament.from_raw("GG Big", "GGPoker", date(2026, 8, 28), time(14, 0), False, "$1000")

        service = TournamentService(scraper_manager=MagicMock())

        # Filter by room
        ps_only = service.filter_tournaments([t1, t2, t3], room="pokerstars")
        self.assertEqual(len(ps_only), 2)
        self.assertEqual([t.name for t in ps_only], ["PS Small", "PS Big"])

        # Filter by min_prize
        high_rollers = service.filter_tournaments([t1, t2, t3], min_prize=500)
        self.assertEqual(len(high_rollers), 2)
        self.assertEqual([t.name for t in high_rollers], ["PS Big", "GG Big"])

        # Filter by both
        gg_high = service.filter_tournaments([t1, t2, t3], room="gg", min_prize=500)
        self.assertEqual(len(gg_high), 1)
        self.assertEqual(gg_high[0].name, "GG Big")

    async def test_tournament_service_get_upcoming_and_next(self):
        """Test TournamentService get_upcoming_tournaments and get_next_tournament async methods."""
        now = datetime.now()
        t_past = Tournament.from_raw(
            "Past Event", "PokerStars", (now - timedelta(hours=2)).date(), (now - timedelta(hours=2)).time(), False, "$100"
        )
        t_near = Tournament.from_raw(
            "Near Future", "PokerStars", (now + timedelta(hours=2)).date(), (now + timedelta(hours=2)).time(), False, "$100"
        )
        t_mid = Tournament.from_raw(
            "Mid Future High", "GGPoker", (now + timedelta(hours=10)).date(), (now + timedelta(hours=10)).time(), False, "$1000"
        )
        t_far = Tournament.from_raw(
            "Far Future", "888poker", (now + timedelta(hours=30)).date(), (now + timedelta(hours=30)).time(), False, "$50"
        )
        t_allday = Tournament.from_raw(
            "All Day Tomorrow", "Unibet", (now + timedelta(days=1)).date(), None, True, "$500"
        )

        mock_manager = MagicMock()
        mock_manager.fetch_all = AsyncMock(return_value=[t_past, t_near, t_mid, t_far, t_allday])
        service = TournamentService(scraper_manager=mock_manager)

        # 1. get_upcoming_tournaments (default 24 hours)
        upcoming_24h = await service.get_upcoming_tournaments(hours=24)
        upcoming_names = [t.name for t in upcoming_24h]
        self.assertIn("Near Future", upcoming_names)
        self.assertIn("Mid Future High", upcoming_names)
        self.assertIn("All Day Tomorrow", upcoming_names)
        self.assertNotIn("Past Event", upcoming_names)
        self.assertNotIn("Far Future", upcoming_names)

        # 2. get_upcoming_tournaments with room and min_prize filters
        filtered_upcoming = await service.get_upcoming_tournaments(hours=24, room="gg", min_prize=500)
        self.assertEqual(len(filtered_upcoming), 1)
        self.assertEqual(filtered_upcoming[0].name, "Mid Future High")

        # 3. get_next_tournament (should pick nearest timed tournament, ignoring all-day)
        next_t = await service.get_next_tournament()
        self.assertIsNotNone(next_t)
        self.assertEqual(next_t.name, "Near Future")

        # 4. get_next_tournament with filter
        next_gg = await service.get_next_tournament(room="gg")
        self.assertIsNotNone(next_gg)
        self.assertEqual(next_gg.name, "Mid Future High")

        # 5. get_next_tournament when no match
        next_none = await service.get_next_tournament(room="nonexistent_room")
        self.assertIsNone(next_none)

    async def test_tournament_service_cache_ttl(self):
        """Test TournamentService auto-expires cache after TTL seconds."""
        mock_manager = MagicMock()
        mock_manager.fetch_all = AsyncMock(return_value=[
            Tournament.from_raw("Test Tourney", "PokerStars", datetime.now().date(), None, True, "$100")
        ])
        service = TournamentService(scraper_manager=mock_manager, cache_ttl_seconds=10)

        # First call fetches from scrapers
        tournaments = await service.get_all_tournaments()
        self.assertEqual(len(tournaments), 1)
        mock_manager.fetch_all.assert_called_once()

        # Second call within TTL uses cache without fetching
        await service.get_all_tournaments()
        mock_manager.fetch_all.assert_called_once()

        # Simulate TTL expiration
        service._last_fetched = datetime.now() - timedelta(seconds=15)
        self.assertTrue(service.is_cache_expired)

        # Third call after TTL re-fetches automatically
        await service.get_all_tournaments()
        self.assertEqual(mock_manager.fetch_all.call_count, 2)

    async def test_tournament_service_single_flight_concurrent_refresh(self):
        """Test concurrent get_all_tournaments calls coalesce into a single scraper fetch."""
        sample = [
            Tournament.from_raw("Concurrent Tourney", "PokerStars", datetime.now().date(), None, True, "$100")
        ]

        async def slow_fetch():
            await asyncio.sleep(0.02)
            return sample

        mock_manager = MagicMock()
        mock_manager.fetch_all = AsyncMock(side_effect=slow_fetch)
        service = TournamentService(scraper_manager=mock_manager, cache_ttl_seconds=60)

        results = await asyncio.gather(*(service.get_all_tournaments() for _ in range(5)))
        self.assertEqual(mock_manager.fetch_all.call_count, 1)
        for res in results:
            self.assertEqual(res, sample)


if __name__ == "__main__":
    unittest.main()

