import asyncio
import logging

import discord
import uvicorn
from calagoapi import Panel
from calagoapi.extensions import enable
from discord.ext import commands

from .commands import register_commands
from .config import Settings
from .database import Database
from .embeds import branded_embed, status_emoji
from .github import create_github_app
from .github.dispatcher import GitHubDispatcher
from .webhooks import create_bridge_webhook


logger = logging.getLogger(__name__)


class HungerNetBot(commands.Bot):
    def __init__(self, settings: Settings):
        super().__init__(
            command_prefix='!',
            intents=discord.Intents.default(),
            help_command=None,
        )
        self.settings = settings
        self.database = Database(settings.database_path)
        self.panel = None
        self.server = None
        self.bridge_webhook = None
        self.github_server = None
        self._service_tasks = []
        self._ready_notification_sent = False

    async def setup_hook(self):
        self.settings.posts_directory.mkdir(parents=True, exist_ok=True)
        await self.database.connect()
        enable(
            'minecraft',
            config={
                'bridge_url': self.settings.bridge_url,
                'bridge_token_id': self.settings.bridge_token_id,
                'bridge_token_secret': self.settings.bridge_token_secret,
            },
        )
        self.panel = Panel(
            url=self.settings.panel_url,
            api_key=self.settings.panel_api_key,
            name='HungerNet Panel',
        )
        self.server = await asyncio.to_thread(
            self.panel.minecraft.getServer,
            self.settings.server_id,
            name=self.settings.server_name,
            address=f'{self.settings.server_domain}:{self.settings.server_port}',
            bridge_url=self.settings.bridge_url,
            bridge_token_id=self.settings.bridge_token_id,
            bridge_token_secret=self.settings.bridge_token_secret,
        )

        register_commands(self)
        dispatcher = GitHubDispatcher(self, self.database, self.settings.owner_id)
        github_app = create_github_app(self.settings, dispatcher)
        github_config = uvicorn.Config(
            github_app,
            host=self.settings.webhook_host,
            port=self.settings.github_webhook_port,
            log_config=None,
            access_log=False,
        )
        self.github_server = uvicorn.Server(github_config)
        self.bridge_webhook = create_bridge_webhook(self)
        self._service_tasks = [
            asyncio.create_task(self.github_server.serve(), name='github-webhook-server'),
            asyncio.create_task(self.bridge_webhook.start(), name='bridge-webhook-server'),
        ]

        if self.settings.dev_guild_ids:
            for guild_id in self.settings.dev_guild_ids:
                guild = discord.Object(id=guild_id)
                self.tree.copy_global_to(guild=guild)
                synced = await self.tree.sync(guild=guild)
                logger.info('Synced %d command(s) to development guild %d.', len(synced), guild_id)
        else:
            synced = await self.tree.sync()
            logger.info('Synced %d global command(s).', len(synced))

    async def on_ready(self):
        logger.info('Logged in as %s; connected to %d guild(s).', self.user, len(self.guilds))
        if self._ready_notification_sent:
            return
        self._ready_notification_sent = True
        channel = self.get_channel(self.settings.notification_channel_id)
        if channel is None:
            try:
                channel = await self.fetch_channel(self.settings.notification_channel_id)
            except (discord.NotFound, discord.Forbidden):
                logger.exception('Cannot access the configured notification channel.')
                return
        if isinstance(channel, discord.abc.Messageable):
            await channel.send(
                embed=branded_embed(
                    'HungerNet Bot ready',
                    {
                        'Status': f'{status_emoji(True)} Online',
                        'Commands': f'{len(self.tree.get_commands())} slash commands loaded',
                    },
                )
            )

    async def close(self):
        if self.bridge_webhook is not None:
            await self.bridge_webhook.stop()
        if self.github_server is not None:
            self.github_server.should_exit = True
        if self._service_tasks:
            await asyncio.gather(*self._service_tasks, return_exceptions=True)
        if self.server is not None:
            self.server.closeBridge()
        if self.panel is not None:
            self.panel.close()
        await self.database.close()
        await super().close()
