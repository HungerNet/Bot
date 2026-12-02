import hashlib
import hmac
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from hungernetbot.github.server import create_github_router
from hungernetbot.webhooks import create_bridge_webhook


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
    server = create_bridge_webhook(bot)
    server.app.include_router(create_github_router(settings, dispatcher))
    return server.app


def test_signed_github_webhook_is_dispatched():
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


def test_invalid_github_signature_is_rejected():
    client = TestClient(create_shared_app('test-secret', Dispatcher()))

    response = client.post(
        '/github/webhook',
        json={'action': 'opened'},
        headers={'X-GitHub-Event': 'issues', 'X-Hub-Signature-256': 'sha256=invalid'},
    )

    assert response.status_code == 401


def test_hungerbridge_webhook_shares_the_listener():
    client = TestClient(create_shared_app('test-secret', Dispatcher()))

    response = client.post(
        '/webhook',
        json={'event': 'test'},
        headers={'X-Webhook-Token': 'bridge-secret'},
    )

    assert response.status_code == 200
    assert response.json() == {'status': 'ok'}
