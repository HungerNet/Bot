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

CREATE TABLE IF NOT EXISTS guild_settings (
    guild_id INTEGER PRIMARY KEY,
    staff_role_id INTEGER,
    notification_channel_id INTEGER,
    oxide_channel_id INTEGER,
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
    staff_role_id: int = None
    notification_channel_id: int = None
    oxide_channel_id: int = None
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
        async with self.connection.execute('PRAGMA table_info(guild_settings)') as cursor:
            columns = {row['name'] for row in await cursor.fetchall()}
        if 'oxide_channel_id' not in columns:
            await self.connection.execute(
                'ALTER TABLE guild_settings ADD COLUMN oxide_channel_id INTEGER'
            )
            await self.connection.execute(
                'UPDATE guild_settings SET oxide_channel_id = notification_channel_id '
                'WHERE notification_channel_id IS NOT NULL'
            )
        await self.connection.commit()

    async def close(self):
        if self.connection is not None:
            await self.connection.close()
            self.connection = None

    def _conn(self):
        if self.connection is None:
            raise RuntimeError('Database.connect() must be called first.')
        return self.connection

    async def linkRepo(self, guildId, owner, name, channelId=None):
        connection = self._conn()
        await connection.execute(
            '''
            INSERT INTO guilds (guild_id, default_channel_id)
            VALUES (?, ?)
            ON CONFLICT(guild_id) DO UPDATE SET
                default_channel_id = COALESCE(excluded.default_channel_id, guilds.default_channel_id)
            ''',
            (guildId, channelId),
        )
        await connection.execute(
            '''
            INSERT INTO linked_repos (guild_id, owner, name, channel_id)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(guild_id, owner, name) DO UPDATE SET
                channel_id = COALESCE(excluded.channel_id, linked_repos.channel_id)
            ''',
            (guildId, owner.lower(), name.lower(), channelId),
        )
        await connection.commit()

    async def unlinkRepo(self, guildId, owner, name):
        connection = self._conn()
        cursor = await connection.execute(
            'DELETE FROM linked_repos WHERE guild_id = ? AND owner = ? AND name = ?',
            (guildId, owner.lower(), name.lower()),
        )
        await connection.execute(
            'DELETE FROM channel_routes WHERE guild_id = ? AND owner = ? AND name = ?',
            (guildId, owner.lower(), name.lower()),
        )
        await connection.commit()
        return cursor.rowcount > 0

    async def listRepos(self, guildId):
        async with self._conn().execute(
            'SELECT guild_id, owner, name, channel_id FROM linked_repos '
            'WHERE guild_id = ? ORDER BY owner, name',
            (guildId,),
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

    async def getGuildSettings(self, guildId):
        async with self._conn().execute(
            'SELECT guild_id, staff_role_id, notification_channel_id, oxide_channel_id, owner_user_id '
            'FROM guild_settings WHERE guild_id = ?',
            (guildId,),
        ) as cursor:
            row = await cursor.fetchone()
        return GuildSettings(**dict(row)) if row else GuildSettings(guildId)

    async def listGuildSettings(self):
        async with self._conn().execute(
            'SELECT guild_id, staff_role_id, notification_channel_id, oxide_channel_id, owner_user_id '
            'FROM guild_settings '
            'WHERE notification_channel_id IS NOT NULL OR oxide_channel_id IS NOT NULL'
        ) as cursor:
            rows = await cursor.fetchall()
        return [GuildSettings(**dict(row)) for row in rows]

    async def setGuildSetting(self, guildId, setting, value):
        columns = {
            'staff_role_id': 'staff_role_id',
            'notification_channel_id': 'notification_channel_id',
            'oxide_channel_id': 'oxide_channel_id',
            'owner_user_id': 'owner_user_id',
        }
        column = columns.get(setting)
        if column is None:
            raise ValueError(f'Unknown guild setting: {setting}')
        await self._conn().execute(
            f'INSERT INTO guild_settings (guild_id, {column}) VALUES (?, ?) '
            f'ON CONFLICT(guild_id) DO UPDATE SET {column} = excluded.{column}',
            (guildId, value),
        )
        await self._conn().commit()

    async def setChannelRoute(self, guildId, owner, name, eventType, channelId):
        if eventType not in EVENT_CATEGORIES:
            raise ValueError(f'Unknown GitHub event category: {eventType}')
        connection = self._conn()
        await connection.execute(
            '''
            INSERT INTO linked_repos (guild_id, owner, name)
            VALUES (?, ?, ?)
            ON CONFLICT(guild_id, owner, name) DO NOTHING
            ''',
            (guildId, owner.lower(), name.lower()),
        )
        await connection.execute(
            '''
            INSERT INTO channel_routes (guild_id, owner, name, event_type, channel_id)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(guild_id, owner, name, event_type) DO UPDATE SET
                channel_id = excluded.channel_id
            ''',
            (guildId, owner.lower(), name.lower(), eventType, channelId),
        )
        await connection.commit()

    async def setGuildCategoryEnabled(self, guildId, eventType, enabled):
        if eventType not in EVENT_CATEGORIES:
            raise ValueError(f'Unknown GitHub event category: {eventType}')
        await self._conn().execute(
            '''
            INSERT INTO guild_github_categories (guild_id, event_type, enabled)
            VALUES (?, ?, ?)
            ON CONFLICT(guild_id, event_type) DO UPDATE SET
                enabled = excluded.enabled
            ''',
            (guildId, eventType, int(enabled)),
        )
        await self._conn().commit()

    async def isGuildCategoryEnabled(self, guildId, eventType):
        if eventType not in EVENT_CATEGORIES:
            raise ValueError(f'Unknown GitHub event category: {eventType}')
        async with self._conn().execute(
            'SELECT enabled FROM guild_github_categories WHERE guild_id = ? AND event_type = ?',
            (guildId, eventType),
        ) as cursor:
            row = await cursor.fetchone()
        return bool(row['enabled']) if row is not None else True

    async def setGuildReleaseChannels(self, guildId, channels):
        channels = set(channels)
        if not channels or not channels <= set(RELEASE_CHANNELS):
            raise ValueError(f'Release channels must be selected from {RELEASE_CHANNELS}.')
        connection = self._conn()
        await connection.execute(
            'DELETE FROM guild_github_release_channels WHERE guild_id = ?',
            (guildId,),
        )
        await connection.executemany(
            'INSERT INTO guild_github_release_channels (guild_id, release_channel) VALUES (?, ?)',
            [(guildId, channel) for channel in RELEASE_CHANNELS if channel in channels],
        )
        await connection.commit()

    async def getGuildReleaseChannels(self, guildId):
        async with self._conn().execute(
            'SELECT release_channel FROM guild_github_release_channels WHERE guild_id = ?',
            (guildId,),
        ) as cursor:
            rows = await cursor.fetchall()
        if not rows:
            return {'stable'}
        return {row['release_channel'] for row in rows}

    async def resolveTargetChannel(self, link, eventType):
        async with self._conn().execute(
            '''
            SELECT channel_id FROM channel_routes
            WHERE guild_id = ? AND owner = ? AND name = ? AND event_type = ?
            ''',
            (link.guild_id, link.owner, link.name, eventType),
        ) as cursor:
            route = await cursor.fetchone()
        if route is not None:
            return route['channel_id']
        if link.channel_id is not None:
            return link.channel_id
        async with self._conn().execute(
            'SELECT default_channel_id FROM guilds WHERE guild_id = ?',
            (link.guild_id,),
        ) as cursor:
            guild = await cursor.fetchone()
        return guild['default_channel_id'] if guild else None
