import aiosqlite
from dataclasses import dataclass
from pathlib import Path


EVENT_CATEGORIES = ('issues', 'pulls', 'reviews', 'pushes', 'releases', 'ci')
RELEASE_CHANNELS = ('dev', 'alpha', 'beta', 'stable')

_SCHEMA = '''
CREATE TABLE IF NOT EXISTS guilds (
    guild_id INTEGER PRIMARY KEY,
    default_channel_id INTEGER
);

CREATE TABLE IF NOT EXISTS guild_server_oxide_channels (
    guild_id INTEGER NOT NULL,
    bot_id TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, bot_id)
);

CREATE TABLE IF NOT EXISTS guild_server_faf_channels (
    guild_id INTEGER NOT NULL,
    bot_id TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, bot_id)
);

-- The world is asked from HungerNet since 1.0-alpha.41.
DROP TABLE IF EXISTS faf_worlds;

CREATE TABLE IF NOT EXISTS feast_and_famine (
    bot_id TEXT PRIMARY KEY,
    last INTEGER NOT NULL,
    installed INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS guild_server_linked_roles (
    guild_id INTEGER NOT NULL,
    bot_id TEXT NOT NULL,
    role_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, bot_id)
);

CREATE TABLE IF NOT EXISTS linked_role_grants (
    guild_id INTEGER NOT NULL,
    bot_id TEXT NOT NULL,
    role_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, bot_id, role_id, user_id)
);

CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id INTEGER PRIMARY KEY,
    notification_channel_id INTEGER,
    owner_user_id INTEGER
);

CREATE TABLE IF NOT EXISTS linked_repos (
    guild_id INTEGER NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    channel_id INTEGER,
    PRIMARY KEY (guild_id, owner, name)
);

CREATE INDEX IF NOT EXISTS linked_repos_by_repository
    ON linked_repos (owner, name);

CREATE TABLE IF NOT EXISTS channel_routes (
    guild_id INTEGER NOT NULL,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    event_type TEXT NOT NULL,
    channel_id INTEGER NOT NULL,
    PRIMARY KEY (guild_id, owner, name, event_type)
);

CREATE TABLE IF NOT EXISTS guild_github_categories (
    guild_id INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    enabled INTEGER NOT NULL,
    PRIMARY KEY (guild_id, event_type)
);

CREATE TABLE IF NOT EXISTS guild_github_release_channels (
    guild_id INTEGER NOT NULL,
    release_channel TEXT NOT NULL,
    PRIMARY KEY (guild_id, release_channel)
);
'''


@dataclass
class LinkedRepo:
    guild_id: int
    owner: str
    name: str
    channel_id: int

    @property
    def fullName(self):
        return f'{self.owner}/{self.name}'


@dataclass
class GuildSettings:
    guild_id: int
    notification_channel_id: int = None
    owner_user_id: int = None


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.connection = None

    async def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = await aiosqlite.connect(self.path)
        self.connection.row_factory = aiosqlite.Row
        await self.connection.executescript(_SCHEMA)
        await self.connection.commit()

    async def close(self):
        if self.connection is not None:
            await self.connection.close()
            self.connection = None

    def _conn(self):
        if self.connection is None:
            raise RuntimeError('Database.connect() must be called first.')
        return self.connection

    async def linkRepo(self, guild_id, owner, name, channel_id=None):
        connection = self._conn()
        await connection.execute(
            '''
            INSERT INTO guilds (guild_id, default_channel_id)
            VALUES (?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                default_channel_id = COALESCE(excluded.default_channel_id, guilds.default_channel_id)
            ''',
            (guild_id, channel_id),
        )
        await connection.execute(
            '''
            INSERT INTO linked_repos (guild_id, owner, name, channel_id)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(guild_id, owner, name) DO UPDATE SET
                channel_id = COALESCE(excluded.channel_id, linked_repos.channel_id)
            ''',
            (guild_id, owner.lower(), name.lower(), channel_id),
        )
        await connection.commit()

    async def unlinkRepo(self, guild_id, owner, name):
        connection = self._conn()
        cursor = await connection.execute(
            'DELETE FROM linked_repos WHERE guild_id = ? AND owner = ? AND name = ?',
            (guild_id, owner.lower(), name.lower()),
        )
        await connection.execute(
            'DELETE FROM channel_routes WHERE guild_id = ? AND owner = ? AND name = ?',
            (guild_id, owner.lower(), name.lower()),
        )
        await connection.commit()
        return cursor.rowcount > 0

    async def listRepos(self, guild_id):
        async with self._conn().execute(
            'SELECT guild_id, owner, name, channel_id FROM linked_repos '
            'WHERE guild_id = ? ORDER BY owner, name',
            (guild_id,),
        ) as cursor:
            rows = await cursor.fetchall()
        return [LinkedRepo(**dict(row)) for row in rows]

    async def findRepoLinks(self, owner, name):
        async with self._conn().execute(
            'SELECT guild_id, owner, name, channel_id FROM linked_repos '
            'WHERE owner = ? AND name = ?',
            (owner.lower(), name.lower()),
        ) as cursor:
            rows = await cursor.fetchall()
        return [LinkedRepo(**dict(row)) for row in rows]

    async def getGuildSettings(self, guild_id):
        async with self._conn().execute(
            'SELECT guild_id, notification_channel_id, owner_user_id '
            'FROM guild_settings WHERE guild_id = ?',
            (guild_id,),
        ) as cursor:
            row = await cursor.fetchone()
        return GuildSettings(**dict(row)) if row else GuildSettings(guild_id)

    async def listGuildSettings(self):
        async with self._conn().execute(
            'SELECT guild_id, notification_channel_id, owner_user_id '
            'FROM guild_settings '
            'WHERE notification_channel_id IS NOT NULL'
        ) as cursor:
            rows = await cursor.fetchall()
        return [GuildSettings(**dict(row)) for row in rows]

    async def setGuildSetting(self, guild_id, setting, value):
        columns = {
            'notification_channel_id': 'notification_channel_id',
            'owner_user_id': 'owner_user_id',
        }
        column = columns.get(setting)
        if column is None:
            raise ValueError(f'Unknown guild setting: {setting}')
        await self._conn().execute(
            f'INSERT INTO guild_settings (guild_id, {column}) VALUES (?, ?) '
            f'ON CONFLICT(guild_id) DO UPDATE SET {column} = excluded.{column}',
            (guild_id, value),
        )
        await self._conn().commit()

    async def setServerOxideChannel(self, guild_id, bot_id, channel_id):
        await self._conn().execute(
            'INSERT INTO guild_server_oxide_channels (guild_id, bot_id, channel_id) '
            'VALUES (?, ?, ?) '
            'ON CONFLICT(guild_id, bot_id) DO UPDATE SET channel_id = excluded.channel_id',
            (guild_id, bot_id.lower(), channel_id),
        )
        await self._conn().commit()

    async def clearServerOxideChannel(self, guild_id, bot_id):
        await self._conn().execute(
            'DELETE FROM guild_server_oxide_channels WHERE guild_id = ? AND bot_id = ?',
            (guild_id, bot_id.lower()),
        )
        await self._conn().commit()

    async def getServerOxideChannel(self, guild_id, bot_id):
        async with self._conn().execute(
            'SELECT channel_id FROM guild_server_oxide_channels WHERE guild_id = ? AND bot_id = ?',
            (guild_id, bot_id.lower()),
        ) as cursor:
            row = await cursor.fetchone()
        return row['channel_id'] if row else None

    async def listServerOxideChannels(self, bot_id):
        async with self._conn().execute(
            'SELECT guild_id, channel_id FROM guild_server_oxide_channels WHERE bot_id = ?',
            (bot_id.lower(),),
        ) as cursor:
            return [dict(row) for row in await cursor.fetchall()]

    async def setServerFafChannel(self, guild_id, bot_id, channel_id):
        await self._conn().execute(
            'INSERT INTO guild_server_faf_channels (guild_id, bot_id, channel_id) '
            'VALUES (?, ?, ?) '
            'ON CONFLICT(guild_id, bot_id) DO UPDATE SET channel_id = excluded.channel_id',
            (guild_id, bot_id.lower(), channel_id),
        )
        await self._conn().commit()

    async def clearServerFafChannel(self, guild_id, bot_id):
        await self._conn().execute(
            'DELETE FROM guild_server_faf_channels WHERE guild_id = ? AND bot_id = ?',
            (guild_id, bot_id.lower()),
        )
        await self._conn().commit()

    async def getServerFafChannel(self, guild_id, bot_id):
        async with self._conn().execute(
            'SELECT channel_id FROM guild_server_faf_channels WHERE guild_id = ? AND bot_id = ?',
            (guild_id, bot_id.lower()),
        ) as cursor:
            row = await cursor.fetchone()
        return row['channel_id'] if row else None

    async def listServerFafChannels(self, bot_id):
        async with self._conn().execute(
            'SELECT guild_id, channel_id FROM guild_server_faf_channels WHERE bot_id = ?',
            (bot_id.lower(),),
        ) as cursor:
            return [dict(row) for row in await cursor.fetchall()]

    async def setFeastAndFamine(self, bot_id, last, installed):
        '''Remembers the last news of a server that was handled, and whether it runs Feast and Famine.'''
        await self._conn().execute(
            'INSERT INTO feast_and_famine (bot_id, last, installed) VALUES (?, ?, ?) '
            'ON CONFLICT(bot_id) DO UPDATE SET last = excluded.last, installed = excluded.installed',
            (bot_id.lower(), last, installed),
        )
        await self._conn().commit()

    async def getFeastAndFamine(self, bot_id):
        async with self._conn().execute(
            'SELECT last, installed FROM feast_and_famine WHERE bot_id = ?', (bot_id.lower(),),
        ) as cursor:
            row = await cursor.fetchone()
        return {'last': row['last'], 'installed': bool(row['installed'])} if row else None

    async def setServerLinkedRole(self, guild_id, bot_id, role_id):
        await self._conn().execute(
            'INSERT INTO guild_server_linked_roles (guild_id, bot_id, role_id) '
            'VALUES (?, ?, ?) '
            'ON CONFLICT(guild_id, bot_id) DO UPDATE SET role_id = excluded.role_id',
            (guild_id, bot_id.lower(), role_id),
        )
        await self._conn().commit()

    async def clearServerLinkedRole(self, guild_id, bot_id):
        await self._conn().execute(
            'DELETE FROM guild_server_linked_roles WHERE guild_id = ? AND bot_id = ?',
            (guild_id, bot_id.lower()),
        )
        await self._conn().commit()

    async def getServerLinkedRole(self, guild_id, bot_id):
        async with self._conn().execute(
            'SELECT role_id FROM guild_server_linked_roles WHERE guild_id = ? AND bot_id = ?',
            (guild_id, bot_id.lower()),
        ) as cursor:
            row = await cursor.fetchone()
        return row['role_id'] if row else None

    async def listLinkedRoleGuilds(self, bot_id):
        '''Guilds with a linked-player role, or where the bot still has to take one back.'''
        async with self._conn().execute(
            'SELECT guild_id FROM guild_server_linked_roles WHERE bot_id = ? '
            'UNION SELECT guild_id FROM linked_role_grants WHERE bot_id = ? ORDER BY guild_id',
            (bot_id.lower(), bot_id.lower()),
        ) as cursor:
            return [row['guild_id'] for row in await cursor.fetchall()]

    async def addLinkedRoleGrant(self, guild_id, bot_id, role_id, user_id):
        await self._conn().execute(
            'INSERT INTO linked_role_grants (guild_id, bot_id, role_id, user_id) '
            'VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING',
            (guild_id, bot_id.lower(), role_id, user_id),
        )
        await self._conn().commit()

    async def removeLinkedRoleGrant(self, guild_id, bot_id, role_id, user_id):
        await self._conn().execute(
            'DELETE FROM linked_role_grants WHERE guild_id = ? AND bot_id = ? AND role_id = ? AND user_id = ?',
            (guild_id, bot_id.lower(), role_id, user_id),
        )
        await self._conn().commit()

    async def forgetLinkedRole(self, guild_id, bot_id, role_id):
        await self._conn().execute(
            'DELETE FROM linked_role_grants WHERE guild_id = ? AND bot_id = ? AND role_id = ?',
            (guild_id, bot_id.lower(), role_id),
        )
        await self._conn().commit()

    async def listLinkedRoleGrants(self, guild_id, bot_id):
        async with self._conn().execute(
            'SELECT role_id, user_id FROM linked_role_grants WHERE guild_id = ? AND bot_id = ?',
            (guild_id, bot_id.lower()),
        ) as cursor:
            return [dict(row) for row in await cursor.fetchall()]

    async def setChannelRoute(self, guild_id, owner, name, event_type, channel_id):
        if event_type not in EVENT_CATEGORIES:
            raise ValueError(f'Unknown GitHub event category: {event_type}')
        connection = self._conn()
        await connection.execute(
            '''
            INSERT INTO linked_repos (guild_id, owner, name)
            VALUES (?, ?, ?)
            ON CONFLICT(guild_id, owner, name) DO NOTHING
            ''',
            (guild_id, owner.lower(), name.lower()),
        )
        await connection.execute(
            '''
            INSERT INTO channel_routes (guild_id, owner, name, event_type, channel_id)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, owner, name, event_type) DO UPDATE SET
                channel_id = excluded.channel_id
            ''',
            (guild_id, owner.lower(), name.lower(), event_type, channel_id),
        )
        await connection.commit()

    async def setGuildCategoryEnabled(self, guild_id, event_type, enabled):
        if event_type not in EVENT_CATEGORIES:
            raise ValueError(f'Unknown GitHub event category: {event_type}')
        await self._conn().execute(
            '''
            INSERT INTO guild_github_categories (guild_id, event_type, enabled)
            VALUES (?, ?, ?)
            ON CONFLICT(guild_id, event_type) DO UPDATE SET
                enabled = excluded.enabled
            ''',
            (guild_id, event_type, int(enabled)),
        )
        await self._conn().commit()

    async def isGuildCategoryEnabled(self, guild_id, event_type):
        if event_type not in EVENT_CATEGORIES:
            raise ValueError(f'Unknown GitHub event category: {event_type}')
        async with self._conn().execute(
            'SELECT enabled FROM guild_github_categories WHERE guild_id = ? AND event_type = ?',
            (guild_id, event_type),
        ) as cursor:
            row = await cursor.fetchone()
        return bool(row['enabled']) if row is not None else True

    async def setGuildReleaseChannels(self, guild_id, channels):
        channels = set(channels)
        if not channels or not channels <= set(RELEASE_CHANNELS):
            raise ValueError(f'Release channels must be selected from {RELEASE_CHANNELS}.')
        connection = self._conn()
        await connection.execute(
            'DELETE FROM guild_github_release_channels WHERE guild_id = ?',
            (guild_id,),
        )
        await connection.executemany(
            'INSERT INTO guild_github_release_channels (guild_id, release_channel) VALUES (?, ?)',
            [(guild_id, channel) for channel in RELEASE_CHANNELS if channel in channels],
        )
        await connection.commit()

    async def getGuildReleaseChannels(self, guild_id):
        async with self._conn().execute(
            'SELECT release_channel FROM guild_github_release_channels WHERE guild_id = ?',
            (guild_id,),
        ) as cursor:
            rows = await cursor.fetchall()
        if not rows:
            return {'stable'}
        return {row['release_channel'] for row in rows}

    async def resolveTargetChannel(self, link, event_type):
        async with self._conn().execute(
            '''
            SELECT event_type, channel_id FROM channel_routes
            WHERE guild_id = ? AND owner = ? AND name = ?
            ''',
            (link.guild_id, link.owner, link.name),
        ) as cursor:
            routes = {row['event_type']: row['channel_id'] for row in await cursor.fetchall()}
        if event_type in routes:
            return routes[event_type]
        if link.channel_id is not None:
            return link.channel_id
        if routes:
            # Only some categories were routed; the guild default may belong to another repository.
            return None
        async with self._conn().execute(
            'SELECT default_channel_id FROM guilds WHERE guild_id = ?',
            (link.guild_id,),
        ) as cursor:
            guild = await cursor.fetchone()
        return guild['default_channel_id'] if guild else None
