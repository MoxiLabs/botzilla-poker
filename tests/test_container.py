"""Unit tests for Application IoC Container (AppContainer)."""

import os
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock

from pokerparser.config.settings import Settings
from pokerparser.config.i18n import I18nService
from pokerparser.container import AppContainer
from pokerparser.storage.database import Database
from pokerparser.storage.repository import EventRepository
from pokerparser.scrapers.manager import ScraperManager
from pokerparser.services.tournament_service import TournamentService
from pokerparser.services.alert_service import AlertService
from pokerparser.events.bus import EventBus
from pokerparser.bot.client import PokerBot


class TestAppContainer(unittest.TestCase):
    """Test suite verifying IoC container wiring and overrides."""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.db_path = os.path.join(self.temp_dir, "test_container.db")
        self.settings = Settings(
            discord_token="test_token",
            dry_run=True,
            locale="en",
            db_file=self.db_path,
        )

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_default_container_wiring(self):
        """Test that AppContainer wires all dependencies correctly from settings."""
        container = AppContainer(settings=self.settings, setup_loggers=False)

        self.assertIs(container.settings, self.settings)
        self.assertEqual(container.i18n.locale, "en")
        self.assertIsInstance(container.database, Database)
        self.assertIsInstance(container.repository, EventRepository)
        self.assertIsInstance(container.scraper_manager, ScraperManager)
        self.assertIsInstance(container.tournament_service, TournamentService)
        self.assertIsInstance(container.alert_service, AlertService)
        self.assertIsInstance(container.event_bus, EventBus)
        self.assertIsInstance(container.bot, PokerBot)

        # Verify dependency injection into bot and broadcaster
        self.assertIs(container.bot.i18n, container.i18n)
        self.assertIs(container.bot.tournament_service, container.tournament_service)
        self.assertIs(container.bot.alert_service, container.alert_service)
        self.assertIs(container.bot.component_builder.i18n, container.i18n)
        self.assertIs(container.broadcaster.i18n, container.i18n)

    def test_container_dependency_overrides(self):
        """Test overriding dependencies (mocks/custom implementations) in AppContainer."""
        mock_db = MagicMock(spec=Database)
        mock_repo = MagicMock(spec=EventRepository)
        mock_bus = MagicMock(spec=EventBus)
        custom_i18n = I18nService(locale="hu")

        container = AppContainer(
            settings=self.settings,
            i18n=custom_i18n,
            database=mock_db,
            repository=mock_repo,
            event_bus=mock_bus,
            setup_loggers=False,
        )

        self.assertIs(container.i18n, custom_i18n)
        self.assertIs(container.database, mock_db)
        self.assertIs(container.repository, mock_repo)
        self.assertIs(container.event_bus, mock_bus)
        self.assertIs(container.alert_service.repository, mock_repo)
        self.assertIs(container.bot.event_bus, mock_bus)
        self.assertEqual(container.bot.i18n.locale, "hu")

    def test_middleware_channel_restriction_and_app_error_resolution(self):
        """Test extracted bot middleware helpers for channel checks and slash command errors."""
        import discord
        from discord.ext import commands
        from pokerparser.bot.middleware import is_channel_allowed, resolve_app_command_error

        restricted_settings = Settings(allowed_channel_ids=[111])
        i18n = I18nService(locale="en")

        ctx_allowed = MagicMock(spec=commands.Context)
        ctx_allowed.command = MagicMock(cog_name="PokerCommands")
        ctx_allowed.command.name = "day"
        ctx_allowed.author = MagicMock(guild_permissions=MagicMock(administrator=False))
        ctx_allowed.channel = MagicMock(id=111)
        self.assertTrue(is_channel_allowed(restricted_settings, ctx_allowed))

        ctx_blocked = MagicMock(spec=commands.Context)
        ctx_blocked.command = MagicMock(cog_name="PokerCommands")
        ctx_blocked.command.name = "day"
        ctx_blocked.author = MagicMock(guild_permissions=MagicMock(administrator=False))
        ctx_blocked.channel = MagicMock(id=999)
        self.assertFalse(is_channel_allowed(restricted_settings, ctx_blocked))

        cooldown_msg = resolve_app_command_error(
            i18n,
            "day",
            discord.app_commands.CommandOnCooldown(discord.app_commands.Cooldown(1, 5), 2.5),
        )
        self.assertIn("2.5", cooldown_msg)

    def test_settings_env_overrides(self):
        """Test DB_FILE, LOG_FILE, and LOG_LEVEL environment variable overrides."""
        from pokerparser.config.settings import get_settings
        import unittest.mock
        with unittest.mock.patch.dict(
            os.environ,
            {
                "DB_FILE": "/custom/path/custom.db",
                "LOG_FILE": "/custom/path/custom.log",
                "LOG_LEVEL": "DEBUG",
            },
        ):
            st = get_settings()
            self.assertEqual(st.db_file, "/custom/path/custom.db")
            self.assertEqual(st.logging.file, "/custom/path/custom.log")
            self.assertEqual(st.logging.level, "DEBUG")

    def test_container_applies_logging_level(self):
        """Test AppContainer propagates settings.logging.level to Botzilla and discord loggers."""
        import logging
        from pokerparser.config.settings import LoggingSettings

        botzilla_logger = logging.getLogger("Botzilla")
        discord_logger = logging.getLogger("discord")
        orig_bot_level = botzilla_logger.level
        orig_discord_level = discord_logger.level
        orig_bot_handlers = list(botzilla_logger.handlers)
        orig_discord_handlers = list(discord_logger.handlers)
        try:
            custom_settings = Settings(
                discord_token="test_token",
                dry_run=True,
                db_file=self.db_path,
                logging=LoggingSettings(
                    level="DEBUG",
                    file=os.path.join(self.temp_dir, "test.log"),
                ),
            )
            AppContainer(settings=custom_settings, setup_loggers=True)
            self.assertEqual(botzilla_logger.level, logging.DEBUG)
            self.assertEqual(discord_logger.level, logging.DEBUG)
        finally:
            botzilla_logger.setLevel(orig_bot_level)
            discord_logger.setLevel(orig_discord_level)
            for logger, orig_handlers in (
                (botzilla_logger, orig_bot_handlers),
                (discord_logger, orig_discord_handlers),
            ):
                for h in list(logger.handlers):
                    if h not in orig_handlers:
                        logger.removeHandler(h)
                        h.close()


if __name__ == "__main__":
    unittest.main()
