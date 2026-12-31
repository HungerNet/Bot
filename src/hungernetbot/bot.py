import asyncio
import logging

import discord
from calagoapi import Panel, Server
from calagoapi.extensions import enable
from calagoapi_minecraft import MinecraftServer
from discord.ext import commands
from hungerbridge import BridgeClient

from .commands import registerCommands
from .commands.feastandfamine import registerFeastAndFamineCommands
from .settings import SettingsManager
from .database import Database
from .embeds import brandedEmbed, statusEmoji
from .feastandfamine import FeastAndFamineNews
from .github import createGithubRouter
from .github.dispatcher import GitHubDispatcher
from .linkedrole import LinkedRoles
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
        self.linked_roles = None
        self.feast_and_famine = None
        self._webhook_task = None
        self._panel_check_task = None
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
            self.bot_server = Server(self.panel, self.settings.bot_server_id, 'HungerNet Bot')
        for server_config in self.settings.servers:
            if server_config.calagoapi_enabled:
                # Built without contacting the panel, so the bot can start while it is down.
                name = server_config.display_name or server_config.description
                if server_config.minecraft_server:
                    panel_server = MinecraftServer(
                        self.panel,
                        server_config.server_id,
                        name,
                        address=f'{server_config.server_ip}:{server_config.server_port}',
                        bridge_url=server_config.bridge_url,
                        bridge_token_id=server_config.bridge_token_id,
                        bridge_token_secret=server_config.bridge_token_secret,
                    )
                else:
                    panel_server = Server(self.panel, server_config.server_id, name)
                runtime = ServerRuntime(server_config, panel_server=panel_server)
            else:
                bridge_client = BridgeClient(
                    server_config.bridge_url,
                    token_id=server_config.bridge_token_id,
                    token_secret=server_config.bridge_token_secret,
                )
                runtime = ServerRuntime(server_config, bridge_client=bridge_client)
            self.servers[server_config.name] = runtime

        if any(server_config.hungernet is not None for server_config in self.settings.servers):
            self.linked_roles = LinkedRoles(self)
            self.feast_and_famine = FeastAndFamineNews(self, found=self._addFeastAndFamineCommands)
            await self.feast_and_famine.prepare()

        registerCommands(self)
        dispatcher = GitHubDispatcher(self, self.database)
        self.bridge_webhook = createBridgeWebhook(self)
        self.bridge_webhook.app.include_router(createGithubRouter(self.settings, dispatcher))
        self._webhook_task = asyncio.create_task(self.bridge_webhook.start(), name='webhook-server')
        self._panel_check_task = asyncio.create_task(self._checkPanelServers(), name='panel-check')
        if self.linked_roles is not None:
            self.linked_roles.start()

        await _syncCommands(self.tree, self.settings.dev_guild_ids)
        if self.feast_and_famine is not None:
            self.feast_and_famine.start()

    async def _addFeastAndFamineCommands(self, server_config):
        '''For a server that got the mod while the bot is running. If it loses it, they go at the next start.'''
        guilds = [discord.Object(id=guild_id) for guild_id in self.settings.dev_guild_ids] or [None]
        # The development guilds share one group with each other.
        group = self.tree.get_command(server_config.name, guild=guilds[0])
        if group is None or group.get_command('faf') is not None:
            return
        registerFeastAndFamineCommands(group, self, server_config)
        try:
            for guild in guilds:
                await self.tree.sync(guild=guild)
        except discord.HTTPException:
            logger.exception('Could not add the faf commands of %s; they come with the next start.', server_config.name)

    async def _checkPanelServers(self):
        '''Warns about panel servers that cannot be loaded, such as a mistyped server-id.'''
        panel_servers = [self.bot_server, *(server.panel_server for server in self.servers.values())]
        for server in panel_servers:
            if server is None:
                continue
            try:
                await asyncio.to_thread(server.refreshDetails)
            except Exception as exc:
                logger.warning(
                    'Could not load %s from the panel; its commands will fail until this is resolved: %s',
                    server.name,
                    exc,
                )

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
        if self._panel_check_task is not None:
            self._panel_check_task.cancel()
        if self.linked_roles is not None:
            await self.linked_roles.close()
        if self.feast_and_famine is not None:
            await self.feast_and_famine.close()
        for server in self.servers.values():
            server.close()
        if self.panel is not None:
            self.panel.close()
        await self.database.close()
        await super().close()
