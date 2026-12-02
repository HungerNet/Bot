import asyncio

from hungernetbot.database import Database


def test_fresh_database_stores_repo_links_and_routes(tmp_path):
    async def verify():
        database = Database(tmp_path / 'bot.sqlite3')
        await database.connect()
        await database.link_repo(10, 'Owner', 'Project', 20)

        links = await database.find_repo_links('owner', 'project')
        assert len(links) == 1
        assert links[0].full_name == 'owner/project'
        assert await database.resolve_target_channel(links[0], 'issues') == 20

        await database.set_channel_route(10, 'owner', 'project', 'issues', 30)
        assert await database.resolve_target_channel(links[0], 'issues') == 30
        assert await database.unlink_repo(10, 'owner', 'project') is True
        assert await database.list_repos(10) == []
        await database.close()

    asyncio.run(verify())


def test_guild_settings_are_isolated_and_optional(tmp_path):
    async def verify():
        database = Database(tmp_path / 'settings.sqlite3')
        await database.connect()

        first = await database.get_guild_settings(10)
        second = await database.get_guild_settings(20)
        assert first.staff_role_id is None
        assert first.notification_channel_id is None
        assert first.owner_user_id is None
        assert second.staff_role_id is None

        await database.set_guild_setting(10, 'staff_role_id', 100)
        await database.set_guild_setting(10, 'notification_channel_id', 200)
        await database.set_guild_setting(10, 'owner_user_id', 300)
        configured = await database.get_guild_settings(10)
        assert configured.staff_role_id == 100
        assert configured.notification_channel_id == 200
        assert configured.owner_user_id == 300
        assert (await database.get_guild_settings(20)).staff_role_id is None
        assert [settings.guild_id for settings in await database.list_guild_settings()] == [10]

        await database.set_guild_setting(10, 'notification_channel_id', None)
        assert await database.list_guild_settings() == []
        await database.close()

    asyncio.run(verify())
