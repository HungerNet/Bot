import logging

from .bot import HungerNetBot
from .config import Settings


def main():
    logging.basicConfig(
        level=logging.INFO,
        format='%(asctime)s | %(levelname)-8s | %(name)s | %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S',
    )
    settings = Settings.from_environment()
    bot = HungerNetBot(settings)
    bot.run(settings.discord_token, log_handler=None)
