from mapres import res

from hungernetbot.embeds import branded_embed
from hungernetbot.emojis import EmojiMap


def test_custom_emoji_is_resolved_once_into_embed():
    expected = f'{EmojiMap.status_online} Online'

    assert res(':status_online: Online', passes=1) == expected
    assert branded_embed(':status_online: Online').title == expected
