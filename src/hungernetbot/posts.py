from dataclasses import dataclass
from pathlib import Path

import discord
import yaml


_ALLOWED_POST_KEYS = {
    'content',
    'embeds',
    'poll',
    'attachments',
    'allowed_mentions',
    'suppress_embeds',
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
    allowed_mentions: discord.AllowedMentions
    suppress_embeds: bool
    silent: bool
    tts: bool
    view: discord.ui.View


def resolve_post(name, directory):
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


def load_post(name, directory):
    path = resolve_post(name, directory)
    if path.suffix.lower() == '.md':
        return PostDefinition(
            content=path.read_text(encoding='utf-8'),
            embeds=[],
            poll=None,
            attachments=[],
            allowed_mentions=discord.AllowedMentions.all(),
            suppress_embeds=False,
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

    embed_values = definition.get('embeds', [])
    if not isinstance(embed_values, list) or len(embed_values) > 10:
        raise ValueError('A post may contain up to 10 embeds.')
    embeds = [_build_embed(value) for value in embed_values]
    poll = _build_poll(definition.get('poll'))
    attachments = _build_attachments(definition.get('attachments', []), path.parent)
    allowed_mentions = _build_allowed_mentions(definition.get('allowed_mentions'))
    view = _build_view(definition.get('buttons', []))

    return PostDefinition(
        content=content,
        embeds=embeds,
        poll=poll,
        attachments=attachments,
        allowed_mentions=allowed_mentions,
        suppress_embeds=_boolean(definition, 'suppress_embeds', False),
        silent=_boolean(definition, 'silent', False),
        tts=_boolean(definition, 'tts', False),
        view=view,
    )


def _build_embed(value):
    if not isinstance(value, dict):
        raise ValueError('Each embed must be a mapping.')
    embed_data = dict(value)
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
    if not isinstance(duration, int) or not 1 <= duration <= 32:
        raise ValueError('Poll duration must be from 1 to 32 hours.')
    if not isinstance(multiple, bool):
        raise ValueError('Poll multiple must be true or false.')

    poll = discord.Poll(question=question, duration=duration, multiple=multiple)
    for answer in answers:
        if isinstance(answer, str):
            poll.add_answer(text=answer)
        elif isinstance(answer, dict) and isinstance(answer.get('text'), str):
            poll.add_answer(text=answer['text'], emoji=answer.get('emoji'))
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


def _build_allowed_mentions(value):
    if value is None:
        return discord.AllowedMentions.all()
    if not isinstance(value, dict):
        raise ValueError('allowed_mentions must be a mapping.')

    valid_keys = {'everyone', 'users', 'roles', 'replied_user'}
    unknown = set(value) - valid_keys
    if unknown:
        keys = ', '.join(sorted(unknown))
        raise ValueError(f'Unsupported allowed_mentions key(s): {keys}')

    everyone = value.get('everyone', True)
    users = value.get('users', True)
    roles = value.get('roles', True)
    replied_user = value.get('replied_user', True)
    if not isinstance(everyone, bool) or not isinstance(replied_user, bool):
        raise ValueError('everyone and replied_user mention settings must be booleans.')
    if isinstance(users, list):
        users = [discord.Object(id=int(user_id)) for user_id in users]
    if isinstance(roles, list):
        roles = [discord.Object(id=int(role_id)) for role_id in roles]
    if not isinstance(users, (bool, list)) or not isinstance(roles, (bool, list)):
        raise ValueError('users and roles must be booleans or lists of Discord IDs.')

    return discord.AllowedMentions(
        everyone=everyone,
        users=users,
        roles=roles,
        replied_user=replied_user,
    )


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
        label = button.get('label')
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
                emoji=button.get('emoji'),
                disabled=disabled,
            )
        )
    return view


def _boolean(values, key, default):
    value = values.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f'{key} must be true or false.')
    return value
