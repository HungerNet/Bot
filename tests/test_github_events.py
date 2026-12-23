import asyncio
import hashlib
import hmac
from types import SimpleNamespace

import discord
import pytest

from hungernetbot.github.dispatcher import GitHubDispatcher
from hungernetbot.github.events import buildEventEmbed, getReleaseChannel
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


def testPushEmbedUsesCommitShaInDescriptionWithoutTitleLink():
    category, embed = buildEventEmbed(
        'push',
        {
            'after': 'abcdef1234567890',
            'ref': 'refs/heads/master',
            'commits': [{'id': 'abcdef1234567890', 'message': 'Update config', 'url': 'https://github.com/owner/demo/commit/abcdef1234567890'}],
            'repository': {'name': 'demo', 'full_name': 'owner/demo'},
            'sender': {'login': 'contributor'},
        },
        None,
    )

    assert category == 'pushes'
    assert embed.url is None
    assert embed.footer.text == 'owner/demo'
    assert '[`abcdef1`](https://github.com/owner/demo/commit/abcdef1234567890)' in embed.description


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


def testFailedWorkflowMentionsNobodyWithoutAnOwner():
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
    assert embed.description is None


def testPushShowsFullBranchNameAndSkipsOnlyPrereleaseBranches():
    def push(branch):
        return buildEventEmbed('push', {
            'ref': f'refs/heads/{branch}',
            'repository': {'name': 'demo'},
            'commits': [{'id': 'abcdef1234567890', 'message': 'Change'}],
        }, None)[1]

    assert push('main').title.endswith('pushed to `main`')
    for branch in ('feature/login', 'fix/on-device', 'user-developer', 'alpha-beta-testing/ui'):
        assert push(branch).title.endswith(f'pushed to `{branch}`')
    for branch in ('1.0-dev', 'release/2.0-Alpha.3', 'v3-beta2'):
        assert push(branch) is None


def testOnlyFailedWorkflowsPingTheOwner():
    class FakeChannel(discord.abc.Messageable):
        def __init__(self):
            self.messages = []

        async def _get_channel(self):
            return self

        async def send(self, content=None, **kwargs):
            self.messages.append((content, kwargs))

    class FakeDatabase:
        async def findRepoLinks(self, owner, name):
            return [SimpleNamespace(guild_id=10)]

        async def isGuildCategoryEnabled(self, guild_id, category):
            return True

        async def getGuildSettings(self, guild_id):
            return SimpleNamespace(owner_user_id=42)

        async def resolveTargetChannel(self, link, event_type):
            return 100

    async def deliver(conclusion):
        channel = FakeChannel()
        dispatcher = GitHubDispatcher(SimpleNamespace(get_channel=lambda channel_id: channel), FakeDatabase())
        assert await dispatcher.handle('workflow_run', {
            'action': 'completed',
            'repository': {'name': 'demo', 'owner': {'login': 'owner'}},
            'workflow_run': {'name': 'Tests', 'head_branch': 'main', 'conclusion': conclusion},
        }) == 1
        return channel.messages[0]

    async def verify():
        # Discord notifies for mentions in the content only, so the embed is not enough.
        content, kwargs = await deliver('failure')
        assert content == '<@42>'
        assert [user.id for user in kwargs['allowed_mentions'].users] == [42]

        for conclusion in ('success', 'skipped', 'cancelled'):
            content, kwargs = await deliver(conclusion)
            assert content is None
            assert kwargs['allowed_mentions'].users is False
            assert '<@42>' not in (kwargs['embed'].description or '')

    asyncio.run(verify())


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


def testReleaseChannelSelectionIsAppliedPerGuild():
    class FakeDatabase:
        async def findRepoLinks(self, owner, name):
            return [SimpleNamespace(guild_id=10), SimpleNamespace(guild_id=20)]

        async def isGuildCategoryEnabled(self, guild_id, category):
            return True

        async def getGuildReleaseChannels(self, guild_id):
            return {'alpha'} if guild_id == 10 else {'stable'}

        async def getGuildSettings(self, guild_id):
            return SimpleNamespace(owner_user_id=None)

    async def verify():
        payload = {
            'action': 'published',
            'repository': {'name': 'demo', 'owner': {'login': 'owner'}},
            'release': {'tag_name': 'v1.2.0-alpha.1'},
        }
        assert getReleaseChannel(payload) == 'alpha'

        delivered_guilds = []
        dispatcher = GitHubDispatcher(None, FakeDatabase())

        async def record_delivery(link, *args):
            delivered_guilds.append(link.guild_id)
            return True

        dispatcher._send_to_link = record_delivery
        delivered = await dispatcher.handle('release', payload)

        assert delivered == 1
        assert delivered_guilds == [10]

    asyncio.run(verify())


@pytest.mark.parametrize('tag, prerelease, channel', [
    ('v1.2.0', False, 'stable'), ('on-device-1.0', False, 'stable'), ('v1-alphabet', False, 'stable'),
    ('1.0-alpha.34', False, 'alpha'), ('v2.0-beta', True, 'beta'), ('1.0-dev7', False, 'dev'),
    ('v2.0-rc1', True, 'beta'), ('on-device-1.0', True, 'beta'), (None, False, 'stable'),
])
def testReleaseChannelComesFromWholeWordsOrGithubsPrereleaseFlag(tag, prerelease, channel):
    assert getReleaseChannel({'release': {'tag_name': tag, 'prerelease': prerelease}}) == channel


@pytest.mark.parametrize('message, shown', [('', True), (None, True), ('Fix', True), ('chore: bump version to 1.0', False)])
def testPushesByGithubActionsAreShownUnlessTheyBumpTheVersion(message, shown):
    _, embed = buildEventEmbed('push', {
        'ref': 'refs/heads/main',
        'repository': {'name': 'demo'},
        'sender': {'login': 'github-actions[bot]'},
        'commits': [{'id': 'abcdef1234567890', 'message': message}],
    }, None)
    assert (embed is not None) is shown
