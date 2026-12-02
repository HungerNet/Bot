from types import SimpleNamespace

import discord
from discord.ext import commands

from hungernetbot.commands import register_commands


def test_registers_public_and_dynamic_server_command_groups():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    smp = SimpleNamespace(description='Survival Multiplayer Server', name='smp', display_name='SMP')
    dev = SimpleNamespace(description='Development Server', name='dev', display_name='Dev')
    bot.settings = SimpleNamespace(servers=[smp, dev])
    bot.servers = {'smp': object(), 'dev': object()}
    register_commands(bot)

    names = {command.name for command in bot.tree.get_commands()}

    assert {'github', 'settings', 'post', 'ping', 'help', 'smp', 'dev'} <= names
    assert 'server' not in names

    settings = bot.tree.get_command('settings')
    settings_names = {command.name for command in settings.commands}
    assert {'show', 'staff-role', 'notification-channel', 'owner', 'clear'} <= settings_names
