import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord
from discord.ext import commands

from hungernetbot.commands import registerCommands, registerPostCommand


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
    assert {'show', 'notification-channel', 'owner', 'clear'} <= settings_names
    assert 'staff-role' not in settings_names

    oxide = bot.tree.get_command('oxide')
    assert {'channel'} <= {command.name for command in oxide.commands}


def testPostPassesConfiguredAllowedMentions(tmp_path):
    (tmp_path / 'announcement.yaml').write_text(
        "content: '<@&123456789012345678> Announcement'\n"
        'allowed_mentions:\n  everyone: false\n  users: false\n  roles: false\n',
        encoding='utf-8',
    )

    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    bot.settings = SimpleNamespace(posts_directory=tmp_path)
    registerPostCommand(bot)
    command = bot.tree.get_command('post')

    class CaptureChannel(discord.abc.Messageable):
        def __init__(self):
            self.messages = []

        def _get_channel(self):
            return self

        async def send(self, **kwargs):
            self.messages.append(kwargs)

    channel = CaptureChannel()
    interaction = SimpleNamespace(
        user=SimpleNamespace(guild_permissions=SimpleNamespace(manage_guild=True)),
        channel=channel,
        response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )

    asyncio.run(command.callback(interaction, 'announcement.yaml'))

    allowed_mentions = channel.messages[0]['allowed_mentions']
    assert allowed_mentions.everyone is False
    assert allowed_mentions.users is False
    assert allowed_mentions.roles is False
