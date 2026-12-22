from mapres import res

from hungernetbot.embeds import brandedEmbed
from hungernetbot.emojis import EmojiMap


def testCustomEmojiIsResolvedOnceIntoEmbed():
    expected = f'{EmojiMap.status_online} Online'

    assert res(':status_online: Online', passes=1) == expected
    assert brandedEmbed(':status_online: Online').title == expected


def testTextWithColonsIsLeftUnchanged():
    for text in (
        '[12:34:56 INFO]: Done',
        'Cannot reach HungerBridge at http://10.0.0.5:1913: Max retries exceeded',
        'Unknown item minecraft:foo:bar',
    ):
        assert brandedEmbed('Console', {'Output': text}).fields[0].value == text


def testLongFieldValuesFitDiscordsLimit():
    value = brandedEmbed('Error', {'Error': 'x' * 3000}).fields[0].value

    assert len(value) == 1024
    assert value.endswith('…')
