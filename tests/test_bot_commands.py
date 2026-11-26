"""Unit tests for PokerBot command aliases and error handling."""

import os
import shutil
import tempfile
import unittest
from unittest.mock import AsyncMock, MagicMock
from discord.ext import commands

from pokerparser.bootstrap import create_bot
from pokerparser.config.settings import Settings


class TestBotCommands(unittest.IsolatedAsyncioTestCase):
    """Test suite verifying bot cog command aliases and command error handlers."""

    async def asyncSetUp(self):
        self.temp_dir = tempfile.mkdtemp()

    async def asyncTearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    async def test_command_suffix_aliases(self):
        """Test that setting command_suffix registers aliases exclusively on admin cog."""
        cfg = Settings(
            discord_token="test_token",
            command_suffix="_dev",
            dry_run=True,
            db_file=os.path.join(self.temp_dir, "test.db"),
        )
        bot = create_bot(cfg)

        await bot.database.init_db()
        await bot.load_extension("pokerparser.bot.cogs.admin")
        await bot.load_extension("pokerparser.bot.cogs.commands")

        admin_cog = bot.get_cog("AdminCommands")
        self.assertIn("sync_dev", admin_cog.sync_commands.aliases)
        self.assertIn("clear_commands_dev", admin_cog.clear_commands.aliases)

        poker_cog = bot.get_cog("PokerCommands")
        self.assertEqual(poker_cog.cmd_day.aliases, [])
        self.assertEqual(poker_cog.cmd_next.aliases, [])

        await bot.close()

    async def test_bot_on_command_error_handlers(self):
        """Test PokerBot.on_command_error handles cooldown, permissions, and check failures gracefully."""
        cfg = Settings(discord_token="dummy", dry_run=True, db_file=os.path.join(self.temp_dir, "err_test.db"))
        bot = create_bot(cfg)

        mock_ctx = MagicMock()
        mock_ctx.command = "day"
        mock_ctx.send = AsyncMock()

        # 1. Cooldown error
        cooldown_err = commands.CommandOnCooldown(commands.Cooldown(1, 5), 3.5, commands.BucketType.user)
        await bot.on_command_error(mock_ctx, cooldown_err)
        mock_ctx.send.assert_called_once()
        self.assertIn("3.5", mock_ctx.send.call_args[0][0])

        # 2. Permission error
        mock_ctx.send.reset_mock()
        perm_err = commands.MissingPermissions(["administrator"])
        await bot.on_command_error(mock_ctx, perm_err)
        mock_ctx.send.assert_called_once()

        # 3. Channel restriction error
        mock_ctx.send.reset_mock()
        check_err = commands.CheckFailure("Channel not allowed")
        await bot.on_command_error(mock_ctx, check_err)
        mock_ctx.send.assert_called_once()

        await bot.close()


if __name__ == "__main__":
    unittest.main()

