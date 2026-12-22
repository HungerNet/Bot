'''The linked-player role: Discord members who linked their Minecraft account on HungerNet get a role.

HungerNet lists the Discord users who linked a player; every few minutes the bot compares that list
with each Discord server that chose a role. It records every role it gives, and only ever takes back
those: a role someone gave by hand stays.
'''

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import aiohttp
import discord


logger = logging.getLogger(__name__)

DEFAULT_API_URL = 'https://api.hungernet.dev/api/v1'
SYNC_SECONDS = 5 * 60
REQUEST_TIMEOUT_SECONDS = 15
QUERY_SIZE = 100  # Discord's limit for one member request.
MAX_ABSENCE_CHECKS = 25  # Per sync; each one is a separate request.
MAX_REFUSALS = 3

# Losing more than half of the role's members at once is more likely a mistake (a restored
# database, the wrong token) than players leaving, so it has to last this long to be believed.
MASS_REMOVAL_MINIMUM = 5
MASS_REMOVAL_HOLD_SECONDS = 60 * 60

GIVE_REASON = 'Linked their Minecraft account on HungerNet'
TAKE_REASON = 'No longer linked on HungerNet'
CLEAR_REASON = 'The linked player role was changed or cleared'

# Anyone can link an account, so the role must not carry any of these.
STAFF_PERMISSIONS = (
    'administrator', 'manage_guild', 'manage_roles', 'manage_channels', 'manage_webhooks', 'manage_expressions',
    'manage_events', 'manage_threads', 'manage_messages', 'manage_nicknames', 'kick_members', 'ban_members',
    'moderate_members', 'mute_members', 'deafen_members', 'move_members', 'mention_everyone', 'view_audit_log',
)
PUBLIC_BOT_COMMANDS = ('ping', 'help', 'status', 'players')

_TOKEN_PATTERN = re.compile(r'hnmb_[A-Za-z0-9_-]{16,}')
_DISCORD_ID_PATTERN = re.compile(r'[1-9][0-9]{0,19}')


# Configuration

@dataclass
class HungerNetSettings:
    token: str = field(repr=False)
    api_url: str = DEFAULT_API_URL


def parseHungerNetConfig(value, label):
    '''Validates a server.yaml `hungernet` entry. Missing or false means off; errors never show the token.'''
    if value is None or value is False:
        return None
    if not isinstance(value, dict):
        raise ValueError(f'{label} must be false or a mapping with token')
    unknown = {str(key) for key in value} - {'token', 'api-url'}
    if unknown:
        raise ValueError(f'{label} has unknown settings: {", ".join(sorted(unknown))}')

    token = value.get('token')
    if not isinstance(token, str) or not token.strip() or token == 'CHANGE_ME':
        raise ValueError(f'{label}.token must be the token from HungerNet: Admin > Minecraft > Connect the Discord bot')
    token = token.strip()
    if token.startswith('hnmc_'):
        raise ValueError(f'{label}.token is the token of the Minecraft mod (hnmc_); the bot needs its own (hnmb_)')
    if not _TOKEN_PATTERN.fullmatch(token):
        raise ValueError(f'{label}.token must be the complete token from HungerNet, which starts with hnmb_')

    api_url = value.get('api-url', DEFAULT_API_URL)
    try:
        parts = urlsplit(api_url) if isinstance(api_url, str) else None
        host = parts.hostname if parts else None
    except ValueError:
        host = None
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError(f'{label}.api-url must be a URL such as {DEFAULT_API_URL}')
    if parts.scheme != 'https' and not (parts.scheme == 'http' and host in ('localhost', '127.0.0.1', '::1')):
        raise ValueError(f'{label}.api-url must start with https://, or the token could be read on the way')
    return HungerNetSettings(token=token, api_url=api_url.rstrip('/'))


# HungerNet

@dataclass
class Problem:
    kind: str
    text: str


class LinksUnavailable(Exception):
    def __init__(self, kind, text):
        super().__init__(text)
        self.problem = Problem(kind, text)


async def fetchLinks(session, settings):
    '''The Discord user IDs with a linked Minecraft player. Raises LinksUnavailable unless the whole list is sound.'''
    try:
        async with session.get(
            f'{settings.api_url}/minecraft/bot/links',
            headers={'Authorization': f'Bearer {settings.token}', 'Accept': 'application/json'},
            allow_redirects=False,  # The token goes to the configured address only.
        ) as response:
            if response.status == 401:
                raise LinksUnavailable(
                    'token',
                    'HungerNet refused the token; it may have been replaced. Copy a new one from HungerNet: '
                    'Admin > Minecraft > Connect the Discord bot, put it into server.yaml, and restart the bot.',
                )
            if response.status != 200:
                raise LinksUnavailable('unavailable', f'HungerNet answered with HTTP {response.status}.')
            try:
                data = await response.json(content_type=None)
            except ValueError as exc:
                raise LinksUnavailable('answer', 'HungerNet sent an answer the bot cannot read.') from exc
    except asyncio.TimeoutError as exc:
        raise LinksUnavailable('unavailable', 'HungerNet did not answer in time.') from exc
    except (aiohttp.ClientError, OSError) as exc:
        raise LinksUnavailable('unavailable', f'HungerNet could not be reached ({type(exc).__name__}).') from exc

    discord_ids = data.get('discord_ids') if isinstance(data, dict) else None
    if not isinstance(discord_ids, list) or not all(
        isinstance(value, str) and _DISCORD_ID_PATTERN.fullmatch(value) for value in discord_ids
    ):
        raise LinksUnavailable('answer', 'HungerNet sent an answer the bot cannot read.')
    return frozenset(int(value) for value in discord_ids)


# Roles

def manageProblem(guild, role):
    '''Why the bot cannot give or take this role, in words for a Discord admin; None when it can.'''
    if role.id == guild.id:
        return Problem('everyone', 'Every member already has @everyone. Choose another role.')
    if role.managed:
        return Problem(
            'managed',
            'Discord manages this role itself (for a bot, an integration or boosting), so nobody can give it. '
            'Create a normal role instead.',
        )
    me = guild.me
    if not me.guild_permissions.manage_roles:
        return Problem(
            'permission',
            'The bot needs the Manage Roles permission. Turn it on for the bot’s role in '
            'Server Settings → Roles.',
        )
    if guild.owner_id != me.id and role >= me.top_role:
        return Problem(
            'position',
            f'The bot can only give roles below its own highest role, {me.top_role.name}. In Server Settings → Roles, '
            'drag that one above this role.',
        )
    return None


def staffProblem(guild, role, permissions=None):
    '''Why this role is not safe to give to everyone who links an account; None when it is.'''
    # Discord copies @everyone's permissions into new roles; what everyone can do already is no risk.
    allowed = [
        name.replace('_', ' ')
        for name in STAFF_PERMISSIONS
        if getattr(role.permissions, name, False) and not getattr(guild.default_role.permissions, name, False)
    ]
    if allowed:
        return Problem(
            'staff',
            f'This role has staff permissions ({", ".join(allowed)}), and any player can link an account. '
            'Turn them off for the role, or choose another one.',
        )
    nodes = sorted(
        node for node in getattr(permissions, 'roles', {}).get(str(role.id), ())
        if node.split('.')[-1] not in PUBLIC_BOT_COMMANDS
    )
    if nodes:
        return Problem(
            'staff',
            f'The bot’s permissions.yaml gives this role `{"`, `".join(nodes)}`, and any player can link an account. '
            'Remove that there, or choose another role.',
        )
    return None


@dataclass
class SyncResult:
    given: int = 0
    taken: int = 0
    present: int = 0  # Linked members of this Discord server.
    kept: int = 0  # Members who still have a role the bot could not take back.
    problem: Problem = None


class _Stop(Exception):
    '''Ends one sync early; the next one carries on.'''

    def __init__(self, problem=None):
        super().__init__()
        self.problem = problem


class LinkedRoles:
    '''Keeps the linked-player role up to date in every Discord server that chose one.'''

    def __init__(self, bot):
        self.bot = bot
        self.database = bot.database
        self.servers = [server for server in bot.settings.servers if getattr(server, 'hungernet', None) is not None]
        self.clock = time.monotonic
        self._session = None
        self._loop_task = None
        self._tasks = set()
        self._locks = {}
        self._problems = {}
        self._mass_removals = {}

    def start(self):
        self._loop_task = asyncio.create_task(self._run(), name='linked-roles')

    async def close(self):
        tasks = [task for task in (self._loop_task, *self._tasks) if task is not None]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._session is not None:
            await self._session.close()

    async def _run(self):
        await self.bot.wait_until_ready()
        while True:
            for server in self.servers:
                try:
                    await self.syncServer(server)
                except Exception:
                    logger.exception('Could not update the linked player role of %s.', server.name)
            await asyncio.sleep(SYNC_SECONDS)

    # Commands

    async def checkRole(self, server, guild, role):
        '''Why this role cannot be the linked-player role of `server`; None when it can.'''
        problem = manageProblem(guild, role) or staffProblem(guild, role, getattr(self.bot, 'permissions', None))
        if problem is not None:
            return problem
        for other in self.servers:
            if other.bot_id != server.bot_id and await self.database.getServerLinkedRole(guild.id, other.bot_id) == role.id:
                return Problem('used', f'This is already the linked player role of {other.display_name or other.name}.')
        return None

    async def setRole(self, server, guild, role):
        '''Saves the role and returns the running task that gives it out, with a SyncResult.'''
        await self.database.setServerLinkedRole(guild.id, server.bot_id, role.id)
        self._forget(guild.id, server.bot_id)
        return self._background(self._fetchAndSync(server, guild))

    async def clearRole(self, server, guild):
        '''Stops giving the role and returns the running task that takes it back, with a SyncResult.'''
        await self.database.clearServerLinkedRole(guild.id, server.bot_id)
        self._forget(guild.id, server.bot_id)
        return self._background(self.syncGuild(server, guild, None))

    def _background(self, coroutine):
        task = asyncio.create_task(coroutine)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    def _forget(self, guild_id, bot_id):
        self._problems.pop((bot_id, guild_id), None)
        self._mass_removals.pop((bot_id, guild_id), None)

    # Syncing

    def _note(self, key, where, problem):
        '''Logs a problem when it starts, changes or ends, not on every sync.'''
        previous = self._problems.get(key)
        if problem is None:
            if self._problems.pop(key, None) is not None:
                logger.info('Linked player role of %s: working again.', where)
        elif problem.kind != previous:
            self._problems[key] = problem.kind
            logger.warning('Linked player role of %s: %s', where, problem.text)

    async def _links(self, server):
        '''The linked Discord users and None, or None and the problem.'''
        if self._session is None:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS),
                headers={'User-Agent': 'HungerNetBot (+https://github.com/HungerNet/Bot)'},
            )
        try:
            links, problem = await fetchLinks(self._session, server.hungernet), None
        except LinksUnavailable as exc:
            links, problem = None, exc.problem
        self._note(server.bot_id, server.name, problem)
        return links, problem

    async def syncServer(self, server):
        '''Updates every Discord server that uses `server`, or still has roles to take back.'''
        guild_ids = await self.database.listLinkedRoleGuilds(server.bot_id)
        guilds = [guild for guild in map(self.bot.get_guild, guild_ids) if guild is not None]
        if not guilds:
            return
        links, _ = await self._links(server)
        for guild in guilds:
            await self.syncGuild(server, guild, links)

    async def _fetchAndSync(self, server, guild):
        links, problem = await self._links(server)
        result = await self.syncGuild(server, guild, links)
        result.problem = result.problem or problem
        return result

    async def syncGuild(self, server, guild, links):
        '''Gives and takes the role in one Discord server. Without `links`, only takes back earlier roles.'''
        result = SyncResult()
        async with self._locks.setdefault((server.bot_id, guild.id), asyncio.Lock()):
            try:
                await self._sync(server, guild, links, result)
            except _Stop as stop:
                result.problem = stop.problem or result.problem
            except (discord.DiscordException, asyncio.TimeoutError, aiohttp.ClientError, OSError) as exc:
                details = str(exc) or type(exc).__name__
                result.problem = Problem('discord', f'Discord did not carry out a request: {details}')
            except Exception:
                logger.exception('Could not update the linked player role of %s.', server.name)
                result.problem = Problem('error', 'An unexpected error happened; the bot’s log has the details.')
        self._note((server.bot_id, guild.id), f'{server.name} in Discord server {guild.id}', result.problem)
        return result

    async def _sync(self, server, guild, links, result):
        if guild.unavailable or guild.me is None:
            raise _Stop(Problem('unavailable', 'Discord says this server is unavailable right now.'))
        role_id = await self.database.getServerLinkedRole(guild.id, server.bot_id)
        grants = {}
        for grant in await self.database.listLinkedRoleGrants(guild.id, server.bot_id):
            grants.setdefault(grant['role_id'], set()).add(grant['user_id'])

        for old_role_id in grants.keys() - {role_id}:
            try:
                await self._takeBack(server, guild, old_role_id, grants[old_role_id], CLEAR_REASON, result)
            except _Stop as stop:
                result.problem = stop.problem  # Tried again next time; the current role still works.

        if role_id is None or links is None:
            return
        role = guild.get_role(role_id)
        if role is None:
            raise _Stop(Problem(
                'deleted', f'The role was deleted. Choose another with /{server.name} linked-role set, or clear it.',
            ))
        problem = manageProblem(guild, role)
        if problem is not None:
            raise _Stop(problem)

        granted = grants.get(role_id, set())
        unlinked = granted - links
        if self._holdMassRemoval(server, guild, unlinked, granted):
            result.problem = Problem(
                'mass-removal',
                f'HungerNet no longer lists {len(unlinked)} of the {len(granted)} members with this role. They keep it '
                'for up to an hour, in case that is a mistake.',
            )
            unlinked = set()
        await self._takeBack(server, guild, role_id, unlinked, TAKE_REASON, result)

        problem = staffProblem(guild, role, getattr(self.bot, 'permissions', None))
        if problem is not None:
            raise _Stop(problem)
        await self._give(server, guild, role, links, granted & links, result)

    def _holdMassRemoval(self, server, guild, unlinked, granted):
        key = (server.bot_id, guild.id)
        if len(unlinked) <= MASS_REMOVAL_MINIMUM or len(unlinked) * 2 <= len(granted):
            self._mass_removals.pop(key, None)
            return False
        since = self._mass_removals.setdefault(key, self.clock())
        return self.clock() - since < MASS_REMOVAL_HOLD_SECONDS

    async def _findMembers(self, guild, user_ids):
        '''Those of `user_ids` Discord returned. Someone missing may have left, or the connection dropped.'''
        # Asking for people by ID works without the privileged members intent.
        user_ids = sorted(user_ids)
        members = {}
        for start in range(0, len(user_ids), QUERY_SIZE):
            found = await guild.query_members(
                user_ids=user_ids[start:start + QUERY_SIZE], limit=QUERY_SIZE, cache=False,
            )
            members.update((member.id, member) for member in found)
        return members

    async def _recheck(self, guild, user_ids):
        '''Asks for missing members one by one, which gives a definite answer: a member, or None for left.'''
        answers = {}
        for user_id in sorted(user_ids)[:MAX_ABSENCE_CHECKS]:
            try:
                answers[user_id] = await guild.fetch_member(user_id)
            except discord.NotFound:
                answers[user_id] = None
        return answers

    async def _takeBack(self, server, guild, role_id, user_ids, reason, result):
        if not user_ids:
            return
        role = guild.get_role(role_id)
        if role is None:  # Deleted, so nobody has it any more.
            await self.database.forgetLinkedRole(guild.id, server.bot_id, role_id)
            return
        problem = manageProblem(guild, role)
        if problem is not None:
            result.kept += len(user_ids)
            raise _Stop(problem)

        members = await self._findMembers(guild, user_ids)
        members.update(await self._recheck(guild, user_ids - members.keys()))
        remaining = set(user_ids)
        refusals = 0
        try:
            for user_id, member in members.items():
                if member is not None and member.get_role(role_id) is not None:
                    try:
                        await member.remove_roles(role, reason=reason)
                        result.taken += 1
                    except discord.NotFound:
                        pass  # Left in the meantime.
                    except discord.Forbidden as exc:
                        refusals += 1
                        if refusals >= MAX_REFUSALS:
                            raise _Stop(Problem('forbidden', f'Discord does not let the bot take this role: {exc.text}')) from exc
                        continue
                    refusals = 0
                await self.database.removeLinkedRoleGrant(guild.id, server.bot_id, role_id, user_id)
                remaining.discard(user_id)
        finally:
            result.kept += len(remaining)

    async def _give(self, server, guild, role, links, granted, result):
        members = await self._findMembers(guild, links)
        # The role is gone for members who left. Forget it, or one given by hand after they
        # come back would look like the bot's.
        for user_id, member in (await self._recheck(guild, granted - members.keys())).items():
            if member is None:
                await self.database.removeLinkedRoleGrant(guild.id, server.bot_id, role.id, user_id)
            else:
                members[user_id] = member
        result.present = len(members)

        refusals = 0
        for user_id, member in members.items():
            if member.get_role(role.id) is not None:
                continue
            if await self.database.getServerLinkedRole(guild.id, server.bot_id) != role.id:
                raise _Stop()  # Changed or cleared while this was running.
            # Recorded first: a role without a record would never be taken back.
            await self.database.addLinkedRoleGrant(guild.id, server.bot_id, role.id, user_id)
            try:
                await member.add_roles(role, reason=GIVE_REASON)
                result.given += 1
                refusals = 0
            except (discord.NotFound, discord.Forbidden) as exc:
                await self.database.removeLinkedRoleGrant(guild.id, server.bot_id, role.id, user_id)
                if isinstance(exc, discord.Forbidden):
                    refusals += 1
                    if refusals >= MAX_REFUSALS:
                        raise _Stop(Problem('forbidden', f'Discord does not let the bot give this role: {exc.text}')) from exc
