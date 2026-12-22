'''Asking HungerNet's API, for the features that need a server's `hungernet` token.'''

import asyncio
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import aiohttp


DEFAULT_API_URL = 'https://api.hungernet.dev/api/v1'
REQUEST_TIMEOUT_SECONDS = 15

_TOKEN_PATTERN = re.compile(r'hnmb_[A-Za-z0-9_-]{16,}')


# Configuration

@dataclass
class HungerNetSettings:
    token: str = field(repr=False)
    api_url: str = DEFAULT_API_URL


def parseHungerNetConfig(value, label):
    '''Validates a server.yaml `hungernet` entry. Missing or false means off; errors never show the token.'''
    if value is None or value is False:
        return None
    if not isinstance(value, dict):
        raise ValueError(f'{label} must be false or a mapping with token')
    unknown = {str(key) for key in value} - {'token', 'api-url'}
    if unknown:
        raise ValueError(f'{label} has unknown settings: {", ".join(sorted(unknown))}')

    token = value.get('token')
    if not isinstance(token, str) or not token.strip() or token == 'CHANGE_ME':
        raise ValueError(f'{label}.token must be the token from HungerNet: Admin > Minecraft > Connect the Discord bot')
    token = token.strip()
    if token.startswith('hnmc_'):
        raise ValueError(f'{label}.token is the token of the Minecraft mod (hnmc_); the bot needs its own (hnmb_)')
    if not _TOKEN_PATTERN.fullmatch(token):
        raise ValueError(f'{label}.token must be the complete token from HungerNet, which starts with hnmb_')

    api_url = value.get('api-url', DEFAULT_API_URL)
    try:
        parts = urlsplit(api_url) if isinstance(api_url, str) else None
        host = parts.hostname if parts else None
    except ValueError:
        host = None
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError(f'{label}.api-url must be a URL such as {DEFAULT_API_URL}')
    if parts.scheme != 'https' and not (parts.scheme == 'http' and host in ('localhost', '127.0.0.1', '::1')):
        raise ValueError(f'{label}.api-url must start with https://, or the token could be read on the way')
    return HungerNetSettings(token=token, api_url=api_url.rstrip('/'))


# Requests

@dataclass
class Problem:
    kind: str
    text: str


class HungerNetUnavailable(Exception):
    def __init__(self, kind, text):
        super().__init__(text)
        self.problem = Problem(kind, text)


def unreadable():
    return HungerNetUnavailable('answer', 'HungerNet sent an answer the bot cannot read.')


def newSession():
    return aiohttp.ClientSession(
        timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_SECONDS),
        headers={'User-Agent': 'HungerNetBot (+https://github.com/HungerNet/Bot)'},
    )


async def request(session, settings, path, params=None):
    '''The JSON object at `path`. Raises HungerNetUnavailable for anything else.'''
    try:
        async with session.get(
            f'{settings.api_url}{path}',
            params=params,
            headers={'Authorization': f'Bearer {settings.token}', 'Accept': 'application/json'},
            allow_redirects=False,  # The token goes to the configured address only.
        ) as response:
            if response.status == 401:
                raise HungerNetUnavailable(
                    'token',
                    'HungerNet refused the token; it may have been replaced. Copy a new one from HungerNet: '
                    'Admin > Minecraft > Connect the Discord bot, put it into server.yaml, and restart the bot.',
                )
            if response.status == 404:
                raise HungerNetUnavailable(
                    'unavailable', 'HungerNet does not know this request (HTTP 404). Its API may need an update.',
                )
            if response.status != 200:
                raise HungerNetUnavailable('unavailable', f'HungerNet answered with HTTP {response.status}.')
            try:
                data = await response.json(content_type=None)
            except ValueError as exc:
                raise unreadable() from exc
    except asyncio.TimeoutError as exc:
        raise HungerNetUnavailable('unavailable', 'HungerNet did not answer in time.') from exc
    except (aiohttp.ClientError, OSError) as exc:
        raise HungerNetUnavailable('unavailable', f'HungerNet could not be reached ({type(exc).__name__}).') from exc
    if not isinstance(data, dict):
        raise unreadable()
    return data
