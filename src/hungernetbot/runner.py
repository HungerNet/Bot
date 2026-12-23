import logging

import discord

from .bot import HungerNetBot
from .settings import SettingsManager


def main():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )
    logger = logging.getLogger(__name__)
    try:
        settings = SettingsManager()
        bot = HungerNetBot(settings)
    except ValueError as exc:
        logger.error('Configuration error: %s', exc)
        raise SystemExit(1) from None
    try:
        bot.run(settings.discord_token, log_handler=None)
    except discord.LoginFailure:
        logger.error('Discord refused the bot token. Check bot.bot-token in config.yaml.')
        raise SystemExit(1) from None
