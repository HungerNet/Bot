import logging
import math
import re
import time
from collections import OrderedDict
from dataclasses import dataclass, field

import discord
import yaml

from .embeds import HUNGERNET_COLOR, brandedEmbed, truncate


logger = logging.getLogger(__name__)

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
    enabled: bool = False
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


def migrateFeastAndFamineConfig(path):
    '''Renames `notify.champions` in config.yaml, which Feast and Famine 1.0-dev.13 calls Scourges. Nothing else changes.'''
    with open(path, encoding='utf-8', newline='') as file:
        text = file.read()

    def notify(content):
        return _mapping(_mapping(_mapping(yaml.safe_load(content)).get('feast-and-famine')).get('notify'))

    old = notify(text)
    if 'champions' not in old or 'scourges' in old:
        return
    keys = list(re.finditer(r'''(?m)^(?![ \t]*\#).*?(?<![\w-])(champions)["']?[ \t]*:''', text))
    for key in keys:
        new = text[:key.start(1)] + 'scourges' + text[key.end(1):]
        if notify(new) == {('scourges' if name == 'champions' else name): wanted for name, wanted in old.items()}:
            with open(path, 'w', encoding='utf-8', newline='') as file:
                file.write(new)
            logger.info('config.yaml feast-and-famine.notify.champions is now called scourges')
            return


def parseFeastAndFamineConfig(value):
    '''Validates config.yaml `feast-and-famine`: false (default) or a mapping with `enabled`.'''
    if value is None or value is False:
        return FeastAndFamineSettings(enabled=False)
    if not isinstance(value, dict):
        raise ValueError('config.yaml feast-and-famine must be false or a mapping')

    enabled = value.get('enabled', False)
    if not isinstance(enabled, bool):
        raise ValueError('config.yaml feast-and-famine.enabled must be true or false')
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
        enabled=enabled,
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
    '''The payload's `world` block. Schema 1 (mod 1.0-dev.2 and older) kept `state` at the top level.'''
    world = data.get('world')
    if isinstance(world, dict):
        return world
    return {'state': data.get('state')}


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
    return brandedEmbed(':check: Feast and Famine webhook received', fields)


def worldStatusEmbed(settings, record, server_name):
    '''/<bot-id> faf status: the world as the server last reported it (a Database.getFafWorld record).'''
    if record is None:
        return brandedEmbed(
            f':circle_question_yellow: {server_name}',
            {'Status': 'This server has not reported its world yet. `/faf debug webhook` in game sends a test.'},
        )
    world = record['world']
    state = _mapping(world.get('state'))
    fields = {'State': (_stateLabel(state), True)}
    if isinstance(world.get('tier'), dict):
        fields['Tier'] = (_tierName(world['tier']), True)
    age = _duration(world.get('state_age_seconds'))
    if age:
        fields['Had lasted'] = (age, True)
    if world.get('pending') is True:
        fields['Pending'] = ('A change was coming', True)
    fields['Reported'] = (f'<t:{int(record["updated_at"])}:R>', True)
    return brandedEmbed(
        f'{_stateName(state)} on {server_name}',
        fields,
        color=settings.embedFor(state.get('id')).color,
    )


class _RecentEvents:
    '''Remembers event ids, because the mod sends an event again when a response is lost.'''

    def __init__(self, limit=256):
        self._limit = limit
        self._ids = OrderedDict()

    def isRepeat(self, event_id):
        if not isinstance(event_id, str) or not event_id:
            return False
        if event_id in self._ids:
            return True
        self._ids[event_id] = None
        if len(self._ids) > self._limit:
            self._ids.popitem(last=False)
        return False

    def forget(self, event_id):
        self._ids.pop(event_id, None)


def registerFeastAndFamineHandlers(server, bot):
    '''Registers Feast and Famine event handlers on the shared HungerCore WebhookServer.

    Only called when `feast-and-famine.enabled` is true; otherwise these events are ignored.
    '''
    settings = bot.settings.feast_and_famine
    recent = _RecentEvents()

    def resolveServer(data):
        faf_id = data.get('faf_id')
        if not isinstance(faf_id, str):
            return None
        for configured in bot.settings.servers:
            if getattr(configured, 'faf_id', None) == faf_id:
                return configured
        return None

    async def handle(data, build_embed, notify=True, alert_owner=False):
        '''Stores the reported world and, with `notify`, posts the embed to every configured channel.'''
        configured_server = resolveServer(data)
        if configured_server is None:
            logger.info('Ignoring Feast and Famine event for unknown faf-id %r.', data.get('faf_id'))
            return 0
        if recent.isRepeat(data.get('event_id')):
            logger.info('Ignoring repeated Feast and Famine event %s.', data['event_id'])
            return 0
        try:
            return await post(configured_server, data, build_embed, notify, alert_owner)
        except Exception:
            recent.forget(data.get('event_id'))  # the mod tries again
            raise

    async def post(configured_server, data, build_embed, notify, alert_owner):
        world = worldOf(data)
        if isinstance(world.get('state'), dict):
            await bot.database.setFafWorld(configured_server.bot_id, world, event=data.get('event'), updated_at=time.time())
        if not notify:
            return 0

        server_name = configured_server.display_name or configured_server.name
        embed = build_embed(server_name)
        destinations = await bot.database.listServerFafChannels(configured_server.bot_id)
        sent = 0
        for destination in destinations:
            guild_id = destination['guild_id']
            channel_id = destination['channel_id']
            channel = bot.get_channel(channel_id)
            if channel is None:
                try:
                    channel = await bot.fetch_channel(channel_id)
                except (discord.NotFound, discord.Forbidden):
                    logger.warning(
                        'Cannot access Feast and Famine notification channel %s for guild %s.',
                        channel_id,
                        guild_id,
                    )
                    continue
            if not isinstance(channel, discord.abc.Messageable):
                continue

            owner_id = None
            if alert_owner:
                owner_id = (await bot.database.getGuildSettings(guild_id)).owner_user_id
            mentions = discord.AllowedMentions(
                users=[discord.Object(id=owner_id)] if owner_id else False,
                roles=False,
                everyone=False,
                replied_user=False,
            )
            try:
                await channel.send(
                    content=f'<@{owner_id}>' if owner_id else None,
                    embed=embed,
                    allowed_mentions=mentions,
                )
                sent += 1
            except (discord.Forbidden, discord.HTTPException):
                logger.exception('Could not send Feast and Famine notification to channel %s.', channel_id)
        return sent

    async def stateChanged(data):
        state = _mapping(worldOf(data).get('state'))
        await handle(
            data,
            lambda server_name: stateChangedEmbed(settings, data, server_name),
            notify=settings.notify['state-changes'],
            alert_owner=state.get('id') in settings.mention_owner_on,
        )

    async def tierChanged(data):
        await handle(
            data,
            lambda server_name: tierChangedEmbed(settings, data, server_name),
            notify=settings.notify['tier-changes'],
        )

    async def transitionWarning(data):
        await handle(
            data,
            lambda server_name: transitionWarningEmbed(settings, data, server_name),
            notify=settings.notify['warnings'],
        )

    async def scourge(data):
        await handle(data, lambda server_name: scourgeEmbed(settings, data, server_name), notify=settings.notify['scourges'])

    async def surge(data):
        await handle(data, lambda server_name: surgeEmbed(settings, data, server_name), notify=settings.notify['surges'])

    async def bounty(data):
        await handle(data, lambda server_name: bountyEmbed(settings, data, server_name), notify=settings.notify['bounties'])

    async def webhookTest(data):
        await handle(data, lambda server_name: webhookTestEmbed(data, server_name))

    server.addHandler(STATE_CHANGED, stateChanged)
    server.addHandler(TIER_CHANGED, tierChanged)
    server.addHandler(TRANSITION_WARNING, transitionWarning)
    for event in (SCOURGE_WARNING, SCOURGE_APPEARED, SCOURGE_DEFEATED):
        server.addHandler(event, scourge)
    for event in (SURGE_STARTED, SURGE_ENDED):
        server.addHandler(event, surge)
    server.addHandler(BOUNTY_COMPLETED, bounty)
    server.addHandler(WEBHOOK_TEST, webhookTest)
