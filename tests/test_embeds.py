from mapres import res

from hungernetbot.embeds import brandedEmbed
from hungernetbot.emojis import EmojiMap


def testCustomEmojiIsResolvedOnceIntoEmbed():
    expected = f'{EmojiMap.status_online} Online'

    assert res(':status_online: Online', passes=1) == expected
    assert brandedEmbed(':status_online: Online').title == expected
