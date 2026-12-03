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


def testOxideNotificationUsesItsOwnChannelAndResolvesTitleOnce():
    class CaptureChannel(discord.abc.Messageable):
        def __init__(self):
            self.messages = []

        def _get_channel(self):
            return self

        async def send(self, **kwargs):
            self.messages.append(kwargs)

    channel = CaptureChannel()
    configured = SimpleNamespace(
        guild_id=10,
        notification_channel_id=1,
        oxide_channel_id=2,
        owner_user_id=None,
    )

    class Database:
        async def listGuildSettings(self):
            return [configured]

    bot = SimpleNamespace(
        settings=SimpleNamespace(webhook_port=30004, webhook_host='127.0.0.1', bridge_webhook_token='secret'),
        database=Database(),
        get_channel=lambda channel_id: channel if channel_id == 2 else None,
    )
    server = createBridgeWebhook(bot)

    asyncio.run(server._eventHandlers['restartactionsent']({'server': 'Test'}))

    assert len(channel.messages) == 1
    assert channel.messages[0]['embed'].title == f'{EmojiMap.bolt_blue} Restart action sent'


def testOxideStartupNotificationUsesNotificationChannel():
    class CaptureChannel(discord.abc.Messageable):
        def __init__(self):
            self.messages = []

        def _get_channel(self):
            return self

        async def send(self, **kwargs):
            self.messages.append(kwargs)

    notification_channel = CaptureChannel()
    oxide_channel = CaptureChannel()
    configured = SimpleNamespace(
        guild_id=10,
        notification_channel_id=1,
        oxide_channel_id=2,
        owner_user_id=None,
    )

    class Database:
        async def listGuildSettings(self):
            return [configured]

    bot = SimpleNamespace(
        settings=SimpleNamespace(webhook_port=30004, webhook_host='127.0.0.1', bridge_webhook_token='secret'),
        database=Database(),
        get_channel=lambda channel_id: {1: notification_channel, 2: oxide_channel}.get(channel_id),
    )
    server = createBridgeWebhook(bot)

    asyncio.run(server._eventHandlers['oxide_started']({'server': 'Test'}))

    assert len(notification_channel.messages) == 1
    assert notification_channel.messages[0]['embed'].title == (
        f'{EmojiMap.check} Oxide successfully started and connected to the server!'
    )
    assert oxide_channel.messages == []
