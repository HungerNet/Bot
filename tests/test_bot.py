import asyncio
from types import SimpleNamespace

from calagoapi.api.client import Client
from calagoapi.utils.exceptions import PanelConnectionError

import hungernetbot.bot as bot_module
from hungernetbot.configclasses.server import ServerSettings


def _settings(tmp_path):
    return SimpleNamespace(
        permissions_path=tmp_path / 'permissions.yaml',
        database_path=tmp_path / 'bot.sqlite3',
        posts_directory=tmp_path / 'posts',
        calagoapi_enabled=True,
        panel_url='https://panel.example.test',
        panel_api_key='key',
        bot_server_id='bot-container',
        dev_guild_ids=[],
        github_webhook_secret='secret',
        servers=[
            ServerSettings(
                name='smp', bot_id='smp', display_name='SMP', description='SMP', calagoapi_enabled=True,
                server_id='smp-id', minecraft_server=True, server_ip='mc.example.test', server_port=25565,
                bridge_url='https://api.example.test', bridge_token_id='bot', bridge_token_secret='a' * 64,
            ),
            ServerSettings(
                name='proxy', bot_id='proxy', display_name='Proxy', description='Proxy',
                calagoapi_enabled=True, server_id='proxy-id',
            ),
        ],
    )


def testBotStartsWhilePanelIsDownAndWarnsPerServer(monkeypatch, tmp_path, caplog):
    def unreachable(self, *args, **kwargs):
        raise PanelConnectionError('Could not reach https://panel.example.test')

    async def nothing(*args):
        pass

    monkeypatch.setattr(Client, 'request', unreachable)
    monkeypatch.setattr(bot_module, '_syncCommands', nothing)
    monkeypatch.setattr(bot_module, 'createBridgeWebhook', lambda bot: SimpleNamespace(
        app=SimpleNamespace(include_router=lambda router: None),
        start=nothing,
        stop=nothing,
    ))

    async def verify():
        bot = bot_module.HungerNetBot(_settings(tmp_path))
        try:
            await bot.setup_hook()
            await bot._panel_check_task

            assert set(bot.servers) == {'smp', 'proxy'}
            assert {'smp', 'proxy', 'restart', 'github'} <= {command.name for command in bot.tree.get_commands()}
            smp = bot.servers['smp'].panel_server
            assert smp.server_id == 'smp-id'
            assert smp.getAddress() == 'mc.example.test:25565'
            assert smp.getBridgeUrl() == 'https://api.example.test'
        finally:
            bot.panel.close()
            await bot.database.close()

    asyncio.run(verify())

    warnings = [record.getMessage() for record in caplog.records if 'from the panel' in record.getMessage()]
    assert [warning.split(' from ')[0] for warning in warnings] == [
        'Could not load HungerNet Bot', 'Could not load SMP', 'Could not load Proxy',
    ]
