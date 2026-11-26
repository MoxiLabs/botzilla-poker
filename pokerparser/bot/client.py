"""Discord Bot client initialization and lifecycle management."""

from typing import Optional, Union
import aiohttp
import discord
from discord.ext import commands

from ..config.settings import Settings
from ..config.i18n import I18nService
from ..storage.database import Database
from ..storage.repository import EventRepository
from ..services.tournament_service import TournamentService
from ..services.alert_service import AlertService
from .ui.components import TournamentComponentBuilder
from .broadcaster import DiscordBroadcaster
from .middleware import register_bot_middleware, resolve_prefix_command_error
from ..events.bus import EventBus
from ..utils.logger import log


class PokerBot(commands.Bot):
    """Custom Discord bot with injected domain, UI, and broadcaster services."""

    def __init__(
        self,
        settings: Settings,
        i18n: I18nService,
        database: Database,
        repository: EventRepository,
        tournament_service: TournamentService,
        alert_service: AlertService,
        component_builder: Optional[TournamentComponentBuilder] = None,
        event_bus: Optional[EventBus] = None,
        broadcaster: Optional[DiscordBroadcaster] = None,
        **bot_kwargs,
    ):
        super().__init__(
            command_prefix=settings.command_prefix,
            help_command=None,
            **bot_kwargs,
        )
        self.settings = settings
        self.i18n = i18n
        self.database = database
        self.repository = repository
        self.tournament_service = tournament_service
        self.alert_service = alert_service
        self.component_builder = component_builder or TournamentComponentBuilder(
            high_value_threshold=settings.high_value_threshold,
            timezone=settings.timezone,
            command_prefix=settings.command_prefix,
            command_suffix=settings.command_suffix,
        )
        self.event_bus = event_bus or EventBus()
        self.broadcaster = broadcaster or DiscordBroadcaster(
            bot=self,
            settings=settings,
            component_builder=self.component_builder,
            event_bus=self.event_bus,
            i18n=self.i18n,
        )
        self.http_session: Optional[aiohttp.ClientSession] = None

        register_bot_middleware(self)

    async def setup_hook(self) -> None:
        """Called automatically before the bot connects to Discord."""
        # 1. Initialize persistent aiohttp ClientSession
        self.http_session = aiohttp.ClientSession()
        self.tournament_service.set_session(self.http_session)
        self.component_builder.asset_manager.session = self.http_session

        # 2. Initialize SQLite tables
        await self.database.init_db()

        # 3. Load Cogs
        extensions = [
            "pokerparser.bot.cogs.admin",
            "pokerparser.bot.cogs.commands",
            "pokerparser.bot.cogs.tasks",
        ]
        for ext in extensions:
            try:
                await self.load_extension(ext)
                log.info(f"Loaded extension: {ext}")
            except Exception as e:
                log.error(f"Failed to load extension {ext}: {e}")

    async def on_ready(self) -> None:
        """Called when bot successfully logs into Discord."""
        log.info(f"Botzilla online! Logged in as: {self.user} (ID: {self.user.id if self.user else 'unknown'})")
        log.info(f"Connected guilds: {[g.name for g in self.guilds]}")

    async def on_command(self, ctx: commands.Context) -> None:
        """Log every prefix command invocation."""
        log.info(f"Command '{ctx.command}' invoked by {ctx.author} in #{ctx.channel} (Guild: {ctx.guild})")

    async def close(self) -> None:
        """Gracefully close bot connections, persistent database, and the shared aiohttp ClientSession."""
        if self.http_session and not self.http_session.closed:
            await self.http_session.close()
            log.info("Closed shared aiohttp ClientSession.")
        await self.database.close()
        await super().close()

    async def on_command_error(self, ctx: commands.Context, error: Exception) -> None:
        """Global handler for prefix and hybrid command errors."""
        msg = resolve_prefix_command_error(self.i18n, ctx.command, error)
        if msg:
            await ctx.send(msg, ephemeral=True)

    async def send_message(
        self,
        target: discord.abc.Messageable,
        content: Optional[str] = None,
        file: Optional[discord.File] = None,
        view: Optional[Union[discord.ui.View, discord.ui.LayoutView]] = None,
        **extra_kwargs,
    ) -> bool:
        """Unified message sender forwarded to DiscordBroadcaster."""
        return await self.broadcaster.send_message(
            target=target, content=content, file=file, view=view, **extra_kwargs
        )
