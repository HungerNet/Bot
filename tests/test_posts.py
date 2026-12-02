import discord
import pytest

from hungernetbot.posts import load_post


def test_loads_markdown_as_message_content(tmp_path):
    (tmp_path / 'hello.md').write_text('**Hello** <@123>', encoding='utf-8')

    post = load_post('hello', tmp_path)

    assert post.content == '**Hello** <@123>'
    assert post.embeds == []
    assert post.allowed_mentions.everyone is True
    assert post.view is None


def test_loads_structured_discord_message(tmp_path):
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
allowed_mentions:
  everyone: true
  users: [123]
buttons:
  - label: View release
    url: https://example.com/release
silent: true
''',
        encoding='utf-8',
    )

    post = load_post('release', tmp_path)

    assert post.content == 'New release: <@123>'
    assert len(post.embeds) == 1
    assert post.embeds[0].title == 'Release notes'
    assert post.embeds[0].colour.value == 0xC82828
    assert len(post.poll.answers) == 2
    assert post.poll.multiple is True
    assert post.allowed_mentions.everyone is True
    assert post.allowed_mentions.users == [discord.Object(id=123)]
    assert post.view.children[0].url == 'https://example.com/release'
    assert post.silent is True


def test_requires_extension_when_names_collide(tmp_path):
    (tmp_path / 'notice.md').write_text('Simple', encoding='utf-8')
    (tmp_path / 'notice.yaml').write_text('content: Structured', encoding='utf-8')

    with pytest.raises(ValueError, match='specify an extension'):
        load_post('notice', tmp_path)

    assert load_post('notice.md', tmp_path).content == 'Simple'
    assert load_post('notice.yaml', tmp_path).content == 'Structured'


def test_rejects_paths_outside_posts_directory(tmp_path):
    with pytest.raises(ValueError, match='file names, not paths'):
        load_post('../outside', tmp_path)
