from hungernetbot.embeds import branded_embed, resolve_emojis
from hungernetbot.emojis import EmojiMap


def test_custom_emoji_is_resolved_once_into_embed():
    expected = f'{EmojiMap.status_online} Online'

    assert resolve_emojis(':status_online: Online') == expected
    assert branded_embed(':status_online: Online').title == expected
