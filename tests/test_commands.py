import discord
from discord.ext import commands

from hungernetbot.commands import register_commands


def test_registers_public_command_groups():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    register_commands(bot)

    names = {command.name for command in bot.tree.get_commands()}

    assert {'github', 'server', 'post', 'ping', 'help'} <= names
