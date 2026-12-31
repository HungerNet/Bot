import asyncio
import logging
import os
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiohttp
import discord
import pytest
from aiohttp import web
from discord.ext import commands
from discord.state import ConnectionState

import hungernetbot.bot as bot_module
import hungernetbot.commands.linkedrole as linkedrole_commands
from hungernetbot.commands import registerCommands
from hungernetbot.configclasses.server import ServerSettings
from hungernetbot.database import Database
from hungernetbot.feastandfamine import Answer, FeastAndFamineNews, parseFeastAndFamineConfig
from hungernetbot.hungernet import (
    DEFAULT_API_URL,
    HungerNetSettings,
    HungerNetUnavailable,
    Problem,
    parseHungerNetConfig,
)
from hungernetbot.linkedrole import (
    MASS_REMOVAL_HOLD_SECONDS,
    LinkedRoles,
    fetchLinks,
    manageProblem,
    staffProblem,
)
from hungernetbot.settings import SettingsManager


TOKEN = 'hnmb_' + 'x' * 43
GUILD = 1
LINKED = 50
OTHER = 51


# --- fakes ---------------------------------------------------------------------------------------

def _httpError(kind, status, text='refused'):
    return kind(SimpleNamespace(status=status, reason=text), text)


class FakeRole:
    def __init__(self, role_id, position, permissions=0, managed=False, name='Role'):
        self.id = role_id
        self.position = position
        self.permissions = discord.Permissions(permissions)
        self.managed = managed
        self.name = name
        self.mention = f'<@&{role_id}>'

    def __ge__(self, other):
        return self.position >= other.position


class FakeMember:
    def __init__(self, guild, user_id, roles=()):
        self.guild = guild
        self.id = user_id
        self.role_ids = set(roles)
        self.refuse = None

    def get_role(self, role_id):
        return self.guild.get_role(role_id) if role_id in self.role_ids else None

    async def add_roles(self, role, reason=None):
        await self.guild.changed('add', self, role)
        self.role_ids.add(role.id)

    async def remove_roles(self, role, reason=None):
        await self.guild.changed('remove', self, role)
        self.role_ids.discard(role.id)


class FakeGuild:
    def __init__(self, guild_id=GUILD, members=(), manage_roles=True):
        self.id = guild_id
        self.owner_id = 999
        self.unavailable = False
        self.default_role = FakeRole(guild_id, 0)
        self.roles = {role.id: role for role in (
            self.default_role, FakeRole(LINKED, 1, name='Linked'), FakeRole(OTHER, 2, name='Other'),
        )}
        self.me = SimpleNamespace(
            id=7, top_role=FakeRole(60, 10, name='HungerNet Bot'),
            guild_permissions=discord.Permissions(manage_roles=manage_roles),
        )
        self.people = {user_id: FakeMember(self, user_id) for user_id in members}
        self.log = []
        self.queries = []
        self.fetched = []
        self.missed = set()  # In the guild, but left out of the answer (a dropped connection).
        self.onChange = None

    def get_role(self, role_id):
        return self.roles.get(role_id)

    async def query_members(self, query=None, *, limit=5, user_ids=None, presences=False, cache=True):
        assert query is None and presences is False and 0 < len(user_ids) <= limit <= 100
        self.queries.append(list(user_ids))
        return [self.people[user_id] for user_id in user_ids if user_id in self.people and user_id not in self.missed]

    async def fetch_member(self, user_id):
        self.fetched.append(user_id)
        if user_id not in self.people:
            raise _httpError(discord.NotFound, 404)
        return self.people[user_id]

    async def changed(self, action, member, role):
        if member.refuse is not None:
            raise member.refuse
        self.log.append((action, member.id, role.id))
        if self.onChange is not None:
            await self.onChange(member)

    def having(self, role_id=LINKED):
        return {user_id for user_id, member in self.people.items() if role_id in member.role_ids}


def _server(bot_id='smp', hungernet=True):
    return ServerSettings(
        name=bot_id, bot_id=bot_id, display_name=bot_id.upper(), description='A server',
        hungernet=HungerNetSettings(TOKEN) if hungernet else None,
    )


class Setup:
    '''A database, a Discord server and the sync, with `links` as HungerNet's answer.'''

    def __init__(self, tmp_path, guild, servers=None, roles=None):
        self.path = tmp_path / 'bot.sqlite3'
        self.guild = guild
        self.links = frozenset()
        self.fetches = 0
        self.problem = None
        self.now = 1000.0
        self.bot = SimpleNamespace(
            settings=SimpleNamespace(servers=servers or [_server()]),
            database=Database(self.path),
            permissions=SimpleNamespace(roles=roles or {}),
            get_guild=lambda guild_id: guild if guild_id == guild.id else None,
        )

    async def __aenter__(self):
        await self.bot.database.connect()
        self.sync = LinkedRoles(self.bot)
        self.sync.clock = lambda: self.now

        async def links(server):
            self.fetches += 1
            self.sync._note(server.bot_id, server.name, self.problem)
            return (None, self.problem) if self.problem else (self.links, None)

        self.sync._links = links
        self.server = self.sync.servers[0]
        return self

    async def __aexit__(self, *_):
        await self.sync.close()
        await self.bot.database.close()

    async def set(self, role_id=LINKED):
        return await (await self.sync.setRole(self.server, self.guild, self.guild.roles[role_id]))

    async def clear(self):
        return await (await self.sync.clearRole(self.server, self.guild))

    async def run(self):
        await self.sync.syncServer(self.server)

    async def grants(self):
        rows = await self.bot.database.listLinkedRoleGrants(self.guild.id, 'smp')
        return {(row['role_id'], row['user_id']) for row in rows}


def _run(scenario):
    asyncio.run(scenario())


# --- configuration -------------------------------------------------------------------------------

def testHungerNetIsOffByDefault():
    assert parseHungerNetConfig(None, 'x') is None
    assert parseHungerNetConfig(False, 'x') is None


def testHungerNetConfigUsesTheOfficialApiUnlessToldOtherwise():
    assert parseHungerNetConfig({'token': TOKEN}, 'x') == HungerNetSettings(TOKEN, DEFAULT_API_URL)
    local = parseHungerNetConfig({'token': f' {TOKEN} ', 'api-url': 'http://localhost:8000/api/v1/'}, 'x')
    assert local == HungerNetSettings(TOKEN, 'http://localhost:8000/api/v1')


@pytest.mark.parametrize('value, message', [
    (True, 'must be false or a mapping'),
    (TOKEN, 'must be false or a mapping'),
    ({}, 'Connect the Discord bot'),
    ({'token': 'CHANGE_ME'}, 'Connect the Discord bot'),
    ({'token': 'hnmc_' + 'x' * 43}, 'token of the Minecraft mod'),
    ({'token': 'hnmb_short'}, 'complete token'),
    ({'token': TOKEN + '\n!'}, 'complete token'),
    ({'token': TOKEN, 'api_url': 'https://api.example.test'}, 'unknown settings: api_url'),
    ({'token': TOKEN, 'api-url': 5}, 'must be a URL'),
    ({'token': TOKEN, 'api-url': 'api.example.test'}, 'must be a URL'),
    ({'token': TOKEN, 'api-url': 'https://user:pw@api.example.test'}, 'must be a URL'),
    ({'token': TOKEN, 'api-url': 'https://[broken'}, 'must be a URL'),
    ({'token': TOKEN, 'api-url': 'http://api.example.test'}, 'must start with https'),
])
def testInvalidHungerNetConfigIsRejectedWithoutShowingTheToken(value, message):
    with pytest.raises(ValueError, match=message) as error:
        parseHungerNetConfig(value, 'server.yaml servers[0].hungernet')
    assert 'xxxx' not in str(error.value)


def testTokenIsNotInTheSettingsRepr():
    assert 'xxxx' not in repr(_server())


def _loadSettings(monkeypatch, tmp_path, extra=''):
    data_directory = tmp_path / 'data'
    data_directory.mkdir()
    (data_directory / 'config.yaml').write_text(
        'calagoapi: false\nbot:\n  bot-token: test-token\n'
        'webhook-secrets:\n  hungercore: bridge-webhook\n  github: github-webhook\n',
        encoding='utf-8',
    )
    (data_directory / 'server.yaml').write_text(
        'servers:\n  - bot-id: smp\n    calagoapi-enabled: false\n' + extra +
        '    minecraft-server:\n      server-ip: smp.example.test\n      server-port: 25565\n      hungerbridge:\n'
        f'        url: https://smp.example.test\n        token-id: bridge-token\n        token-secret: {"a" * 64}\n',
        encoding='utf-8',
    )
    monkeypatch.setenv('DATABASE_PATH', str(data_directory / 'bot.sqlite3'))
    return SettingsManager()


def testServerYamlEnablesTheRole(monkeypatch, tmp_path):
    settings = _loadSettings(monkeypatch, tmp_path, f'    hungernet:\n      token: {TOKEN}\n')
    assert settings.servers[0].hungernet == HungerNetSettings(TOKEN)


def testExistingServerYamlStaysOff(monkeypatch, tmp_path):
    assert _loadSettings(monkeypatch, tmp_path).servers[0].hungernet is None


# --- HungerNet's list ----------------------------------------------------------------------------

def _fetch(handler):
    async def scenario():
        seen = []

        async def links(request):
            seen.append(request)
            return await handler(request)

        app = web.Application()
        app.router.add_get('/api/v1/minecraft/bot/links', links)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, '127.0.0.1', 0)
        await site.start()
        port = runner.addresses[0][1]
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=1)) as session:
                result = await fetchLinks(session, HungerNetSettings(TOKEN, f'http://127.0.0.1:{port}/api/v1'))
        finally:
            await runner.cleanup()
        assert seen[0].headers['Authorization'] == f'Bearer {TOKEN}'
        return result

    return asyncio.run(scenario())


def testReadsTheLinkedDiscordUsers():
    async def answer(request):
        return web.json_response({'server': 'Hunger SMP', 'discord_ids': ['123456789012345678', '42', '42']})

    assert _fetch(answer) == {123456789012345678, 42}


def testNobodyLinkedIsAnAnswer():
    async def answer(request):
        return web.json_response({'server': 'Hunger SMP', 'discord_ids': []})

    assert _fetch(answer) == frozenset()


@pytest.mark.parametrize('body', [
    '', 'null', '[]', '<html>', '{"discord_ids": null}', '{"server": "Hunger SMP"}', '{"discord_ids": {"1": 2}}',
    '{"discord_ids": ["123", 456]}', '{"discord_ids": ["123", "abc"]}', '{"discord_ids": ["0"]}',
    '{"discord_ids": ["123", ', '{"discord_ids": ["\\u0661\\u0662"]}',
])
def testAStrangeAnswerIsNotTakenForAList(body):
    async def answer(request):
        return web.Response(text=body, content_type='application/json')

    with pytest.raises(HungerNetUnavailable) as error:
        _fetch(answer)
    assert error.value.problem.kind == 'answer'


@pytest.mark.parametrize('status, kind', [(401, 'token'), (403, 'unavailable'), (404, 'unavailable'), (503, 'unavailable')])
def testErrorsAreNotTakenForAList(status, kind):
    async def answer(request):
        return web.json_response({'discord_ids': []}, status=status)

    with pytest.raises(HungerNetUnavailable) as error:
        _fetch(answer)
    assert error.value.problem.kind == kind
    assert 'xxxx' not in error.value.problem.text


def testTheTokenIsNotSentToARedirectTarget():
    async def answer(request):
        raise web.HTTPFound('http://127.0.0.1:9/elsewhere')

    with pytest.raises(HungerNetUnavailable, match='HTTP 302'):
        _fetch(answer)


def testATimeoutIsReported():
    async def answer(request):
        await asyncio.sleep(1.5)
        return web.json_response({'discord_ids': []})

    with pytest.raises(HungerNetUnavailable, match='in time'):
        _fetch(answer)


def testAnUnreachableApiIsReported():
    async def scenario():
        async with aiohttp.ClientSession() as session:
            await fetchLinks(session, HungerNetSettings(TOKEN, 'http://127.0.0.1:9/api/v1'))

    with pytest.raises(HungerNetUnavailable, match='could not be reached'):
        asyncio.run(scenario())


# --- which roles are allowed ---------------------------------------------------------------------

def testRolesTheBotCannotGive():
    guild = FakeGuild()
    assert manageProblem(guild, guild.roles[LINKED]) is None
    assert manageProblem(guild, guild.default_role).kind == 'everyone'
    assert manageProblem(guild, FakeRole(70, 1, managed=True)).kind == 'managed'
    assert manageProblem(guild, FakeRole(70, 10)).kind == 'position'
    assert 'HungerNet Bot' in manageProblem(guild, FakeRole(70, 11)).text
    assert manageProblem(FakeGuild(manage_roles=False), FakeRole(70, 1)).kind == 'permission'

    guild.owner_id = guild.me.id
    assert manageProblem(guild, FakeRole(70, 11)) is None


@pytest.mark.parametrize('permission', ['administrator', 'manage_guild', 'manage_roles', 'ban_members', 'moderate_members'])
def testStaffRolesAreRefused(permission):
    role = FakeRole(70, 1, permissions=discord.Permissions(**{permission: True}).value)
    problem = staffProblem(FakeGuild(), role)
    assert problem.kind == 'staff'
    assert permission.replace('_', ' ') in problem.text


def testPermissionsEveryoneHasAreNoReasonToRefuse():
    guild = FakeGuild()
    guild.default_role.permissions = discord.Permissions(mention_everyone=True, send_messages=True)
    copied = FakeRole(70, 1, permissions=guild.default_role.permissions.value)
    assert staffProblem(guild, copied) is None
    copied.permissions.update(ban_members=True)
    assert 'mention everyone' not in staffProblem(guild, copied).text


@pytest.mark.parametrize('nodes, refused', [
    ({'smp.admin'}, True), ({'*'}, True), ({'smp.*'}, True), ({'smp'}, True), ({'ping', 'smp.power'}, True),
    ({'ping', 'smp.players', '*.status'}, False), (set(), False),
])
def testRolesWithStaffCommandsInPermissionsYamlAreRefused(nodes, refused):
    permissions = SimpleNamespace(roles={'70': nodes})
    assert (staffProblem(FakeGuild(), FakeRole(70, 1), permissions) is not None) is refused


def testOneRoleCannotServeTwoServers(tmp_path):
    async def scenario():
        guild = FakeGuild()
        async with Setup(tmp_path, guild, servers=[_server(), _server('creative'), _server('dev', hungernet=False)]) as setup:
            smp, creative = setup.sync.servers
            await setup.set()
            assert await setup.sync.checkRole(smp, guild, guild.roles[LINKED]) is None
            assert (await setup.sync.checkRole(creative, guild, guild.roles[LINKED])).kind == 'used'
            assert await setup.sync.checkRole(creative, guild, guild.roles[OTHER]) is None

    _run(scenario)


# --- giving and taking ---------------------------------------------------------------------------

def testLinkedMembersGetTheRoleAndUnlinkedOnesLoseIt(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1, 2, 3])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1, 2, 404})
            result = await setup.set()
            assert (result.given, result.taken, result.present, result.problem) == (2, 0, 2, None)
            assert guild.having() == {1, 2}

            await setup.run()
            assert len(guild.log) == 2  # Nothing to change, so nothing is sent.

            setup.links = frozenset({2, 3})
            await setup.run()
            assert guild.having() == {2, 3}
            assert await setup.grants() == {(LINKED, 2), (LINKED, 3)}

    _run(scenario)


def testARoleGivenByHandIsNeverTaken(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1, 2])
        guild.people[1].role_ids.add(LINKED)
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1, 2})
            assert (await setup.set()).given == 1
            setup.links = frozenset()
            await setup.run()
            assert guild.having() == {1}

            setup.links = frozenset({1, 2})
            await setup.run()
            assert (await setup.clear()).taken == 1
            assert guild.having() == {1}

    _run(scenario)


def testRejoiningMembersGetTheRoleAgain(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1})
            await setup.set()

            del guild.people[1]
            await setup.run()
            assert await setup.grants() == set()

            guild.people[1] = FakeMember(guild, 1)
            await setup.run()
            assert guild.having() == {1}
            assert await setup.grants() == {(LINKED, 1)}

    _run(scenario)


def testARoleGivenByHandAfterRejoiningIsNotTaken(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1})
            await setup.set()
            del guild.people[1]
            await setup.run()

            setup.links = frozenset()
            guild.people[1] = FakeMember(guild, 1, roles=[LINKED])
            await setup.run()
            assert guild.having() == {1}

    _run(scenario)


def testMembersMissingFromAnInterruptedAnswerAreStillHandled(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1, 2])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1, 2})
            await setup.set()

            guild.missed = {1, 2}
            setup.links = frozenset({2})
            await setup.run()
            assert guild.having() == {2}
            assert await setup.grants() == {(LINKED, 2)}
            assert guild.fetched == [1, 2]

    _run(scenario)


def testMembersAreLookedUpAHundredAtATime(tmp_path):
    async def scenario():
        guild = FakeGuild(members=range(1000, 1250))
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset(range(1000, 1250))
            assert (await setup.set()).given == 250
            assert [len(query) for query in guild.queries] == [100, 100, 50]
            assert guild.fetched == []

    _run(scenario)


def testAnotherRoleReplacesTheFirst(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1, 2])
        guild.people[2].role_ids.add(LINKED)
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1, 2})
            await setup.set()
            result = await setup.set(OTHER)
            assert (result.given, result.taken) == (2, 1)
            assert guild.having() == {2}
            assert guild.having(OTHER) == {1, 2}

    _run(scenario)


def testAnOldRoleThatCannotBeTakenDoesNotBlockTheNewOne(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1})
            await setup.set()
            guild.roles[LINKED].position = 20
            result = await setup.set(OTHER)
            assert (result.given, result.kept, result.problem.kind) == (1, 1, 'position')

            guild.roles[LINKED].position = 1
            await setup.run()
            assert guild.having() == set()
            assert guild.having(OTHER) == {1}

    _run(scenario)


def testClearTakesTheRoleBackAndStops(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1, 2])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1, 2})
            await setup.set()
            fetches = setup.fetches
            result = await setup.clear()
            assert (result.taken, result.kept, result.problem) == (2, 0, None)
            assert guild.having() == set()

            await setup.run()
            assert guild.having() == set()
            assert setup.fetches == fetches  # Nothing left to do, so HungerNet isn't asked.
            assert (await setup.clear()).taken == 0

    _run(scenario)


def testClearWorksWhileHungerNetIsDownAndIsFinishedLater(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1, 2])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1, 2})
            await setup.set()
            setup.problem = Problem('unavailable', 'down')
            guild.me.guild_permissions = discord.Permissions.none()
            result = await setup.clear()
            assert (result.taken, result.kept, result.problem.kind) == (0, 2, 'permission')
            assert guild.having() == {1, 2}

            guild.me.guild_permissions = discord.Permissions(manage_roles=True)
            await setup.run()
            assert guild.having() == set()

    _run(scenario)


def testClearStopsARunningHandout(tmp_path):
    async def scenario():
        guild = FakeGuild(members=range(1, 21))
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset(range(1, 21))
            clearing = []

            async def clearAfterThree(member):
                if not clearing and len(guild.log) == 3:
                    clearing.append(await setup.sync.clearRole(setup.server, guild))

            guild.onChange = clearAfterThree
            assert (await setup.set()).given == 3
            assert (await clearing[0]).taken == 3
            assert guild.having() == set()
            assert await setup.grants() == set()

    _run(scenario)


def testGrantsSurviveARestart(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1})
            await setup.set()
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset()
            await setup.run()
            assert guild.having() == set()

    _run(scenario)


def testOtherDiscordServersAreNotTouched(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1])
        async with Setup(tmp_path, guild) as setup:
            await setup.bot.database.setServerLinkedRole(2, 'smp', LINKED)  # The bot was removed there.
            await setup.bot.database.setServerLinkedRole(GUILD, 'creative', LINKED)  # No token any more.
            setup.links = frozenset({1})
            await setup.run()
            assert guild.log == []
            assert setup.fetches == 0

    _run(scenario)


# --- when something is wrong ---------------------------------------------------------------------

def _messages(caplog):
    return [record.getMessage() for record in caplog.records if record.name == 'hungernetbot.linkedrole']


def testNothingChangesWhileHungerNetIsDownAndTheLogSaysSoOnce(tmp_path, caplog):
    caplog.set_level(logging.INFO)

    async def scenario():
        guild = FakeGuild(members=[1])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1})
            await setup.set()
            assert _messages(caplog) == []

            for problem in (Problem('unavailable', 'HTTP 502.'), Problem('unavailable', 'HTTP 503.'), Problem('token', 'refused.')):
                setup.problem = problem
                await setup.run()
            assert guild.having() == {1}
            assert [message.split(': ')[1] for message in _messages(caplog)] == ['HTTP 502.', 'refused.']

            setup.problem = None
            await setup.run()
            await setup.run()
            assert _messages(caplog)[2:] == ['Linked player role of smp: working again.']

    _run(scenario)


def testLosingMostMembersAtOnceHasToLast(tmp_path, caplog):
    async def scenario():
        guild = FakeGuild(members=range(1, 11))
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset(range(1, 11))
            await setup.set()

            setup.links = frozenset()
            await setup.run()
            setup.now += MASS_REMOVAL_HOLD_SECONDS - 1
            await setup.run()
            assert len(guild.having()) == 10
            assert len([message for message in _messages(caplog) if '10 of the 10' in message]) == 1

            setup.links = frozenset(range(1, 11))  # It was a mistake: the wait starts over.
            await setup.run()
            setup.links = frozenset()
            await setup.run()
            setup.now += MASS_REMOVAL_HOLD_SECONDS - 1
            await setup.run()
            assert len(guild.having()) == 10

            setup.now += 1
            await setup.run()
            assert guild.having() == set()

    _run(scenario)


def testNewPlayersGetTheRoleWhileAMassRemovalIsHeld(tmp_path):
    async def scenario():
        guild = FakeGuild(members=range(1, 12))
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset(range(1, 11))
            await setup.set()
            setup.links = frozenset({11})
            await setup.run()
            assert guild.having() == set(range(1, 12))

    _run(scenario)


def testAFewMembersLeavingIsNotHeld(tmp_path):
    async def scenario():
        guild = FakeGuild(members=range(1, 21))
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset(range(1, 21))
            await setup.set()
            setup.links = frozenset(range(1, 11))
            await setup.run()
            assert guild.having() == set(range(1, 11))

    _run(scenario)


def testADeletedRoleIsReportedOnceAndCanBeReplaced(tmp_path, caplog):
    async def scenario():
        guild = FakeGuild(members=[1])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1})
            await setup.set()
            del guild.roles[LINKED]
            await setup.run()
            await setup.run()
            assert len(_messages(caplog)) == 1
            assert 'role was deleted' in _messages(caplog)[0]

            result = await setup.set(OTHER)
            assert (result.given, result.taken, result.problem) == (1, 0, None)
            assert await setup.grants() == {(OTHER, 1)}

    _run(scenario)


def testARoleThatBecomesAStaffRoleIsNotGivenAnyMore(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1, 2])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1})
            await setup.set()
            guild.roles[LINKED].permissions = discord.Permissions(ban_members=True)
            setup.links = frozenset({2})
            await setup.run()
            assert guild.having() == set()

    _run(scenario)


def testMembersWhoLeaveDuringTheHandoutAreSkipped(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1, 2])
        guild.people[1].refuse = _httpError(discord.NotFound, 404)
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1, 2})
            result = await setup.set()
            assert (result.given, result.problem) == (1, None)
            assert await setup.grants() == {(LINKED, 2)}

    _run(scenario)


def testRepeatedRefusalsStopTheHandoutWithoutRecordingAnything(tmp_path):
    async def scenario():
        guild = FakeGuild(members=range(1, 10))
        for member in guild.people.values():
            member.refuse = _httpError(discord.Forbidden, 403, 'Missing Permissions')
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset(range(1, 10))
            result = await setup.set()
            assert (result.given, result.problem.kind) == (0, 'forbidden')
            assert 'Missing Permissions' in result.problem.text
            assert await setup.grants() == set()

    _run(scenario)


def testOneRefusedMemberDoesNotBlockTheOthers(tmp_path):
    async def scenario():
        guild = FakeGuild(members=range(1, 10))
        guild.people[1].refuse = _httpError(discord.Forbidden, 403)
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset(range(1, 10))
            result = await setup.set()
            assert (result.given, result.problem) == (8, None)

    _run(scenario)


def testAnUnclearFailureKeepsTheRecordSoTheRoleCanBeTakenBack(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1])
        member = guild.people[1]
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1})
            member.refuse = _httpError(discord.HTTPException, 500, 'server error')
            assert (await setup.set()).problem.kind == 'discord'
            assert await setup.grants() == {(LINKED, 1)}

            member.refuse = None
            member.role_ids.add(LINKED)  # Discord had carried it out after all.
            setup.links = frozenset()
            await setup.run()
            assert guild.having() == set()

    _run(scenario)


def testOneFailedRequestDoesNotDelayTheOthers(tmp_path):
    async def scenario():
        guild = FakeGuild(members=range(1, 7))
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1, 2, 3})
            await setup.set()

            guild.people[1].refuse = guild.people[4].refuse = _httpError(discord.HTTPException, 500, 'server error')
            result = await setup.sync.syncGuild(setup.server, guild, frozenset({4, 5, 6}))
            assert (result.taken, result.kept, result.given, result.problem.kind) == (2, 1, 2, 'discord')
            assert guild.having() == {1, 5, 6}

            guild.people[1].refuse = guild.people[4].refuse = None
            result = await setup.sync.syncGuild(setup.server, guild, frozenset({4, 5, 6}))
            assert result.problem is None
            assert guild.having() == {4, 5, 6}

    _run(scenario)


def testSeveralFailedRequestsInARowEndTheSync(tmp_path):
    async def scenario():
        guild = FakeGuild(members=range(1, 10))
        tried = []

        async def changed(action, member, role):
            tried.append(member.id)
            raise ConnectionResetError('closed')

        guild.changed = changed
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset(range(1, 10))
            assert (await setup.set()).problem.kind == 'discord'
            assert len(tried) == 3

    _run(scenario)


def testAFailedAbsenceCheckDoesNotDelayTheOthers(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1, 2, 3])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1, 2})
            await setup.set()
            guild.missed = {1, 2}
            fetch = guild.fetch_member

            async def fetch_member(user_id):
                if user_id == 1:
                    raise _httpError(discord.HTTPException, 500, 'server error')
                return await fetch(user_id)

            guild.fetch_member = fetch_member
            result = await setup.sync.syncGuild(setup.server, guild, frozenset({3}))
            assert (result.taken, result.kept, result.given, result.problem.kind) == (1, 1, 1, 'discord')
            assert guild.having() == {1, 3}
            assert await setup.grants() == {(LINKED, 1), (LINKED, 3)}

    _run(scenario)


@pytest.mark.parametrize('error', [asyncio.TimeoutError(), discord.ClientException('closed'), ConnectionResetError()])
def testAFailedMemberLookupChangesNothing(tmp_path, error):
    async def scenario():
        guild = FakeGuild(members=[1, 2])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1})
            await setup.set()

            async def failing(**_):
                raise error

            query, guild.query_members = guild.query_members, failing
            setup.links = frozenset({2})
            result = await setup.sync.syncGuild(setup.server, guild, setup.links)
            assert result.problem.kind == 'discord'
            assert guild.having() == {1}

            guild.query_members = query
            await setup.run()
            assert guild.having() == {2}

    _run(scenario)


def testAnUnavailableDiscordServerIsLeftAlone(tmp_path):
    async def scenario():
        guild = FakeGuild(members=[1])
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1})
            await setup.set()
            guild.unavailable = True
            guild.roles.clear()
            setup.links = frozenset()
            await setup.run()
            assert await setup.grants() == {(LINKED, 1)}

    _run(scenario)


# --- commands ------------------------------------------------------------------------------------

def _commandBot(hungernet=True, guild=None, linked_roles=None):
    bot = commands.Bot(command_prefix='!', intents=discord.Intents.none())
    server = _server(hungernet=hungernet)
    bot.settings = SimpleNamespace(servers=[server])
    bot.servers = {'smp': object()}
    bot.bot_server = None
    bot.linked_roles = linked_roles if linked_roles is not None else (object() if hungernet else None)
    bot.get_guild = lambda guild_id: guild
    registerCommands(bot)
    return bot


def _interaction(guild, top_role=9, user_id=5):
    return SimpleNamespace(
        guild_id=guild.id if guild else None, guild=guild,
        user=SimpleNamespace(id=user_id, top_role=FakeRole(80, top_role)),
        response=SimpleNamespace(defer=AsyncMock()), followup=SimpleNamespace(send=AsyncMock()),
    )


def _reply(interaction):
    interaction.response.defer.assert_awaited_once_with(thinking=True, ephemeral=True)
    interaction.followup.send.assert_awaited_once()
    assert interaction.followup.send.call_args.kwargs['ephemeral'] is True
    embed = interaction.followup.send.call_args.kwargs['embed']
    return embed.title, {field.name: field.value for field in embed.fields}


def testCommandsExistOnlyWithAToken():
    group = _commandBot().tree.get_command('smp').get_command('linked-role')
    assert {command.qualified_name for command in group.commands} == {'smp linked-role set', 'smp linked-role clear'}
    group.to_dict(_commandBot().tree)
    assert _commandBot(hungernet=False).tree.get_command('smp').get_command('linked-role') is None


def _useCommand(tmp_path, guild, name, prepare=None, interaction=None, **arguments):
    async def scenario():
        async with Setup(tmp_path, guild) as setup:
            setup.links = frozenset({1, 2})
            if prepare is not None:
                await prepare(setup)
            bot = _commandBot(guild=guild, linked_roles=setup.sync)
            command = bot.tree.get_command('smp').get_command('linked-role').get_command(name)
            used = interaction or _interaction(guild)
            await command.callback(used, **arguments)
            return _reply(used), await setup.bot.database.getServerLinkedRole(GUILD, 'smp')

    return asyncio.run(scenario())


def testSetCommandGivesTheRoleAndSaysSo(tmp_path):
    guild = FakeGuild(members=[1, 2, 3])
    (title, fields), saved = _useCommand(tmp_path, guild, 'set', role=guild.roles[LINKED])
    assert 'Linked player role updated' in title
    assert fields == {
        'Server': 'SMP', 'Role': f'<@&{LINKED}>',
        'Members': '2 members here linked their account; the bot gave the role to 2 of them just now.',
    }
    assert guild.having() == {1, 2}
    assert saved == LINKED


def testSetCommandSavesTheRoleAndExplainsWhenHungerNetRefuses(tmp_path):
    async def refused(setup):
        setup.problem = Problem('token', 'HungerNet refused the token.')

    guild = FakeGuild(members=[1])
    (_, fields), saved = _useCommand(tmp_path, guild, 'set', prepare=refused, role=guild.roles[LINKED])
    assert fields['Problem'] == 'HungerNet refused the token.'
    assert 'Members' not in fields
    assert saved == LINKED


def testSetCommandRefusesAnUnusableRole(tmp_path):
    guild = FakeGuild(members=[1])
    guild.roles[LINKED].position = 30
    (title, fields), saved = _useCommand(tmp_path, guild, 'set', role=guild.roles[LINKED])
    assert 'cannot be used' in title
    assert 'below its own highest role' in fields['Reason']
    assert saved is None
    assert guild.log == []


def testSetCommandRefusesARoleAboveTheUsersOwn(tmp_path):
    guild = FakeGuild(members=[1])
    (_, fields), saved = _useCommand(
        tmp_path, guild, 'set', interaction=_interaction(guild, top_role=1), role=guild.roles[LINKED],
    )
    assert fields['Reason'] == 'Choose a role below your own highest role.'
    assert saved is None


def testTheOwnerMayChooseAnyRole(tmp_path):
    guild = FakeGuild(members=[1])
    owner = _interaction(guild, top_role=0, user_id=guild.owner_id)
    _, saved = _useCommand(tmp_path, guild, 'set', interaction=owner, role=guild.roles[LINKED])
    assert saved == LINKED


def testSetCommandDoesNotWaitForALongHandout(tmp_path, monkeypatch):
    monkeypatch.setattr(linkedrole_commands, 'WAIT_SECONDS', 0.05)
    guild = FakeGuild(members=[1, 2])

    async def slowly(member):
        await asyncio.sleep(0.2)

    guild.onChange = slowly
    (_, fields), saved = _useCommand(tmp_path, guild, 'set', role=guild.roles[LINKED])
    assert 'giving it out now' in fields['Members']
    assert saved == LINKED


def testClearCommandSaysHowManyLostTheRole(tmp_path):
    guild = FakeGuild(members=[1, 2])

    async def configured(setup):
        await setup.set()

    (title, fields), saved = _useCommand(tmp_path, guild, 'clear', prepare=configured)
    assert 'cleared' in title
    assert fields == {'Server': 'SMP', 'Members': 'The bot took the role from 2 members.'}
    assert saved is None


def testClearCommandSaysWhatIsLeftToDo(tmp_path):
    guild = FakeGuild(members=[1])

    async def configured(setup):
        await setup.set()
        guild.me.guild_permissions = discord.Permissions.none()

    (_, fields), _ = _useCommand(tmp_path, guild, 'clear', prepare=configured)
    assert fields['Members'] == 'The bot took the role from 0 members.'
    assert fields['Still to do'].startswith('1 member may still have it')
    assert 'Manage Roles' in fields['Problem']


@pytest.mark.parametrize('name, arguments', [('set', {'role': FakeRole(LINKED, 1)}), ('clear', {})])
def testCommandsExplainThemselvesInDirectMessages(name, arguments):
    bot = _commandBot()
    interaction = _interaction(None)
    asyncio.run(bot.tree.get_command('smp').get_command('linked-role').get_command(name).callback(interaction, **arguments))
    assert 'Not available here' in _reply(interaction)[0]


# --- the bot -------------------------------------------------------------------------------------

def _botSettings(tmp_path, hungernet):
    server = _server(hungernet=hungernet)
    server.bridge_url, server.bridge_token_id, server.bridge_token_secret = 'https://api.example.test', 'bot', 'a' * 64
    return SimpleNamespace(
        permissions_path=tmp_path / 'permissions.yaml', database_path=tmp_path / 'bot.sqlite3',
        posts_directory=tmp_path / 'posts', calagoapi_enabled=False, bot_server_id=None, dev_guild_ids=[],
        github_webhook_secret='secret', servers=[server], feast_and_famine=parseFeastAndFamineConfig(None),
    )


@pytest.mark.parametrize('hungernet', [True, False])
def testBotStartsAndStopsTheSyncOnlyWhenConfigured(monkeypatch, tmp_path, hungernet):
    async def nothing(*args):
        pass

    monkeypatch.setattr(bot_module, '_syncCommands', nothing)
    monkeypatch.setattr(bot_module, 'createBridgeWebhook', lambda bot: SimpleNamespace(
        app=SimpleNamespace(include_router=lambda router: None), start=nothing, stop=nothing,
    ))
    synced = []
    asked = []

    async def ask(self, server, after=None):
        asked.append(after)
        return Answer(len(asked) > 1, True, [], None, 0, [])  # The mod is there from the second time on.

    monkeypatch.setattr(FeastAndFamineNews, 'ask', ask)

    async def verify():
        bot = bot_module.HungerNetBot(_botSettings(tmp_path, hungernet))
        assert bot.intents.members is False

        async def ready():
            pass

        async def syncServer(server):
            synced.append(server.name)
            raise RuntimeError('one failure must not end the task')

        async def sync(guild=None):
            synced.append(guild)

        bot.wait_until_ready = ready
        bot.tree.sync = sync
        try:
            await bot.setup_hook()
            if hungernet:
                assert bot.tree.get_command('smp').get_command('faf') is None
                bot.linked_roles.syncServer = syncServer
                await asyncio.sleep(0.05)
                assert not bot.linked_roles._loop_task.done()
                assert bot.tree.get_command('smp').get_command('faf') is not None
            else:
                assert bot.linked_roles is None and bot.feast_and_famine is None
        finally:
            await bot.close()
        if hungernet:
            assert bot.linked_roles._loop_task.done()
            assert all(task.done() for task in bot.feast_and_famine._tasks)

    asyncio.run(verify())
    assert sorted(map(str, synced)) == (['None', 'smp'] if hungernet else [])


def testDiscordPyLooksMembersUpByIdWithoutTheMembersIntent():
    '''The intents the bot runs with are enough for the member request it makes.'''
    async def scenario():
        sent = []

        class Socket:
            async def request_chunks(self, guild_id, **request):
                sent.append((guild_id, request))
                state.loop.call_later(0.01, state.process_chunk_requests, guild_id, request['nonce'], [], True)

        state = ConnectionState(
            dispatch=lambda *_: None, handlers={}, hooks={}, http=None, intents=discord.Intents.default(),
        )
        state.loop = asyncio.get_running_loop()
        state._get_websocket = lambda *_, **__: Socket()
        guild = discord.Guild(data={'id': '1', 'name': 'Test', 'roles': []}, state=state)
        assert await guild.query_members(user_ids=[5, 6], limit=100, cache=False) == []
        guild_id, request = sent[0]
        assert (guild_id, request['user_ids'], request['limit'], request['query']) == (1, [5, 6], 100, None)

    _run(scenario)


# --- database ------------------------------------------------------------------------------------

def testLinkedRolesArePersistedPerGuildAndServer(tmp_path):
    async def scenario():
        database = Database(tmp_path / 'bot.sqlite3')
        await database.connect()
        try:
            await database.setServerLinkedRole(1, 'SMP', 50)
            await database.setServerLinkedRole(1, 'smp', 51)
            await database.setServerLinkedRole(2, 'smp', 52)
            assert await database.getServerLinkedRole(1, 'smp') == 51
            assert await database.getServerLinkedRole(1, 'creative') is None

            await database.addLinkedRoleGrant(3, 'smp', 50, 7)
            await database.addLinkedRoleGrant(3, 'smp', 50, 7)
            await database.addLinkedRoleGrant(3, 'smp', 51, 8)
            assert await database.listLinkedRoleGuilds('smp') == [1, 2, 3]
            await database.clearServerLinkedRole(2, 'smp')
            await database.removeLinkedRoleGrant(3, 'smp', 50, 7)
            assert await database.listLinkedRoleGrants(3, 'smp') == [{'role_id': 51, 'user_id': 8}]
            await database.forgetLinkedRole(3, 'smp', 51)
            assert await database.listLinkedRoleGuilds('smp') == [1]
        finally:
            await database.close()

    _run(scenario)


def testImportOrderHasNoCycle():
    for module in ('hungernetbot.linkedrole', 'hungernetbot.configclasses.server', 'hungernetbot.commands'):
        environment = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1'}
        subprocess.run([sys.executable, '-c', f'import {module}'], check=True, env=environment)
