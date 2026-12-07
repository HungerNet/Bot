import asyncio
import logging

import discord
from calagoapi import Panel
from calagoapi.extensions import enable
from discord.ext import commands
from hungerbridge import BridgeClient

from .commands import registerCommands
from .settings import SettingsManager
from .database import Database
from .embeds import brandedEmbed, statusEmoji
from .github import createGithubRouter
from .github.dispatcher import GitHubDispatcher
from .permissions import PermissionCommandTree, PermissionManager
from .serverbackend import ServerRuntime
from .webhooks import createBridgeWebhook


logger = logging.getLogger(__name__)


async def _syncCommands(tree, dev_guild_ids):
    if not dev_guild_ids:
        synced = await tree.sync()
        logger.info('Synced %d global command(s).', len(synced))
        return

    for guild_id in dev_guild_ids:
        guild = discord.Object(id=guild_id)
        tree.copy_global_to(guild=guild)
        synced = await tree.sync(guild=guild)
        logger.info('Synced %d command(s) to development guild %d.', len(synced), guild_id)

    tree.clear_commands(guild=None)
    await tree.sync()
    logger.info('Cleared global commands while development-guild sync is enabled.')


class HungerNetBot(commands.Bot):
    def __init__(self, settings: SettingsManager):
        super().__init__(
            command_prefix='!',
            intents=discord.Intents.default(),
            helpCommand=None,
            tree_cls=PermissionCommandTree,
        )
        self.settings = settings
        self.permissions = PermissionManager(settings.permissions_path)
        self.database = Database(settings.database_path)
        self.panel = None
        self.bot_server = None
        self.servers = {}
        self.bridge_webhook = None
        self._webhook_task = None
        self._ready_notification_sent = False

    async def setup_hook(self):
        self.settings.posts_directory.mkdir(parents=True, exist_ok=True)
        await self.database.connect()
        if self.settings.calagoapi_enabled:
            enable('minecraft')
            self.panel = Panel(
                url=self.settings.panel_url,
                api_key=self.settings.panel_api_key,
                name='HungerNet Panel',
            )
        if self.settings.bot_server_id is not None and self.panel is not None:
            self.bot_server = await asyncio.to_thread(
                self.panel.servers.getServer,
                self.settings.bot_server_id,
                name='HungerNet Bot',
            )
        for server_config in self.settings.servers:
            if server_config.calagoapi_enabled:
                if server_config.minecraft_server:
                    address = f'{server_config.server_ip}:{server_config.server_port}'
                    panel_server = await asyncio.to_thread(
                        self.panel.minecraft.getServer,
                        server_config.server_id,
                        name=server_config.display_name or server_config.description,
                        address=address,
                        bridge_url=server_config.bridge_url,
                        bridge_token_id=server_config.bridge_token_id,
                        bridge_token_secret=server_config.bridge_token_secret,
                    )
                else:
                    panel_server = await asyncio.to_thread(
                        self.panel.servers.getServer,
                        server_config.server_id,
                        name=server_config.display_name or server_config.description,
                    )
                runtime = ServerRuntime(server_config, panel_server=panel_server)
            else:
                bridge_client = BridgeClient(
                    server_config.bridge_url,
                    token_id=server_config.bridge_token_id,
                    token_secret=server_config.bridge_token_secret,
                )
                runtime = ServerRuntime(server_config, bridge_client=bridge_client)
            self.servers[server_config.name] = runtime

        registerCommands(self)
        dispatcher = GitHubDispatcher(self, self.database)
        self.bridge_webhook = createBridgeWebhook(self)
        self.bridge_webhook.app.include_router(createGithubRouter(self.settings, dispatcher))
        self._webhook_task = asyncio.create_task(self.bridge_webhook.start(), name='webhook-server')

        await _syncCommands(self.tree, self.settings.dev_guild_ids)

    async def on_ready(self):
        logger.info('Logged in as %s; connected to %d guild(s).', self.user, len(self.guilds))
        if self._ready_notification_sent:
            return
        self._ready_notification_sent = True
        for guild in self.guilds:
            settings = await self.database.getGuildSettings(guild.id)
            if settings.notification_channel_id is None:
                continue
            channel = self.get_channel(settings.notification_channel_id)
            if channel is None:
                try:
                    channel = await self.fetch_channel(settings.notification_channel_id)
                except (discord.NotFound, discord.Forbidden):
                    logger.warning(
                        'Cannot access notification channel %s for guild %s.',
                        settings.notification_channel_id,
                        guild.id,
                    )
                    continue
            if isinstance(channel, discord.abc.Messageable):
                command_scope = (
                    discord.Object(id=self.settings.dev_guild_ids[0])
                    if self.settings.dev_guild_ids
                    else None
                )
                await channel.send(
                    embed=brandedEmbed(
                        'HungerNet Bot ready',
                        {
                            'Status': f'{statusEmoji(True)} Online',
                            'Commands': f'{len(self.tree.get_commands(guild=command_scope))} slash commands loaded',
                        },
                    )
                )

    async def close(self):
        if self.bridge_webhook is not None:
            await self.bridge_webhook.stop()
        if self._webhook_task is not None:
            await asyncio.gather(self._webhook_task, return_exceptions=True)
        for server in self.servers.values():
            server.close()
        if self.panel is not None:
            self.panel.close()
        await self.database.close()
        await super().close()
