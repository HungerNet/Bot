import hashlib
import hmac

from hungernetbot.github.events import build_event_embed
from hungernetbot.github.security import verify_signature


def test_verifies_github_signature():
    body = b'{"action":"opened"}'
    digest = hmac.new(b'secret', body, hashlib.sha256).hexdigest()
    signature = f'sha256={digest}'

    assert verify_signature('secret', body, signature) is True
    assert verify_signature('wrong', body, signature) is False
    assert verify_signature('secret', body, None) is False


def test_builds_issue_embed():
    category, embed = build_event_embed(
        'issues',
        {
            'action': 'opened',
            'repository': {'name': 'demo', 'full_name': 'owner/demo'},
            'issue': {
                'number': 7,
                'title': 'A useful issue',
                'html_url': 'https://github.com/owner/demo/issues/7',
                'body': 'Description',
            },
            'sender': {'login': 'contributor'},
        },
        42,
    )

    assert category == 'issues'
    assert embed.title.endswith('#7 A useful issue')
    assert embed.description == 'Description'
    assert embed.footer.text == 'owner/demo'


def test_failed_workflow_mentions_only_the_owner():
    category, embed = build_event_embed(
        'workflow_run',
        {
            'action': 'completed',
            'repository': {'name': 'demo', 'full_name': 'owner/demo'},
            'workflow_run': {
                'name': 'Tests',
                'head_branch': 'main',
                'conclusion': 'failure',
                'html_url': 'https://github.com/owner/demo/actions/runs/1',
            },
        },
        42,
    )

    assert category == 'ci'
    assert '<@42>' in embed.description


def test_failed_workflow_shows_owner_label_when_unset():
    category, embed = build_event_embed(
        'workflow_run',
        {
            'action': 'completed',
            'repository': {'name': 'demo', 'full_name': 'owner/demo'},
            'workflow_run': {'name': 'Tests', 'head_branch': 'main', 'conclusion': 'failure'},
        },
        None,
    )

    assert category == 'ci'
    assert embed.description == 'OWNER'
