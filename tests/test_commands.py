from types import SimpleNamespace

import discord
from discord.ext import commands

from hungernetbot.commands import registerCommands


def testRegistersPublicAndDynamicServerCommandGroups():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    smp = SimpleNamespace(
        description='Survival Multiplayer Server',
        name='smp',
        display_name='SMP',
        minecraft_server=False,
    )
    dev = SimpleNamespace(
        description='Development Server',
        name='dev',
        display_name='Dev',
        minecraft_server=False,
    )
    bot.settings = SimpleNamespace(servers=[smp, dev])
    bot.servers = {'smp': object(), 'dev': object()}
    registerCommands(bot)

    names = {command.name for command in bot.tree.get_commands()}

    assert {'github', 'settings', 'oxide', 'post', 'ping', 'help', 'smp', 'dev'} <= names
    assert 'server' not in names

    settings = bot.tree.get_command('settings')
    settings_names = {command.name for command in settings.commands}
    assert {'show', 'staff-role', 'notification-channel', 'owner', 'clear'} <= settings_names

    oxide = bot.tree.get_command('oxide')
    assert {'channel'} <= {command.name for command in oxide.commands}
