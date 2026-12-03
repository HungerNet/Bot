import asyncio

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
        assert first.staff_role_id is None
        assert first.notification_channel_id is None
        assert first.owner_user_id is None
        assert second.staff_role_id is None

        await database.setGuildSetting(10, 'staff_role_id', 100)
        await database.setGuildSetting(10, 'notification_channel_id', 200)
        await database.setGuildSetting(10, 'owner_user_id', 300)
        configured = await database.getGuildSettings(10)
        assert configured.staff_role_id == 100
        assert configured.notification_channel_id == 200
        assert configured.owner_user_id == 300
        assert (await database.getGuildSettings(20)).staff_role_id is None
        assert [settings.guild_id for settings in await database.listGuildSettings()] == [10]

        await database.setGuildSetting(10, 'notification_channel_id', None)
        assert await database.listGuildSettings() == []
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
