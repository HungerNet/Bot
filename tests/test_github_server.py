import hashlib
import hmac
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from hungernetbot.github.server import create_github_app


class Dispatcher:
    async def handle(self, event, payload):
        assert event == 'issues'
        assert payload['action'] == 'opened'
        return 2


def test_signed_github_webhook_is_dispatched():
    secret = 'test-secret'
    settings = SimpleNamespace(github_webhook_secret=secret)
    client = TestClient(create_github_app(settings, Dispatcher()))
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
    settings = SimpleNamespace(github_webhook_secret='test-secret')
    client = TestClient(create_github_app(settings, Dispatcher()))

    response = client.post(
        '/github/webhook',
        json={'action': 'opened'},
        headers={'X-GitHub-Event': 'issues', 'X-Hub-Signature-256': 'sha256=invalid'},
    )

    assert response.status_code == 401
