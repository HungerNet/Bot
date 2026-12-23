import discord
import pytest

from hungernetbot.posts import loadPost


def testLoadsMarkdownAsMessageContent(tmp_path):
    (tmp_path / 'hello.md').write_text('**Hello** <@123>', encoding='utf-8')

    post = loadPost('hello', tmp_path)

    assert post.content == '**Hello** <@123>'
    assert post.embeds == []
    assert post.view is None
    assert post.allowed_mentions is None


def testResolvesBotEmojisInMarkdownAndYaml(tmp_path):
    (tmp_path / 'hello.md').write_text('Hello :check: :gear:', encoding='utf-8')
    markdown = loadPost('hello', tmp_path)
    assert '<:check:' in markdown.content
    assert ':gear:' in markdown.content

    (tmp_path / 'release.yaml').write_text(
        '''
content: ':circle_check: Ready'
embeds:
  - title: ':hungernet: Project'
    description: 'Status: :success:'
    footer:
      text: ':git_commit: Release'
buttons:
  - label: ':git_branch: Repository'
    emoji: ':git_package:'
    url: https://example.com/repository
poll:
  question: ':list_blue: Choose'
  answers:
    - text: ':check: Yes'
      emoji: ':success:'
    - 'No'
''',
        encoding='utf-8',
    )

    post = loadPost('release', tmp_path)
    assert '<:circle_check:' in post.content
    assert '<:hungernet:' in post.embeds[0].title
    assert '<:check:' in post.embeds[0].description
    assert '<:git_commit:' in post.embeds[0].footer.text
    assert '<:git_branch:' in post.view.children[0].label
    assert post.view.children[0].emoji.name == 'git_package'
    assert post.poll.answers[0].emoji.name == 'check'


def testLoadsStructuredDiscordMessage(tmp_path):
    (tmp_path / 'release.yaml').write_text(
        '''
content: 'New release: <@123>'
embeds:
  - title: Release notes
    description: '**Version 2**'
    color: '#C82828'
    fields:
      - name: Changes
        value: Fast and tidy
        inline: false
poll:
  question: Which feature next?
  duration: 12
  answers:
    - Maps
    - Schedules
  multiple: true
buttons:
  - label: View release
    url: https://example.com/release
silent: true
allowed_mentions:
  everyone: false
  users: false
  roles: false
  replied_user: false
''',
        encoding='utf-8',
    )

    post = loadPost('release', tmp_path)

    assert post.content == 'New release: <@123>'
    assert len(post.embeds) == 1
    assert post.embeds[0].title == 'Release notes'
    assert post.embeds[0].colour.value == 0xC82828
    assert len(post.poll.answers) == 2
    assert post.poll.multiple is True
    assert post.poll._to_dict()['duration'] == 12
    assert post.view.children[0].url == 'https://example.com/release'
    assert post.silent is True
    assert post.allowed_mentions.everyone is False
    assert post.allowed_mentions.users is False
    assert post.allowed_mentions.roles is False
    assert post.allowed_mentions.replied_user is False


def testAllowedMentionsCanBeConfiguredIndividually(tmp_path):
    (tmp_path / 'notice.yaml').write_text(
        'content: Notice\nallowed_mentions:\n  roles: false\n',
        encoding='utf-8',
    )

    post = loadPost('notice', tmp_path)

    assert post.allowed_mentions.roles is False
    assert post.allowed_mentions.users == True
    assert post.allowed_mentions.everyone == True


@pytest.mark.parametrize(
    ('value', 'message'),
    [
        ('true', 'mapping'),
        ('roles: "yes"', 'true or false'),
        ('unknown: false', 'Unsupported allowed_mentions key'),
    ],
)
def testValidatesAllowedMentions(value, message, tmp_path):
    (tmp_path / 'notice.yaml').write_text(
        f'content: Notice\nallowed_mentions:\n  {value}\n',
        encoding='utf-8',
    )

    with pytest.raises(ValueError, match=message):
        loadPost('notice', tmp_path)


def testRequiresExtensionWhenNamesCollide(tmp_path):
    (tmp_path / 'notice.md').write_text('Simple', encoding='utf-8')
    (tmp_path / 'notice.yaml').write_text('content: Structured', encoding='utf-8')

    with pytest.raises(ValueError, match='specify an extension'):
        loadPost('notice', tmp_path)

    assert loadPost('notice.md', tmp_path).content == 'Simple'
    assert loadPost('notice.yaml', tmp_path).content == 'Structured'


def testRejectsPathsOutsidePostsDirectory(tmp_path):
    with pytest.raises(ValueError, match='file names, not paths'):
        loadPost('../outside', tmp_path)


@pytest.mark.parametrize('hours, accepted', [(1, True), (768, True), (0, False), (769, False)])
def testPollsLastUpTo32Days(hours, accepted, tmp_path):
    (tmp_path / 'vote.yaml').write_text(
        f'poll:\n  question: Which map?\n  duration: {hours}\n  answers: [Old, New]\n', encoding='utf-8',
    )
    if accepted:
        assert loadPost('vote', tmp_path).poll._to_dict()['duration'] == hours
    else:
        with pytest.raises(ValueError, match='from 1 to 768 hours'):
            loadPost('vote', tmp_path)
