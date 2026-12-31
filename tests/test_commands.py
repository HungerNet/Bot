import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest
from discord.ext import commands

from hungernetbot.commands import registerCommands, registerPostCommand
from hungernetbot.commands.github import registerGithubCommands
from hungernetbot.commands.permissions import registerPermissionCommands
from hungernetbot.commands.restart import RestartConfirmationView, registerRestartCommand
from hungernetbot.commands.server import registerServerCommands
from hungernetbot.feastandfamine import parseFeastAndFamineConfig
from hungernetbot.hungernet import HungerNetSettings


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


def _playersFields(names):
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    smp = SimpleNamespace(
        name='smp', bot_id='smp', display_name='SMP', description='SMP',
        calagoapi_enabled=False, minecraft_server=True,
    )
    bot.settings = SimpleNamespace(servers=[smp])
    bot.servers = {'smp': SimpleNamespace(getPlayerStats=lambda: {'count': len(names), 'players': names})}
    registerServerCommands(bot)
    players = bot.tree.get_command('smp').get_command('players')
    interaction = SimpleNamespace(
        response=SimpleNamespace(defer=AsyncMock()),
        followup=SimpleNamespace(send=AsyncMock()),
    )

    asyncio.run(players.callback(interaction))

    return [field.value for field in interaction.followup.send.call_args.kwargs['embed'].fields]


def testPlayersFitsEveryonesNamesWithinDiscordsLimit():
    count, players = _playersFields([f'Player_Number_{n:02}' for n in range(80)])

    assert count == '80'
    assert len(players) <= 1024


def testPlayersShowsUnderscoresInsteadOfFormattingNames():
    assert _playersFields(['_Sam_', 'SWIllZ__', 'Alex']) == ['3', '\\_Sam\\_\nSWIllZ\\_\\_\nAlex']


def _helpBot(servers):
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    bot.settings = SimpleNamespace(servers=servers)
    bot.servers = {server.name: object() for server in servers}
    bot.bot_server = None
    registerCommands(bot)
    interaction = SimpleNamespace(response=SimpleNamespace(send_message=AsyncMock()))
    asyncio.run(bot.tree.get_command('help').callback(interaction))
    return bot, interaction.response.send_message.call_args.kwargs['embed'].fields[0].value


def _helpServer(name, **changes):
    return SimpleNamespace(**{
        'name': name, 'bot_id': name, 'display_name': name, 'description': name, 'oxide_id': None,
        'calagoapi_enabled': True, 'minecraft_server': True, 'hungernet': object(), **changes,
    })


def testHelpListsOnlyCommandsThatExist():
    bot, text = _helpBot([
        _helpServer('smp'), _helpServer('proxy', minecraft_server=False, hungernet=None),
        _helpServer('creative', calagoapi_enabled=False, hungernet=None),
    ])

    assert text.splitlines() == [
        '`/smp` status, players, top, power, admin run, admin statistics',
        '`/proxy` status, power, admin run',
        '`/creative` status, players, admin run, admin statistics',
    ]
    for line in text.splitlines():
        server, names = line.removeprefix('`/').split('` ')
        listed = set(names.split(', '))
        existing = {
            command.qualified_name.removeprefix(f'{server} ')
            for command in bot.tree.get_command(server).walk_commands()
            if not isinstance(command, discord.app_commands.Group)
        }
        assert listed == existing


def testHelpFitsWithinDiscordsLimitWithManyServers():
    _, text = _helpBot([_helpServer(f'server-with-a-long-name-{n:02}') for n in range(40)])
    lines = text.splitlines()
    assert len(text) <= 1024
    assert lines[-1] == f'And {40 - (len(lines) - 1)} more'


@pytest.mark.parametrize('group', ['oxide', 'faf'])
@pytest.mark.parametrize('name, arguments', [('channel', {'channel': SimpleNamespace(id=5, mention='<#5>')}), ('clear', {})])
@pytest.mark.parametrize('guild_id', [None, 10])
def testNotificationChannelsNeedADiscordServer(group, name, arguments, guild_id):
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    smp = SimpleNamespace(
        name='smp', bot_id='smp', display_name='SMP', description='SMP', oxide_id='smp',
        calagoapi_enabled=False, minecraft_server=False, hungernet=HungerNetSettings('hnmb_' + 'x' * 20),
    )
    bot.settings = SimpleNamespace(servers=[smp], feast_and_famine=parseFeastAndFamineConfig(None))
    bot.feast_and_famine = SimpleNamespace(installed={'smp'})
    bot.servers = {'smp': object()}
    bot.database = AsyncMock()
    registerServerCommands(bot)
    interaction = SimpleNamespace(guild_id=guild_id, response=SimpleNamespace(send_message=AsyncMock()))

    asyncio.run(bot.tree.get_command('smp').get_command(group).get_command(name).callback(interaction, **arguments))

    interaction.response.send_message.assert_awaited_once()
    title = interaction.response.send_message.call_args.kwargs['embed'].title
    assert title.endswith('Not available here') is (guild_id is None)
    assert len(bot.database.method_calls) == (0 if guild_id is None else 1)


def testSettingsSayWhenThereIsNoAlertOwner():
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    bot.settings = SimpleNamespace(servers=[])
    bot.servers = {}
    bot.bot_server = None
    bot.database = SimpleNamespace(getGuildSettings=AsyncMock(
        return_value=SimpleNamespace(notification_channel_id=None, owner_user_id=None),
    ))
    registerCommands(bot)
    interaction = SimpleNamespace(guild_id=10, response=SimpleNamespace(send_message=AsyncMock()))

    asyncio.run(bot.tree.get_command('settings').get_command('show').callback(interaction))

    fields = interaction.response.send_message.call_args.kwargs['embed'].fields
    assert fields[1].value == 'Not configured; critical alerts will mention nobody.'
