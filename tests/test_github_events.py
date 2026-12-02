import asyncio
import hashlib
import hmac
from types import SimpleNamespace

from hungernetbot.github.dispatcher import GitHubDispatcher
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


def testDispatcherSkipsCategoryDisabledForGuild():
    class FakeDatabase:
        settings_requested = False

        async def findRepoLinks(self, owner, name):
            return [SimpleNamespace(guild_id=10)]

        async def isGuildCategoryEnabled(self, guild_id, category):
            return False

        async def getGuildSettings(self, guild_id):
            self.settings_requested = True
            raise AssertionError('Disabled categories must be skipped before loading guild settings.')

    async def verify():
        database = FakeDatabase()
        dispatcher = GitHubDispatcher(None, database)
        delivered = await dispatcher.handle(
            'issues',
            {
                'action': 'opened',
                'repository': {'name': 'demo', 'owner': {'login': 'owner'}},
                'issue': {'number': 1, 'title': 'A useful issue'},
            },
        )

        assert delivered == 0
        assert database.settings_requested is False

    asyncio.run(verify())
