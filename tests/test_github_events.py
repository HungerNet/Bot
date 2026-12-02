import hashlib
import hmac

from hungernetbot.github.events import buildEventEmbed
from hungernetbot.github.security import verifySignature


def testVerifiesGithubSignature():
    body = b'{"action":"opened"}'
    digest = hmac.new(b'secret', body, hashlib.sha256).hexdigest()
    signature = f'sha256={digest}'

    assert verifySignature('secret', body, signature) is True
    assert verifySignature('wrong', body, signature) is False
    assert verifySignature('secret', body, None) is False


def testBuildsIssueEmbed():
    category, embed = buildEventEmbed(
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


def testFailedWorkflowMentionsOnlyTheOwner():
    category, embed = buildEventEmbed(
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


def testFailedWorkflowShowsOwnerLabelWhenUnset():
    category, embed = buildEventEmbed(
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
