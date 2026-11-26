"""Unit tests for DiscordBroadcaster message delivery and EventBus integration."""

from datetime import date, time
import unittest
from unittest.mock import AsyncMock, MagicMock
import discord

from pokerparser.bot.broadcaster import DiscordBroadcaster
from pokerparser.config.settings import Settings
from pokerparser.domain.models import Tournament
from pokerparser.events.bus import EventBus
from pokerparser.events.events import NewTournamentsDiscoveredEvent, TournamentsBroadcastedEvent


class TestDiscordBroadcaster(unittest.IsolatedAsyncioTestCase):
    """Test suite verifying DiscordBroadcaster resilience and event emission."""

    async def test_broadcaster_send_message_exception_resilience(self):
        """Test DiscordBroadcaster catches and logs Forbidden and HTTPException without raising."""
        cfg = Settings(dry_run=False)
        broadcaster = DiscordBroadcaster(
            bot=MagicMock(),
            settings=cfg,
            component_builder=MagicMock(),
            event_bus=MagicMock(),
        )

        mock_target = MagicMock()
        mock_target.send = AsyncMock(side_effect=discord.Forbidden(MagicMock(), "Cannot send"))

        # Should catch Forbidden and not raise, returning False
        sent = await broadcaster.send_message(mock_target, content="Test Forbidden")
        self.assertFalse(sent)
        mock_target.send.assert_called_once()

    async def test_broadcaster_emits_broadcasted_event_only_on_delivery(self):
        """Test DiscordBroadcaster emits TournamentsBroadcastedEvent only when Discord send succeeds."""
        bus = EventBus()
        broadcasted = []

        async def capture(ev: TournamentsBroadcastedEvent):
            broadcasted.append(ev)

        bus.subscribe(TournamentsBroadcastedEvent, capture)

        mock_bot = MagicMock()
        mock_channel = MagicMock()
        mock_channel.send = AsyncMock(side_effect=discord.Forbidden(MagicMock(), "No perms"))
        mock_bot.get_channel = MagicMock(return_value=mock_channel)

        mock_builder = MagicMock()
        mock_builder.build_tournament_layout = AsyncMock(return_value=(MagicMock(), None))

        DiscordBroadcaster(
            bot=mock_bot,
            settings=Settings(channel_id=123, dry_run=False),
            component_builder=mock_builder,
            event_bus=bus,
        )

        tourney = Tournament.from_raw("Event", "PokerStars", date(2026, 8, 28), time(18, 0), False, "$100")
        await bus.publish(NewTournamentsDiscoveredEvent(tournaments=[tourney], is_daily_summary=False))
        self.assertEqual(len(broadcasted), 0)

        mock_channel.send = AsyncMock()
        await bus.publish(NewTournamentsDiscoveredEvent(tournaments=[tourney], is_daily_summary=False))
        self.assertEqual(len(broadcasted), 1)
        self.assertEqual(broadcasted[0].tournaments, [tourney])

    async def test_broadcaster_daily_summary_paginator_omits_content_field(self):
        """Test daily summary paginator embeds banner in LayoutView without passing 'content'."""
        from discord.ui import TextDisplay
        from pokerparser.bot.ui.components import TournamentComponentBuilder
        from pokerparser.bot.ui.views import FreerollPaginatorView

        bus = EventBus()
        broadcasted = []

        async def capture(ev: TournamentsBroadcastedEvent):
            broadcasted.append(ev)

        bus.subscribe(TournamentsBroadcastedEvent, capture)

        mock_bot = MagicMock()
        mock_channel = MagicMock()
        mock_channel.send = AsyncMock()
        mock_bot.get_channel = MagicMock(return_value=mock_channel)

        builder = TournamentComponentBuilder()
        builder.build_tournament_container = AsyncMock(return_value=(discord.ui.Container(), None))

        DiscordBroadcaster(
            bot=mock_bot,
            settings=Settings(channel_id=123, dry_run=False),
            component_builder=builder,
            event_bus=bus,
        )

        t1 = Tournament.from_raw("Event 1", "PokerStars", date(2026, 8, 28), time(18, 0), False, "$100")
        t2 = Tournament.from_raw("Event 2", "GGPoker", date(2026, 8, 28), time(20, 0), False, "$200")
        await bus.publish(NewTournamentsDiscoveredEvent(tournaments=[t1, t2], is_daily_summary=True))

        mock_channel.send.assert_called_once()
        send_kwargs = mock_channel.send.call_args.kwargs
        self.assertNotIn("content", send_kwargs)
        self.assertIsInstance(send_kwargs["view"], FreerollPaginatorView)
        self.assertIsInstance(send_kwargs["view"].children[0], TextDisplay)
        self.assertEqual(len(broadcasted), 1)


if __name__ == "__main__":
    unittest.main()

