"""Application bootstrap helpers for creating and running PokerBot."""

import sys
from typing import Optional

from .bot.client import PokerBot
from .config.settings import Settings, get_settings
from .container import AppContainer
from .utils.logger import log


def create_bot(settings: Optional[Settings] = None, **container_overrides) -> PokerBot:
    """Factory creating a fully wired PokerBot instance via IoC AppContainer."""
    container = AppContainer(settings=settings, **container_overrides)
    return container.bot


def run_bot(settings: Optional[Settings] = None) -> None:
    """Main execution function to configure and run the Discord bot."""
    cfg = settings or get_settings()

    if not cfg.discord_token:
        print("ERROR: DISCORD_TOKEN not found in environment or config.json", file=sys.stderr)
        sys.exit(1)

    bot = create_bot(cfg)
    try:
        log.info("Starting Discord bot...")
        bot.run(cfg.discord_token)
    except KeyboardInterrupt:
        log.info("Bot stopped by user.")
        sys.exit(0)
    except Exception as e:
        log.error(f"Error starting bot: {e}")
        sys.exit(1)

