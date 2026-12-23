from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import discord
import yaml
from mapres import res


MAX_POLL_HOURS = 32 * 24  # Discord's limit is 32 days.
_ALLOWED_POST_KEYS = {
    'content',
    'embeds',
    'poll',
    'attachments',
    'suppress_embeds',
    'allowed_mentions',
    'silent',
    'tts',
    'buttons',
}


@dataclass
class PostDefinition:
    content: str
    embeds: list[discord.Embed]
    poll: object
    attachments: list
    suppress_embeds: bool
    allowed_mentions: discord.AllowedMentions | None
    silent: bool
    tts: bool
    view: discord.ui.View


def resolvePost(name, directory):
    name = name.strip()
    root = Path(directory).resolve()
    supplied = Path(name)

    if supplied.name != name or name in {'', '.', '..'}:
        raise ValueError('Post names must be file names, not paths.')

    if supplied.suffix.lower() in {'.md', '.yaml'}:
        candidates = [root / supplied.name]
    elif supplied.suffix:
        raise ValueError('Posts must use the .md or .yaml extension.')
    else:
        candidates = [root / f'{name}.md', root / f'{name}.yaml']

    existing = [path for path in candidates if path.is_file()]
    if not existing:
        raise FileNotFoundError(f'No post named {name!r} exists in {root}.')
    if len(existing) > 1:
        raise ValueError(f'Both {name}.md and {name}.yaml exist; specify an extension.')

    path = existing[0].resolve()
    if not path.is_relative_to(root):
        raise ValueError('Post files must stay inside the configured posts directory.')
    return path


def loadPost(name, directory):
    path = resolvePost(name, directory)
    if path.suffix.lower() == '.md':
        return PostDefinition(
            content=res(path.read_text(encoding='utf-8'), passes=1),
            embeds=[],
            poll=None,
            attachments=[],
            suppress_embeds=False,
            allowed_mentions=None,
            silent=False,
            tts=False,
            view=None,
        )

    try:
        definition = yaml.safe_load(path.read_text(encoding='utf-8'))
    except yaml.YAMLError as exc:
        raise ValueError(f'Invalid YAML in {path.name}: {exc}') from exc

    if not isinstance(definition, dict):
        raise ValueError('A YAML post must contain a mapping at its root.')

    unknown = set(definition) - _ALLOWED_POST_KEYS
    if unknown:
        keys = ', '.join(sorted(unknown))
        raise ValueError(f'Unsupported post definition key(s): {keys}')

    content = definition.get('content', '')
    if not isinstance(content, str):
        raise ValueError('The post content must be a string.')
    content = res(content, passes=1)

    embed_values = definition.get('embeds', [])
    if not isinstance(embed_values, list) or len(embed_values) > 10:
        raise ValueError('A post may contain up to 10 embeds.')
    embeds = [_build_embed(value) for value in embed_values]
    poll = _build_poll(definition.get('poll'))
    attachments = _build_attachments(definition.get('attachments', []), path.parent)
    view = _build_view(definition.get('buttons', []))

    return PostDefinition(
        content=content,
        embeds=embeds,
        poll=poll,
        attachments=attachments,
        suppress_embeds=_boolean(definition, 'suppress_embeds', False),
        allowed_mentions=_build_allowed_mentions(definition.get('allowed_mentions')),
        silent=_boolean(definition, 'silent', False),
        tts=_boolean(definition, 'tts', False),
        view=view,
    )


def _build_embed(value):
    if not isinstance(value, dict):
        raise ValueError('Each embed must be a mapping.')
    embed_data = _resolve_embed_data(value)
    color = embed_data.get('color')
    if isinstance(color, str):
        try:
            embed_data['color'] = int(color.lstrip('#'), 16)
        except ValueError as exc:
            raise ValueError(f'Invalid embed color: {color!r}.') from exc
    try:
        return discord.Embed.from_dict(embed_data)
    except (TypeError, ValueError) as exc:
        raise ValueError(f'Invalid embed definition: {exc}') from exc


def _resolve_embed_data(value):
    resolved = dict(value)

    def resolve_strings(item):
        if isinstance(item, str):
            return res(item, passes=1)
        if isinstance(item, list):
            return [resolve_strings(child) for child in item]
        if isinstance(item, dict):
            return {
                key: resolve_strings(child)
                for key, child in item.items()
            }
        return item

    for key in ('title', 'description', 'url', 'timestamp', 'author', 'footer', 'image', 'thumbnail', 'fields', 'provider', 'video'):
        if key in resolved:
            if key in {'url', 'timestamp', 'image', 'thumbnail', 'provider', 'video'}:
                continue
            resolved[key] = resolve_strings(resolved[key])
    return resolved


def _build_poll(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError('A poll must be a mapping.')

    question = value.get('question')
    answers = value.get('answers')
    duration = value.get('duration', 24)
    multiple = value.get('multiple', False)
    if not isinstance(question, str) or not question.strip():
        raise ValueError('A poll requires a non-empty question.')
    if not isinstance(answers, list) or not 2 <= len(answers) <= 10:
        raise ValueError('A poll requires between 2 and 10 answers.')
    if not isinstance(duration, int) or not 1 <= duration <= MAX_POLL_HOURS:
        raise ValueError(f'Poll duration must be from 1 to {MAX_POLL_HOURS} hours.')
    if not isinstance(multiple, bool):
        raise ValueError('Poll multiple must be true or false.')

    question = res(question, passes=1)
    poll = discord.Poll(question=question, duration=timedelta(hours=duration), multiple=multiple)
    for answer in answers:
        if isinstance(answer, str):
            poll.add_answer(text=res(answer, passes=1))
        elif isinstance(answer, dict) and isinstance(answer.get('text'), str):
            poll.add_answer(
                text=res(answer['text'], passes=1),
                emoji=res(answer['emoji'], passes=1) if isinstance(answer.get('emoji'), str) else None,
            )
        else:
            raise ValueError('Poll answers must be strings or mappings with a text field.')
    return poll


def _build_attachments(values, directory):
    if not isinstance(values, list):
        raise ValueError('Attachments must be a list of relative file paths.')
    if len(values) > 10:
        raise ValueError('A post cannot contain more than 10 attachment files.')

    files = []
    root = Path(directory).resolve()
    for value in values:
        if not isinstance(value, str):
            raise ValueError('Attachment paths must be strings.')
        path = (root / value).resolve()
        if not path.is_relative_to(root):
            raise ValueError('Attachments must stay inside the configured posts directory.')
        if not path.is_file():
            raise ValueError(f'Attachment file does not exist: {value!r}.')
        files.append(discord.File(path))
    return files


def _build_view(buttons):
    if not isinstance(buttons, list):
        raise ValueError('Buttons must be a list.')
    if not buttons:
        return None
    if len(buttons) > 25:
        raise ValueError('A post cannot contain more than 25 buttons.')

    view = discord.ui.View(timeout=None)
    for button in buttons:
        if not isinstance(button, dict):
            raise ValueError('Each button must be a mapping.')
        if set(button) - {'label', 'url', 'emoji', 'disabled'}:
            raise ValueError('Only link buttons are supported in post files.')
        label = res(button.get('label'), passes=1) if isinstance(button.get('label'), str) else button.get('label')
        url = button.get('url')
        if not isinstance(label, str) or not label.strip():
            raise ValueError('Each link button requires a non-empty label.')
        if not isinstance(url, str) or not url.startswith(('https://', 'http://')):
            raise ValueError('Each link button requires an http or https URL.')
        disabled = button.get('disabled', False)
        if not isinstance(disabled, bool):
            raise ValueError('Button disabled must be true or false.')
        view.add_item(
            discord.ui.Button(
                label=label,
                style=discord.ButtonStyle.link,
                url=url,
                emoji=res(button['emoji'], passes=1) if isinstance(button.get('emoji'), str) else None,
                disabled=disabled,
            )
        )
    return view


def _boolean(values, key, default):
    value = values.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f'{key} must be true or false.')
    return value


def _build_allowed_mentions(value):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError('allowed_mentions must be a mapping.')

    supported = {'everyone', 'users', 'roles', 'replied_user'}
    unknown = set(value) - supported
    if unknown:
        keys = ', '.join(sorted(unknown))
        raise ValueError(f'Unsupported allowed_mentions key(s): {keys}')
    if any(not isinstance(enabled, bool) for enabled in value.values()):
        raise ValueError('allowed_mentions values must be true or false.')
    return discord.AllowedMentions(**value)
