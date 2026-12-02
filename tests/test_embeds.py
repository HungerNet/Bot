from hungernetbot.embeds import branded_embed, resolve_emojis
from hungernetbot.emojis import EmojiMap


def test_custom_emoji_is_resolved_once_and_existing_markup_is_preserved():
    expected = f'{EmojiMap.status_online} Online'

    assert resolve_emojis(':status_online: Online') == expected
    assert resolve_emojis(expected) == expected
    assert branded_embed(':status_online: Online').title == expected
    assert branded_embed(expected).title == expected
