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
