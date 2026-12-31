'''Feast and Famine: its news and its world, which HungerNet gets from the Minecraft server.'''

import asyncio
import logging
import math
import re
import time
from dataclasses import dataclass, field
from datetime import datetime

import aiohttp
import discord
import yaml

from .embeds import HUNGERNET_COLOR, brandedEmbed, truncate
from .hungernet import HungerNetUnavailable, newSession, request, unreadable


logger = logging.getLogger(__name__)

POLL_SECONDS = 10
RETRY_SECONDS = 60  # After HungerNet could not be asked.
START_TIMEOUT_SECONDS = 5  # The bot does not wait longer for HungerNet before it starts.
NEWS_AGE_SECONDS = 60 * 60  # Older news is not worth posting, such as after the bot was off.

STATE_IDS = ('plenty', 'balance', 'famine_1', 'famine_2', 'famine_3', 'blight')
STATE_CHANGED = 'faf_state_changed'
TIER_CHANGED = 'faf_tier_changed'
TRANSITION_WARNING = 'faf_transition_warning'
SCOURGE_WARNING = 'faf_scourge_warning'
SCOURGE_APPEARED = 'faf_scourge_appeared'
SCOURGE_DEFEATED = 'faf_scourge_defeated'
SURGE_STARTED = 'faf_surge_started'
SURGE_ENDED = 'faf_surge_ended'
BOUNTY_COMPLETED = 'faf_bounty_completed'
WEBHOOK_TEST = 'faf_webhook_test'

# Which events are posted. Tiers only tell how old a state is, and a warning is followed by the change itself.
DEFAULT_NOTIFY = {
    'state-changes': True,
    'tier-changes': False,
    'warnings': False,
    'scourges': True,
    'surges': True,
    'bounties': False,
}

# The colors of Scourges' boss bars in Minecraft.
SCOURGE_COLORS = {
    'pink': 0xE91E8C,
    'blue': 0x3498DB,
    'red': 0xE74C3C,
    'green': 0x3BA55D,
    'yellow': 0xE6C229,
    'purple': 0x9B59B6,
    'white': 0xDCDDDE,
}

DEFAULT_STATE_EMBEDS = {
    'plenty': {
        'title': ':up_green: {state} on {server}',
        'description': 'The harvest is bountiful. Food restores more.',
        'color': 0x3BA55D,
    },
    'balance': {
        'title': ':circle_check: {state} on {server}',
        'description': 'The world returns to balance.',
        'color': 0xDCDDDE,
    },
    'famine_1': {
        'title': ':triangle_alert_yellow: {state} on {server}',
        'description': 'Crops wither. Hunger comes faster.',
        'color': 0xE6C229,
    },
    'famine_2': {
        'title': ':triangle_alert_yellow: {state} on {server}',
        'description': 'Granaries run dry. Food nourishes less.',
        'color': 0xE67E22,
    },
    'famine_3': {
        'title': ':triangle_alert_red: {state} on {server}',
        'description': 'Starvation spreads. Every meal counts.',
        'color': 0xE74C3C,
    },
    'blight': {
        'title': ':flame: {state} on {server}',
        'description': 'The blight has come. Nothing grows.',
        'color': 0x6C1A1A,
    },
}


@dataclass
class StateEmbed:
    title: str
    description: str
    color: int


@dataclass
class FeastAndFamineSettings:
    show_effects: bool = True
    mention_owner_on: frozenset = frozenset()
    states: dict = field(default_factory=dict)
    notify: dict = field(default_factory=lambda: dict(DEFAULT_NOTIFY))

    def embedFor(self, state_id):
        return self.states.get(state_id) or StateEmbed(
            title=':circle_question_yellow: {state} on {server}',
            description='',
            color=HUNGERNET_COLOR,
        )


def _color(value, label):
    if isinstance(value, bool):
        raise ValueError(f'{label} must be an integer or a hex string such as "#C82828"')
    if isinstance(value, int):
        if not 0 <= value <= 0xFFFFFF:
            raise ValueError(f'{label} must be between 0 and 0xFFFFFF')
        return value
    if isinstance(value, str):
        try:
            parsed = int(value.strip().lstrip('#'), 16)
        except ValueError as exc:
            raise ValueError(f'{label} must be an integer or a hex string such as "#C82828"') from exc
        return _color(parsed, label)
    raise ValueError(f'{label} must be an integer or a hex string such as "#C82828"')


# Configuration files of earlier versions

CONFIG_COMMENT = '''# How the news of Feast and Famine is posted (optional; without this, as shown here). HungerNet has it
# from every server with a hungernet token in server.yaml that runs the mod. Choose the channel in
# Discord with /<bot-id> faf channel.
# feast-and-famine:
#   show-effects: true           # list the state\'s gameplay effects in the embed
#   mention-owner-on: [blight]   # states whose notification mentions the alert owner
#   notify:                      # what is posted
#     state-changes: true
#     tier-changes: false        # Balance or Plenty grew older (Settled, Restless, ...)
#     warnings: false            # a change is coming; the change itself follows within minutes
#     scourges: true             # a Blight\'s Scourge is coming, has appeared or was defeated
#     surges: true               # a Blight Surge begins or is over
#     bounties: false            # a player completed a bounty
#   states:                      # per-state embed changes ({server}, {state}, {previous_state}, {stage})
#     famine_1:
#       title: \':triangle_alert_yellow: {state} has begun on {server}\'
#       description: \'Crops wither. Hunger comes faster.\'
#       color: \'#E6C229\'
'''

_OLD_COMMENT = re.compile(r'(?m)^# Feast and Famine world-state notifications \(optional\).*\n(?:^#.*\n)*')


def _read(path):
    with open(path, encoding='utf-8', newline='') as file:
        return file.read()


def _write(path, text):
    with open(path, 'w', encoding='utf-8', newline='') as file:
        file.write(text)


def _edited(text, pattern, replacement, wanted):
    '''`text` with the first match of `pattern` replaced that gives the YAML content `wanted`; None if there is none.'''
    for match in re.finditer(pattern, text):
        new = text[:match.start()] + match.expand(replacement) + text[match.end():]
        try:
            if yaml.safe_load(new) == wanted:
                return new
        except yaml.YAMLError:
            continue
    return None


def _renameChampions(text):
    '''Feast and Famine 1.0-dev.13 calls them Scourges.'''
    config = yaml.safe_load(text)
    notify = _mapping(_mapping(_mapping(config).get('feast-and-famine')).get('notify'))
    if 'champions' not in notify or 'scourges' in notify:
        return text
    notify['scourges'] = notify.pop('champions')
    return _edited(text, r'''(?m)^(?![ \t]*\#)(.*?(?<![\w-]))champions(["']?[ \t]*:)''', r'\g<1>scourges\g<2>', config) or text


def _dropSwitch(text):
    '''There is nothing to turn on anymore: a server either runs the mod or not.'''
    config = _mapping(yaml.safe_load(text))
    if 'feast-and-famine' not in config:
        return text
    section = config['feast-and-famine']
    if section is False:
        del config['feast-and-famine']
        return _edited(text, r'''(?m)^["']?feast-and-famine["']?[ \t]*:.*(?:\r?\n|\Z)''', '', config or None) or text
    if not isinstance(section, dict) or 'enabled' not in section:
        return text
    del section['enabled']
    if not section:
        config['feast-and-famine'] = None  # What is left of `feast-and-famine:` with nothing below it.
    own_line = _edited(text, r'''(?m)^[ \t]+["']?enabled["']?[ \t]*:.*(?:\r?\n|\Z)''', '', config)
    if own_line is not None:
        return own_line
    config['feast-and-famine'] = section
    return _edited(text, r'''["']?enabled["']?[ \t]*:[ \t]*\w+[ \t]*,?[ \t]*''', '', config) or text


def migrateFeastAndFamineConfig(path):
    '''Brings config.yaml of an earlier version up to date. Only the lines that changed are touched.'''
    before = _read(path)
    text = _dropSwitch(_renameChampions(before))
    ours = _OLD_COMMENT.search(text)
    if ours:
        newline = '\r\n' if '\r\n' in ours.group() else '\n'
        new = text[:ours.start()] + newline.join(CONFIG_COMMENT.splitlines()) + newline + text[ours.end():]
        if yaml.safe_load(new) == yaml.safe_load(text):
            text = new
    if text != before:
        _write(path, text)
        logger.info('Updated the Feast and Famine settings in config.yaml for this version.')


def migrateServerConfig(path):
    '''Removes `faf-id` from server.yaml: HungerNet knows which server runs the mod.'''
    before = _read(path)
    text = re.sub(r'(?m)^[ \t]*#[ \t]*faf-id:.*(?:\r?\n|\Z)', '', before)
    while True:
        config = yaml.safe_load(text)
        servers = _mapping(config).get('servers')
        entry = next((server for server in servers if isinstance(server, dict) and 'faf-id' in server), None) if isinstance(servers, list) else None
        if entry is None:
            break
        del entry['faf-id']
        new = (
            _edited(text, r'''(?m)^[ \t]+["']?faf-id["']?[ \t]*:.*(?:\r?\n|\Z)''', '', config)
            or _edited(text, r'''(?m)^([ \t]*-[ \t]+)["']?faf-id["']?[ \t]*:.*\r?\n[ \t]+''', r'\1', config)
            or _edited(text, r'''["']?faf-id["']?[ \t]*:[ \t]*[\w"'-]+[ \t]*,?[ \t]*''', '', config)
        )
        if new is None:
            break
        text = new
    if text != before and yaml.safe_load(text) is not None:
        _write(path, text)
        logger.info('Removed faf-id from server.yaml; it is not needed anymore.')


def parseFeastAndFamineConfig(value):
    '''Validates config.yaml `feast-and-famine`: how its news looks and what is posted. Every setting is optional.'''
    value = {} if value is None else value
    if not isinstance(value, dict):
        raise ValueError('config.yaml feast-and-famine must be a mapping')

    show_effects = value.get('show-effects', True)
    if not isinstance(show_effects, bool):
        raise ValueError('config.yaml feast-and-famine.show-effects must be true or false')

    mention_owner_on = value.get('mention-owner-on', ['blight'])
    if not isinstance(mention_owner_on, list) or any(state not in STATE_IDS for state in mention_owner_on):
        raise ValueError(f'config.yaml feast-and-famine.mention-owner-on must be a list of states from {STATE_IDS}')

    notify = value.get('notify', {}) or {}
    if not isinstance(notify, dict):
        raise ValueError('config.yaml feast-and-famine.notify must be a mapping')
    for key, wanted in notify.items():
        if key not in DEFAULT_NOTIFY:
            raise ValueError(f'config.yaml feast-and-famine.notify.{key} is not supported ({", ".join(DEFAULT_NOTIFY)})')
        if not isinstance(wanted, bool):
            raise ValueError(f'config.yaml feast-and-famine.notify.{key} must be true or false')

    overrides = value.get('states', {}) or {}
    if not isinstance(overrides, dict):
        raise ValueError('config.yaml feast-and-famine.states must be a mapping')
    unknown = set(overrides) - set(STATE_IDS)
    if unknown:
        raise ValueError(f'config.yaml feast-and-famine.states has unknown states: {", ".join(sorted(unknown))}')

    states = {}
    for state_id in STATE_IDS:
        merged = dict(DEFAULT_STATE_EMBEDS[state_id])
        override = overrides.get(state_id) or {}
        if not isinstance(override, dict):
            raise ValueError(f'config.yaml feast-and-famine.states.{state_id} must be a mapping')
        for key in override:
            if key not in ('title', 'description', 'color'):
                raise ValueError(f'config.yaml feast-and-famine.states.{state_id}.{key} is not supported')
        merged.update(override)
        label = f'config.yaml feast-and-famine.states.{state_id}'
        if not isinstance(merged['title'], str) or not merged['title'].strip() or len(merged['title']) > 256:
            raise ValueError(f'{label}.title must be 1-256 characters')
        if not isinstance(merged['description'], str) or len(merged['description']) > 2000:
            raise ValueError(f'{label}.description must be at most 2000 characters')
        states[state_id] = StateEmbed(merged['title'], merged['description'], _color(merged['color'], f'{label}.color'))

    return FeastAndFamineSettings(
        show_effects=show_effects,
        mention_owner_on=frozenset(mention_owner_on),
        states=states,
        notify={**DEFAULT_NOTIFY, **notify},
    )


def _fill(template, values):
    '''Replaces {placeholders} without str.format, so other braces in user text stay untouched.'''
    for key, value in values.items():
        template = template.replace('{' + key + '}', str(value))
    return template


def _stateLabel(state):
    if not isinstance(state, dict):
        return 'Unknown'
    name = state.get('name') or state.get('id') or 'Unknown'
    stage = state.get('famine_stage')
    if isinstance(stage, int) and 1 <= stage <= 3:
        return f'{name} (stage {stage})'
    return str(name)


def _isNumber(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _number(value):
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _duration(seconds):
    '''"2h 14m", "6m", "45s"; None for anything that is not a duration.'''
    if not _isNumber(seconds) or seconds < 0:
        return None
    minutes = int(seconds) // 60
    days, hours, minutes = minutes // 1440, minutes % 1440 // 60, minutes % 60
    if days:
        return f'{days}d {hours}h' if hours else f'{days}d'
    if hours:
        return f'{hours}h {minutes}m' if minutes else f'{hours}h'
    return f'{minutes}m' if minutes else f'{int(seconds)}s'


def _mapping(value):
    return value if isinstance(value, dict) else {}


def worldOf(data):
    '''The payload's `world` block.'''
    return _mapping(data.get('world'))


def _stateName(state):
    return str(state.get('name') or state.get('id') or 'Unknown')


def _tierName(tier):
    return str(tier.get('name') or tier.get('id') or 'Unknown')


def _cause(data):
    actor = data.get('actor')
    by = f' by {truncate(actor, 100)}' if actor else ''
    cause = data.get('cause')
    if cause in ('admin-set', 'command'):
        return f'Set{by or " by command"}'
    if cause == 'admin-next':
        return f'Decided{by or " by an operator"}'
    if cause == 'admin-roll':
        return f'Forced{by or " by an operator"}; the world chose where to'
    if cause == 'age':
        return 'Time passing'
    return 'The world itself' + (f' (evaluation forced{by})' if actor else '')


def _effectLines(effects):
    lines = []
    for key, label in (
        ('exhaustion_multiplier', 'Exhaustion'),
        ('nutrition_multiplier', 'Nutrition'),
        ('saturation_multiplier', 'Saturation'),
        ('regeneration_multiplier', 'Regeneration'),
    ):
        value = effects.get(key)
        if _isNumber(value) and value != 1:
            lines.append(f'{label} x{_number(value)}')
    drain = effects.get('hunger_drain_per_minute')
    if _isNumber(drain) and drain > 0:
        lines.append(f'Hunger drain {_number(drain)}/min')
    potions = effects.get('potion_effects')
    for potion in potions if isinstance(potions, list) else []:
        if isinstance(potion, dict) and isinstance(potion.get('effect'), str):
            amplifier = potion.get('amplifier', 0)
            level = amplifier + 1 if isinstance(amplifier, int) else 1
            lines.append(f'{potion["effect"].split(":")[-1].replace("_", " ").title()} {level}')
    return lines


def stateChangedEmbed(settings, data, server_name):
    '''Builds the Discord embed for a faf_state_changed payload.'''
    state = _mapping(worldOf(data).get('state'))
    previous = _mapping(data.get('previous_state'))
    style = settings.embedFor(state.get('id'))
    values = {
        'server': server_name,
        'state': _stateName(state),
        'previous_state': _stateName(previous),
        'stage': state.get('famine_stage', 0),
    }

    lasted = _duration(data.get('previous_state_lasted_seconds'))
    fields = {
        'Server': (server_name, True),
        'State': (_stateLabel(state), True),
        'Previous': (_stateLabel(previous) + (f', lasted {lasted}' if lasted else ''), True),
        'Cause': (_cause(data), True),
    }
    effects = data.get('effects')
    if settings.show_effects and isinstance(effects, dict) and effects:
        lines = _effectLines(effects)
        fields['Effects'] = '\n'.join(lines) if lines else 'No changes from normal hunger.'

    return brandedEmbed(
        _fill(style.title, values),
        fields,
        description=_fill(style.description, values) or None,
        color=style.color,
    )


def _message(data):
    '''What players read in game, if the payload says.'''
    message = data.get('message')
    return truncate(message, 2000) if isinstance(message, str) and message.strip() else None


def tierChangedEmbed(settings, data, server_name):
    '''Balance or Plenty grew older (faf_tier_changed).'''
    world = worldOf(data)
    state = _mapping(world.get('state'))
    fields = {'Previous': (_tierName(_mapping(data.get('previous_tier'))), True), 'Cause': (_cause(data), True)}
    age = _duration(world.get('state_age_seconds'))
    if age:
        fields['Lasted so far'] = (age, True)
    return brandedEmbed(
        f':clock_blue: {_stateName(state)} on {server_name}: {_tierName(_mapping(world.get("tier")))}',
        fields,
        description=_message(data),
        color=settings.embedFor(state.get('id')).color,
    )


def transitionWarningEmbed(settings, data, server_name):
    '''A change is coming (faf_transition_warning). The mod does not say where to, so neither does this.'''
    state = _mapping(worldOf(data).get('state'))
    return brandedEmbed(
        f':triangle_alert_yellow: A change is coming on {server_name}',
        {'Current state': (_stateLabel(state), True)},
        description=_message(data),
        color=settings.embedFor(state.get('id')).color,
    )


def _scourgeName(data):
    scourge = _mapping(data.get('scourge'))
    return truncate(scourge.get('name') or scourge.get('id') or 'A Scourge', 100)


def scourgeEmbed(settings, data, server_name):
    '''A Blight's Scourge comes soon, is there, or was defeated (faf_scourge_*).'''
    event = data.get('event')
    name = _scourgeName(data)
    fields = {}
    if event == SCOURGE_WARNING:
        title = f':triangle_alert_yellow: {name} is coming to {server_name}'
        left = _duration(data.get('seconds_left'))
        if left:
            fields['Arrives in'] = (left, True)
        fields['Where'] = ('The world spawn', True)
    elif event == SCOURGE_APPEARED:
        title = f':triangle_alert_red: {name} has appeared on {server_name}'
        fields['Where'] = ('The world spawn', True)
    else:
        title = f':check: {name} was defeated on {server_name}'
        players = data.get('players')
        names = [str(player) for player in players if player] if isinstance(players, list) else []
        if names:
            fields['Defeated by'] = truncate(discord.utils.escape_markdown(', '.join(names)), 1024)
        if data.get('weapon'):
            fields['Left behind'] = truncate(data['weapon'], 200)
    color = SCOURGE_COLORS.get(_mapping(data.get('scourge')).get('color')) or settings.embedFor('blight').color
    return brandedEmbed(title, fields, description=_message(data), color=color)


def surgeEmbed(settings, data, server_name):
    '''A Blight Surge begins or is over (faf_surge_started, faf_surge_ended).'''
    if data.get('event') == SURGE_STARTED:
        title = f':flame: A Blight Surge begins on {server_name}'
    else:
        title = f':clock_blue: The Blight Surge on {server_name} is over'
    return brandedEmbed(title, {}, description=_message(data), color=settings.embedFor('blight').color)


def bountyEmbed(settings, data, server_name):
    '''A player completed a bounty (faf_bounty_completed).'''
    bounty = _mapping(data.get('bounty'))
    player = discord.utils.escape_markdown(truncate(data.get('player') or 'Somebody', 100))
    return brandedEmbed(
        f':check: Bounty completed on {server_name}',
        {'Player': (player, True), 'Bounty': (truncate(bounty.get('name') or bounty.get('id') or 'Unknown', 200), True)},
        color=settings.embedFor('plenty').color,
    )


def webhookTestEmbed(data, server_name):
    world = worldOf(data)
    fields = {'Server': server_name, 'Current state': _stateLabel(world.get('state'))}
    if isinstance(world.get('tier'), dict):
        fields['Tier'] = _tierName(world['tier'])
    fields['Sent by'] = truncate(data.get('actor') or 'Unknown', 100)
    return brandedEmbed(':check: Feast and Famine test received', fields)


def worldStatusEmbed(settings, answer, server_name):
    '''/<bot-id> faf status: the world right now, as HungerNet knows it (an Answer).'''
    world = answer.world
    if world is None:
        text = (
            'The server has not reported its world in the last minutes. It may be off.' if not answer.live
            else 'The server does not share its world (`feast-and-famine` in HungerSMPLink\'s config.yaml).'
        )
        return brandedEmbed(f':circle_question_yellow: {server_name}', {'Status': text})
    state_id = world.get('state')
    names = {state.get('id'): state.get('name') for state in answer.states if isinstance(state, dict)}
    name = truncate(names.get(state_id) or state_id or 'Unknown', 100)
    fields = {}
    if world.get('tier'):
        fields['Tier'] = (truncate(world['tier'], 100), True)
    age = _duration(world.get('age_seconds'))
    if age:
        fields['Has lasted'] = (age, True)
    if world.get('change_coming') is True:
        fields['Soon'] = ('A change is coming', True)
    if world.get('surge') is True:
        fields['Blight Surge'] = ('Under way', True)
    scourges = world.get('champions')
    if isinstance(scourges, list) and scourges:
        fields['Scourges here'] = truncate(', '.join(map(str, scourges)), 1024)
    if world.get('paused') is True:
        fields['Paused'] = 'Nobody is on the server, so its time stands still.'
    return brandedEmbed(f'{name} on {server_name}', fields or {'State': name}, color=settings.embedFor(state_id).color)


# News

# Event: which `notify` setting it needs (None: always posted), and its embed.
EVENTS = {
    STATE_CHANGED: ('state-changes', stateChangedEmbed),
    TIER_CHANGED: ('tier-changes', tierChangedEmbed),
    TRANSITION_WARNING: ('warnings', transitionWarningEmbed),
    SCOURGE_WARNING: ('scourges', scourgeEmbed),
    SCOURGE_APPEARED: ('scourges', scourgeEmbed),
    SCOURGE_DEFEATED: ('scourges', scourgeEmbed),
    SURGE_STARTED: ('surges', surgeEmbed),
    SURGE_ENDED: ('surges', surgeEmbed),
    BOUNTY_COMPLETED: ('bounties', bountyEmbed),
    WEBHOOK_TEST: (None, lambda settings, data, server_name: webhookTestEmbed(data, server_name)),
}


@dataclass
class News:
    id: int
    at: float
    data: dict


@dataclass
class Answer:
    installed: bool
    live: bool
    states: list
    world: dict | None
    last: int
    news: list


async def fetchFeastAndFamine(session, settings, after=None):
    '''The world of a server's Feast and Famine and its news after `after`; without it, only where the news is at.'''
    data = await request(
        session, settings, '/minecraft/bot/feast-and-famine', None if after is None else {'after': str(after)},
    )
    states, world, last, events = (data.get(key) for key in ('states', 'world', 'last', 'events'))
    if (
        not isinstance(data.get('installed'), bool)
        or not isinstance(last, int)
        or not isinstance(states, list)
        or not isinstance(events, list)
        or not (world is None or isinstance(world, dict))
    ):
        raise unreadable()
    news = []
    for event in events:
        try:
            news.append(News(int(event['id']), datetime.fromisoformat(event['at']).timestamp(), _mapping(event['data'])))
        except (KeyError, TypeError, ValueError) as exc:
            raise unreadable() from exc
    return Answer(data['installed'], data.get('live') is True, states, world, last, news)


class FeastAndFamineNews:
    '''Asks HungerNet for the news of every server that runs Feast and Famine, and posts it.'''

    def __init__(self, bot, found=None):
        '''`found` is called with a server's settings when the mod is seen there for the first time.'''
        self.bot = bot
        self.settings = bot.settings.feast_and_famine
        self.servers = [server for server in bot.settings.servers if getattr(server, 'hungernet', None) is not None]
        self.found = found
        self.installed = set()
        self.clock = time.time
        self._session = None
        self._tasks = []
        self._problems = {}

    async def prepare(self):
        '''Finds out which servers run the mod, so their commands are there from the start.'''
        async def check(server):
            known = await self.bot.database.getFeastAndFamine(server.bot_id)
            installed = known is not None and known['installed']
            try:
                installed = (await asyncio.wait_for(self.ask(server), START_TIMEOUT_SECONDS)).installed
            except (HungerNetUnavailable, asyncio.TimeoutError):
                pass  # As it was; the first poll says what is wrong.
            if installed:
                self.installed.add(server.bot_id)

        await asyncio.gather(*map(check, self.servers))

    def start(self):
        self._tasks = [
            asyncio.create_task(self._run(server), name=f'feast-and-famine-{server.bot_id}') for server in self.servers
        ]

    async def close(self):
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._session is not None:
            await self._session.close()

    async def ask(self, server, after=None):
        if self._session is None:
            self._session = newSession()
        return await fetchFeastAndFamine(self._session, server.hungernet, after)

    async def _run(self, server):
        await self.bot.wait_until_ready()
        while True:
            try:
                working = await self.poll(server)
            except Exception:
                logger.exception('Could not post the Feast and Famine news of %s.', server.name)
                working = False
            await asyncio.sleep(POLL_SECONDS if working else RETRY_SECONDS)

    async def poll(self, server):
        '''Posts what is new on `server`. False when HungerNet could not be asked.'''
        known = await self.bot.database.getFeastAndFamine(server.bot_id)
        while True:
            try:
                answer = await self.ask(server, None if known is None else known['last'])
            except HungerNetUnavailable as exc:
                self._note(server, exc.problem)
                return False
            self._note(server, None)
            for news in answer.news:
                await self._post(server, news)
                # After every one: news is not posted again when the bot stops in between.
                await self.bot.database.setFeastAndFamine(server.bot_id, news.id, answer.installed)
            current = {'last': answer.last, 'installed': answer.installed}
            if current != known:
                await self.bot.database.setFeastAndFamine(server.bot_id, answer.last, answer.installed)
            known = current
            if not answer.news:
                break
        if answer.installed and server.bot_id not in self.installed:
            self.installed.add(server.bot_id)
            logger.info('%s runs Feast and Famine.', server.name)
            if self.found is not None:
                await self.found(server)
        return True

    def _note(self, server, problem):
        '''Logs a problem when it starts, changes or ends, not on every poll.'''
        previous = self._problems.get(server.bot_id)
        if problem is None:
            if self._problems.pop(server.bot_id, None) is not None:
                logger.info('Feast and Famine news of %s: working again.', server.name)
        elif problem.kind != previous:
            self._problems[server.bot_id] = problem.kind
            logger.warning('Feast and Famine news of %s: %s', server.name, problem.text)

    async def _post(self, server, news):
        kind, build = EVENTS.get(news.data.get('event'), (None, None))
        if build is None or (kind is not None and not self.settings.notify[kind]):
            return
        if self.clock() - news.at > NEWS_AGE_SECONDS:
            logger.info('Skipped old Feast and Famine news of %s (%s).', server.name, news.data['event'])
            return
        destinations = await self.bot.database.listServerFafChannels(server.bot_id)
        if not destinations:
            return
        try:
            embed = build(self.settings, news.data, server.display_name or server.name)
        except Exception:
            logger.exception('Could not read Feast and Famine news of %s (%s).', server.name, news.data['event'])
            return
        state = _mapping(worldOf(news.data).get('state'))
        alert_owner = news.data['event'] == STATE_CHANGED and state.get('id') in self.settings.mention_owner_on
        for destination in destinations:
            await self._send(destination['guild_id'], destination['channel_id'], embed, alert_owner)

    async def _send(self, guild_id, channel_id, embed, alert_owner):
        channel = self.bot.get_channel(channel_id)
        try:
            if channel is None:
                channel = await self.bot.fetch_channel(channel_id)
            if not isinstance(channel, discord.abc.Messageable):
                return
            owner_id = (await self.bot.database.getGuildSettings(guild_id)).owner_user_id if alert_owner else None
            await channel.send(
                content=f'<@{owner_id}>' if owner_id else None,
                embed=embed,
                allowed_mentions=discord.AllowedMentions(
                    users=[discord.Object(id=owner_id)] if owner_id else False,
                    roles=False,
                    everyone=False,
                    replied_user=False,
                ),
            )
        except (discord.NotFound, discord.Forbidden):
            logger.warning('Cannot post Feast and Famine news to channel %s of guild %s.', channel_id, guild_id)
        except (discord.DiscordException, aiohttp.ClientError, asyncio.TimeoutError, OSError):
            logger.exception('Could not post Feast and Famine news to channel %s.', channel_id)
