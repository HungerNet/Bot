import logging

from .bot import HungerNetBot
from .settings import SettingsManager


def main():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )
    try:
        settings = SettingsManager()
    except ValueError as exc:
        logging.getLogger(__name__).error('Configuration error: %s', exc)
        raise SystemExit(1) from None
    bot = HungerNetBot(settings)
    bot.run(settings.discord_token, log_handler=None)
