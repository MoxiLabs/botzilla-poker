"""Discord command checks and unified error-handling middleware for PokerBot."""

from typing import TYPE_CHECKING, Any, Optional
import discord
from discord.ext import commands

from ..config.i18n import I18nService
from ..config.settings import Settings
from ..utils.logger import log

if TYPE_CHECKING:
    from .client import PokerBot


def is_channel_allowed(settings: Settings, ctx: commands.Context) -> bool:
    """Check whether a prefix/hybrid command is permitted in the current channel."""
    if ctx.command and (ctx.command.cog_name == "AdminCommands" or ctx.command.name in ("sync", "clear_commands")):
        return True
    if ctx.author and getattr(getattr(ctx.author, "guild_permissions", None), "administrator", False):
        return True
    if not settings.allowed_channel_ids:
        return True
    return ctx.channel.id in settings.allowed_channel_ids


def resolve_prefix_command_error(
    i18n: I18nService,
    command: Any,
    error: Exception,
) -> Optional[str]:
    """Map prefix/hybrid command exceptions to localized user messages, or None to ignore."""
    if isinstance(error, commands.CommandInvokeError):
        error = error.original

    if isinstance(error, commands.CommandOnCooldown):
        return i18n.translate("error_cooldown", retry_after=f"{error.retry_after:.1f}")

    if isinstance(error, (commands.MissingPermissions, commands.NotOwner)):
        return i18n.translate("error_no_permission")

    if isinstance(error, commands.CheckFailure):
        return i18n.translate("error_channel_restricted")

    if isinstance(error, commands.CommandNotFound):
        return None

    log.error(f"Unhandled error in command '{command}': {error}", exc_info=error)
    return i18n.translate("error_generic")


def resolve_app_command_error(
    i18n: I18nService,
    command: Any,
    error: discord.app_commands.AppCommandError,
) -> str:
    """Map Discord slash command exceptions to localized user messages."""
    if isinstance(error, discord.app_commands.CommandOnCooldown):
        return i18n.translate("error_cooldown", retry_after=f"{error.retry_after:.1f}")

    if isinstance(error, (discord.app_commands.MissingPermissions, discord.app_commands.CheckFailure)):
        return i18n.translate("error_channel_restricted")

    log.error(f"Unhandled slash command error on '{command}': {error}", exc_info=error)
    return i18n.translate("error_generic")


def register_bot_middleware(bot: "PokerBot") -> None:
    """Register global channel restriction checks and slash command error handlers on PokerBot."""

    @bot.check
    async def channel_restriction_check(ctx: commands.Context) -> bool:
        return is_channel_allowed(bot.settings, ctx)

    @bot.tree.error
    async def on_app_command_error(
        interaction: discord.Interaction,
        error: discord.app_commands.AppCommandError,
    ) -> None:
        msg = resolve_app_command_error(bot.i18n, interaction.command, error)
        if not interaction.response.is_done():
            await interaction.response.send_message(msg, ephemeral=True)
        else:
            await interaction.followup.send(msg, ephemeral=True)

