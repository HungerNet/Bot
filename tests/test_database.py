import asyncio

import aiosqlite
import pytest

from hungernetbot.database import Database


def testFreshDatabaseStoresRepoLinksAndRoutes(tmp_path):
    async def verify():
        database = Database(tmp_path / 'bot.sqlite3')
        await database.connect()
        await database.linkRepo(10, 'Owner', 'Project', 20)

        repositories = await database.listRepos(10)
        assert len(repositories) == 1
        assert repositories[0].fullName == 'owner/project'
        assert repositories[0].channel_id == 20

        links = await database.findRepoLinks('owner', 'project')
        assert len(links) == 1
        assert links[0].fullName == 'owner/project'
        assert await database.resolveTargetChannel(links[0], 'issues') == 20

        await database.setChannelRoute(10, 'owner', 'project', 'issues', 30)
        assert await database.resolveTargetChannel(links[0], 'issues') == 30
        assert await database.unlinkRepo(10, 'owner', 'project') is True
        assert await database.listRepos(10) == []
        await database.close()

    asyncio.run(verify())


def testGuildSettingsAreIsolatedAndOptional(tmp_path):
    async def verify():
        database = Database(tmp_path / 'settings.sqlite3')
        await database.connect()

        first = await database.getGuildSettings(10)
        second = await database.getGuildSettings(20)
        assert first.notification_channel_id is None
        assert first.owner_user_id is None

        with pytest.raises(ValueError, match='Unknown guild setting'):
            await database.setGuildSetting(10, 'staff_role_id', 100)
        await database.setGuildSetting(10, 'notification_channel_id', 200)
        await database.setGuildSetting(10, 'owner_user_id', 300)
        configured = await database.getGuildSettings(10)
        assert configured.notification_channel_id == 200
        assert configured.owner_user_id == 300
        assert [settings.guild_id for settings in await database.listGuildSettings()] == [10]

        await database.setGuildSetting(10, 'notification_channel_id', None)
        assert await database.listGuildSettings() == []
        await database.close()

    asyncio.run(verify())


def testExistingNotificationChannelStillLoads(tmp_path):
    async def verify():
        path = tmp_path / 'legacy.sqlite3'
        connection = await aiosqlite.connect(path)
        await connection.execute(
            'CREATE TABLE guild_settings ('
            'guild_id INTEGER PRIMARY KEY, staff_role_id INTEGER, '
            'notification_channel_id INTEGER, owner_user_id INTEGER)'
        )
        await connection.execute(
            'INSERT INTO guild_settings VALUES (10, NULL, 200, NULL)'
        )
        await connection.commit()
        await connection.close()

        database = Database(path)
        await database.connect()
        settings = await database.getGuildSettings(10)
        assert settings.notification_channel_id == 200
        await database.close()

    asyncio.run(verify())


def testServerOxideChannelsAreStoredPerGuildAndServer(tmp_path):
    async def verify():
        database = Database(tmp_path / 'oxide.sqlite3')
        await database.connect()

        assert await database.getServerOxideChannel(10, 'smp') is None
        await database.setServerOxideChannel(10, 'smp', 200)
        await database.setServerOxideChannel(10, 'dev', 201)
        await database.setServerOxideChannel(20, 'smp', 202)

        assert await database.getServerOxideChannel(10, 'smp') == 200
        assert await database.getServerOxideChannel(10, 'dev') == 201
        assert await database.listServerOxideChannels('smp') == [
            {'guild_id': 10, 'channel_id': 200},
            {'guild_id': 20, 'channel_id': 202},
        ]

        await database.clearServerOxideChannel(10, 'smp')
        assert await database.getServerOxideChannel(10, 'smp') is None
        await database.close()

    asyncio.run(verify())


def testGithubCategoriesDefaultEnabledAndCanBeToggledPerGuild(tmp_path):
    async def verify():
        database = Database(tmp_path / 'categories.sqlite3')
        await database.connect()

        assert await database.isGuildCategoryEnabled(10, 'issues') is True
        assert await database.isGuildCategoryEnabled(20, 'issues') is True

        await database.setGuildCategoryEnabled(10, 'issues', False)
        assert await database.isGuildCategoryEnabled(10, 'issues') is False
        assert await database.isGuildCategoryEnabled(20, 'issues') is True

        await database.setGuildCategoryEnabled(10, 'issues', True)
        assert await database.isGuildCategoryEnabled(10, 'issues') is True
        await database.close()

    asyncio.run(verify())


def testReleaseChannelsDefaultToStableAndAreStoredPerGuild(tmp_path):
    async def verify():
        database = Database(tmp_path / 'release-channels.sqlite3')
        await database.connect()

        assert await database.getGuildReleaseChannels(10) == {'stable'}
        assert await database.getGuildReleaseChannels(20) == {'stable'}

        await database.setGuildReleaseChannels(10, {'alpha', 'stable'})
        assert await database.getGuildReleaseChannels(10) == {'alpha', 'stable'}
        assert await database.getGuildReleaseChannels(20) == {'stable'}
        await database.close()

    asyncio.run(verify())


def testRoutedRepositoryDoesNotUseAnotherRepositorysChannel(tmp_path):
    async def verify():
        database = Database(tmp_path / 'routes.sqlite3')
        await database.connect()
        await database.linkRepo(10, 'owner', 'first', 100)
        await database.setChannelRoute(10, 'owner', 'second', 'pulls', 200)

        second = (await database.findRepoLinks('owner', 'second'))[0]
        assert await database.resolveTargetChannel(second, 'pulls') == 200
        assert await database.resolveTargetChannel(second, 'pushes') is None

        await database.linkRepo(10, 'owner', 'second', 300)
        second = (await database.findRepoLinks('owner', 'second'))[0]
        assert await database.resolveTargetChannel(second, 'pulls') == 200
        assert await database.resolveTargetChannel(second, 'pushes') == 300
        await database.close()

    asyncio.run(verify())
