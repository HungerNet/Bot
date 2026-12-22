import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
from discord.ext import commands

from hungernetbot.commands import registerCommands, registerPostCommand
from hungernetbot.commands.github import registerGithubCommands
from hungernetbot.commands.permissions import registerPermissionCommands
from hungernetbot.commands.restart import RestartConfirmationView, registerRestartCommand
from hungernetbot.commands.server import registerServerCommands


def testRegistersPublicAndDynamicServerCommandGroups():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    smp = SimpleNamespace(
        description='Survival Multiplayer Server',
        name='smp',
        bot_id='smp',
        calagoapi_enabled=True,
        oxide_id='smp',
        display_name='SMP',
        minecraft_server=False,
    )
    dev = SimpleNamespace(
        description='Development Server',
        name='dev',
        bot_id='dev',
        calagoapi_enabled=False,
        oxide_id=None,
        display_name='Dev',
        minecraft_server=False,
    )
    bot.settings = SimpleNamespace(servers=[smp, dev])
    bot.servers = {'smp': object(), 'dev': object()}
    bot.bot_server = object()
    registerCommands(bot)
    names = {command.name for command in bot.tree.get_commands()}

    assert {'github', 'settings', 'permissions', 'restart', 'post', 'ping', 'help', 'smp', 'dev'} <= names
    assert 'server' not in names

    settings = bot.tree.get_command('settings')
    settings_names = {command.name for command in settings.commands}
    assert {'show', 'notification-channel', 'owner', 'clear'} <= settings_names
    assert 'staff-role' not in settings_names

    smp = bot.tree.get_command('smp')
    smp_oxide = next(command for command in smp.commands if command.name == 'oxide')
    assert {'channel', 'clear'} <= {command.name for command in smp_oxide.commands}
    assert 'power' in {command.name for command in smp.commands}

    dev = bot.tree.get_command('dev')
    assert 'power' not in {command.name for command in dev.commands}
    dev_admin = next(command for command in dev.commands if command.name == 'admin')
    assert 'run' in {command.name for command in dev_admin.commands}


def testRestartCommandIsOmittedWithoutBotPanelServer():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    bot.settings = SimpleNamespace(servers=[])
    bot.servers = {}
    bot.bot_server = None

    registerCommands(bot)

    assert bot.tree.get_command('restart') is None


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

    asyncio.run(command.callback(interaction, 'announcement.yaml', False))

    interaction.response.defer.assert_awaited_once_with(ephemeral=False, thinking=True)
    allowed_mentions = channel.messages[0]['allowed_mentions']
    assert allowed_mentions.everyone is False
    assert allowed_mentions.users is False
    assert allowed_mentions.roles is False


def testPermissionCheckEvaluatesTargetMemberForNestedCommand():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    bot.permissions = SimpleNamespace(allows=Mock(return_value=True))
    smp = discord.app_commands.Group(name='smp', description='SMP commands')

    @smp.command(name='players', description='List players')
    async def players(interaction):
        pass

    guild_scope = discord.Object(id=1234)
    bot.tree.add_command(smp, guild=guild_scope)
    registerPermissionCommands(bot)
    check = bot.tree.get_command('permissions').get_command('check')
    guild = SimpleNamespace(id=guild_scope.id, owner_id=100)
    member = SimpleNamespace(id=200, mention='<@200>', roles=[], guild_permissions=None)
    interaction = SimpleNamespace(
        guild=guild,
        user=SimpleNamespace(
            id=100,
            guild_permissions=SimpleNamespace(administrator=False),
        ),
        response=SimpleNamespace(send_message=AsyncMock()),
    )

    asyncio.run(check.callback(interaction, member, '/smp players', False))

    checked_interaction = bot.permissions.allows.call_args.args[0]
    assert checked_interaction.guild is guild
    assert checked_interaction.user is member
    assert bot.permissions.allows.call_args.args[1] == 'smp.players'
    kwargs = interaction.response.send_message.call_args.kwargs
    assert kwargs['ephemeral'] is False
    embed = kwargs['embed']
    assert embed.fields[-1].value == 'Yes'


def testPermissionCheckRejectsNonAdminRequester():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    bot.permissions = SimpleNamespace(allows=Mock())
    registerPermissionCommands(bot)
    check = bot.tree.get_command('permissions').get_command('check')
    interaction = SimpleNamespace(
        guild=SimpleNamespace(owner_id=100),
        user=SimpleNamespace(
            id=200,
            guild_permissions=SimpleNamespace(administrator=False),
        ),
        response=SimpleNamespace(send_message=AsyncMock()),
    )

    asyncio.run(check.callback(interaction, SimpleNamespace(), 'smp.players', False))

    bot.permissions.allows.assert_not_called()
    assert interaction.response.send_message.call_args.kwargs['ephemeral'] is False


def testRestartCommandRequiresAdministrator():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    bot.bot_server = object()
    registerRestartCommand(bot)
    command = bot.tree.get_command('restart')
    interaction = SimpleNamespace(
        user=SimpleNamespace(guild_permissions=SimpleNamespace(administrator=False)),
        response=SimpleNamespace(send_message=AsyncMock()),
    )

    asyncio.run(command.callback(interaction, False))

    interaction.response.send_message.assert_awaited_once_with(
        'Discord Administrator permission is required to restart the bot.',
        ephemeral=False,
    )


def testRestartCommandRequiresExplicitConfirmation():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    bot.bot_server = object()
    registerRestartCommand(bot)
    command = bot.tree.get_command('restart')
    interaction = SimpleNamespace(
        user=SimpleNamespace(
            id=100,
            guild_permissions=SimpleNamespace(administrator=True),
        ),
        response=SimpleNamespace(send_message=AsyncMock()),
    )

    asyncio.run(command.callback(interaction, False))

    kwargs = interaction.response.send_message.call_args.kwargs
    assert kwargs['ephemeral'] is False
    assert isinstance(kwargs['view'], RestartConfirmationView)


def testServerSettingsCommandsAreNotOfferedInDirectMessages():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    bot.settings = SimpleNamespace(servers=[])
    bot.servers = {}
    bot.bot_server = None
    registerCommands(bot)

    for name in ('github', 'settings', 'permissions', 'post'):
        # Checks what is sent to Discord, which ignores this setting on subcommands.
        assert bot.tree.get_command(name).to_dict(bot.tree)['dm_permission'] is False, name


def testGithubLinkSavesTheThreadItIsUsedIn():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    bot.database = SimpleNamespace(linkRepo=AsyncMock())
    registerGithubCommands(bot)
    link = bot.tree.get_command('github').get_command('link')
    interaction = SimpleNamespace(
        guild_id=10,
        channel=SimpleNamespace(id=555, mention='<#555>'),
        response=SimpleNamespace(send_message=AsyncMock()),
    )

    asyncio.run(link.callback(interaction, 'owner/demo'))

    bot.database.linkRepo.assert_awaited_once_with(10, 'owner', 'demo', 555)


def testPlayersFitsEveryonesNamesWithinDiscordsLimit():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    smp = SimpleNamespace(
        name='smp', bot_id='smp', display_name='SMP', description='SMP',
        calagoapi_enabled=False, minecraft_server=True,
    )
    names = [f'Player_Number_{n:02}' for n in range(80)]
    bot.settings = SimpleNamespace(servers=[smp])
    bot.servers = {'smp': SimpleNamespace(getPlayerStats=lambda: {'count': 80, 'players': names})}
    registerServerCommands(bot)
    players = bot.tree.get_command('smp').get_command('players')
    interaction = SimpleNamespace(
        response=SimpleNamespace(defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )

    asyncio.run(players.callback(interaction))

    fields = interaction.followup.send.call_args.kwargs['embed'].fields
    assert fields[0].value == '80'
    assert len(fields[1].value) <= 1024
