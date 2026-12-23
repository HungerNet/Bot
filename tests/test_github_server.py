import asyncio
import hashlib
import hmac
import json
from types import SimpleNamespace

import discord
from fastapi.testclient import TestClient

from hungernetbot.github.server import createGithubRouter
from hungernetbot.emojis import EmojiMap
from hungernetbot.webhooks import createBridgeWebhook


class Dispatcher:
    async def handle(self, event, payload):
        assert event == 'issues'
        assert payload['action'] == 'opened'
        return 2


def create_shared_app(secret, dispatcher):
    settings = SimpleNamespace(
        webhook_port=30004,
        webhook_host='127.0.0.1',
        bridge_webhook_token='bridge-secret',
        notification_channel_id=1,
        owner_id=2,
        server_name='Test server',
        github_webhook_secret=secret,
    )
    bot = SimpleNamespace(settings=settings, get_channel=lambda channel_id: None)
    server = createBridgeWebhook(bot)
    server.app.include_router(createGithubRouter(settings, dispatcher))
    return server.app


def testSignedGithubWebhookIsDispatched():
    secret = 'test-secret'
    app = create_shared_app(secret, Dispatcher())
    client = TestClient(app)
    body = json.dumps({'action': 'opened'}, separators=(',', ':')).encode()
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    response = client.post(
        '/github/webhook',
        content=body,
        headers={
            'X-GitHub-Event': 'issues',
            'X-GitHub-Delivery': 'test-delivery',
            'X-Hub-Signature-256': f'sha256={digest}',
        },
    )

    assert response.status_code == 200
    assert response.json() == {'ok': True, 'delivered_to': 2}


def testInvalidGithubSignatureIsRejected():
    client = TestClient(create_shared_app('test-secret', Dispatcher()))

    response = client.post(
        '/github/webhook',
        json={'action': 'opened'},
        headers={'X-GitHub-Event': 'issues', 'X-Hub-Signature-256': 'sha256=invalid'},
    )

    assert response.status_code == 401


def testHungerbridgeWebhookSharesTheListener():
    client = TestClient(create_shared_app('test-secret', Dispatcher()))

    response = client.post(
        '/webhook',
        json={'event': 'test'},
        headers={'X-Webhook-Token': 'bridge-secret'},
    )

    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}


def testOxideNotificationUsesPerServerChannelAndResolvesTitleOnce():
    class CaptureChannel(discord.abc.Messageable):
        def __init__(self):
            self.messages = []

        def _get_channel(self):
            return self

        async def send(self, **kwargs):
            self.messages.append(kwargs)

    channel = CaptureChannel()
    configured_server = SimpleNamespace(bot_id='smp', name='smp', display_name='SMP', oxide_id='smp')
    configured_guild = SimpleNamespace(guild_id=10, owner_user_id=None)

    class Database:
        async def listServerOxideChannels(self, bot_id):
            return [{'guild_id': 10, 'channel_id': 2}] if bot_id == 'smp' else []

        async def getGuildSettings(self, guild_id):
            return configured_guild

    bot = SimpleNamespace(
        settings=SimpleNamespace(
            webhook_port=30004,
            webhook_host='127.0.0.1',
            bridge_webhook_token='secret',
            servers=[configured_server],
        ),
        database=Database(),
        get_channel=lambda channel_id: channel if channel_id == 2 else None,
    )
    server = createBridgeWebhook(bot)

    asyncio.run(server._eventHandlers['restartactionsent']({'oxide_id': 'smp', 'server': 'Test'}))

    assert len(channel.messages) == 1
    assert channel.messages[0]['embed'].title == f'{EmojiMap.bolt_blue} Restart action sent'


def testOxideRestartCancellationNotificationIsSupported():
    class CaptureChannel(discord.abc.Messageable):
        def __init__(self):
            self.messages = []

        def _get_channel(self):
            return self

        async def send(self, **kwargs):
            self.messages.append(kwargs)

    channel = CaptureChannel()
    configured_server = SimpleNamespace(bot_id='smp', name='smp', display_name='SMP', oxide_id='smp')
    configured_guild = SimpleNamespace(guild_id=10, owner_user_id=None)

    class Database:
        async def listServerOxideChannels(self, bot_id):
            return [{'guild_id': 10, 'channel_id': 2}] if bot_id == 'smp' else []

        async def getGuildSettings(self, guild_id):
            return configured_guild

    bot = SimpleNamespace(
        settings=SimpleNamespace(
            webhook_port=30004,
            webhook_host='127.0.0.1',
            bridge_webhook_token='secret',
            servers=[configured_server],
        ),
        database=Database(),
        get_channel=lambda channel_id: channel if channel_id == 2 else None,
    )
    server = createBridgeWebhook(bot)

    asyncio.run(server._eventHandlers['restartcancelled']({
        'oxide_id': 'smp',
        'time': '9:30 PM',
    }))

    assert len(channel.messages) == 1
    embed = channel.messages[0]['embed']
    assert embed.title == f'{EmojiMap.check} Scheduled restart cancelled'
    assert any(field.name == 'Scheduled time' and field.value == '9:30 PM' for field in embed.fields)
    assert any('server recovered' in field.value.lower() for field in embed.fields)


def testOxideStartupNotificationUsesPerServerChannel():
    class CaptureChannel(discord.abc.Messageable):
        def __init__(self):
            self.messages = []

        def _get_channel(self):
            return self

        async def send(self, **kwargs):
            self.messages.append(kwargs)

    oxide_channel = CaptureChannel()
    configured_server = SimpleNamespace(bot_id='smp', name='smp', display_name='SMP', oxide_id='smp')
    configured_guild = SimpleNamespace(guild_id=10, owner_user_id=None)

    class Database:
        async def listServerOxideChannels(self, bot_id):
            return [{'guild_id': 10, 'channel_id': 2}] if bot_id == 'smp' else []

        async def getGuildSettings(self, guild_id):
            return configured_guild

    bot = SimpleNamespace(
        settings=SimpleNamespace(
            webhook_port=30004,
            webhook_host='127.0.0.1',
            bridge_webhook_token='secret',
            servers=[configured_server],
        ),
        database=Database(),
        get_channel=lambda channel_id: {2: oxide_channel}.get(channel_id),
    )
    server = createBridgeWebhook(bot)

    asyncio.run(server._eventHandlers['oxide_started']({'oxide_id': 'smp', 'server': 'Test'}))

    assert len(oxide_channel.messages) == 1
    assert oxide_channel.messages[0]['embed'].title == (
        f'{EmojiMap.check} Oxide successfully started and connected to the server!'
    )


def testTheApiDocsAreNotPublic():
    client = TestClient(create_shared_app('test-secret', Dispatcher()))

    for path in ('/docs', '/redoc', '/openapi.json'):
        assert client.get(path).status_code == 404, path
    assert client.get('/health').status_code == 200
