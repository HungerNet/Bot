import asyncio

import discord
from discord import app_commands
from mapres import res

from ..embeds import brandedEmbed, statusEmoji, truncate
from ..feastandfamine import worldStatusEmbed
from .linkedrole import registerLinkedRoleCommands
from .top import registerTopCommand


async def _authorized(interaction, bot, permission_node):
    return bot.permissions.allows(interaction, permission_node)


async def _deny(interaction, ephemeral=True):
    await interaction.followup.send(
        embed=brandedEmbed(':ban: Access denied', {'Reason': 'You do not have permission to use this command.'}),
        ephemeral=ephemeral,
    )


async def _outsideServer(interaction, ephemeral):
    '''Whether this is a direct message, after telling the user that the command needs a Discord server.'''
    # Discord ignores guild_only on subcommands, so it offers them in direct messages too.
    if interaction.guild_id is not None:
        return False
    await interaction.response.send_message(
        embed=brandedEmbed(':circle_alert: Not available here', {'Reason': 'Use this command in a Discord server.'}),
        ephemeral=ephemeral,
    )
    return True


class PowerControlView(discord.ui.View):
    def __init__(self, bot, server, display_name, permission_node, ephemeral=True):
        super().__init__(timeout=30)
        self.bot = bot
        self.server = server
        self.display_name = display_name
        self.permission_node = permission_node
        self.ephemeral = ephemeral

    async def perform(self, interaction, action):
        await interaction.response.defer(ephemeral=self.ephemeral, thinking=True)
        if not await _authorized(interaction, self.bot, self.permission_node):
            await _deny(interaction, self.ephemeral)
            return
        try:
            await asyncio.to_thread(self.server.powerAction, action)
        except Exception as exc:
            await interaction.followup.send(
                embed=brandedEmbed(':circle_alert: Power action failed', {'Error': truncate(exc, 1000)}),
                ephemeral=self.ephemeral,
            )
            return
        await interaction.followup.send(
            embed=brandedEmbed(':check: Power action sent', {'Server': self.display_name, 'Action': action.title()}),
            ephemeral=self.ephemeral,
        )

    @discord.ui.button(label='Start', emoji=res(':start:'))
    async def startButton(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.perform(interaction, 'start')

    @discord.ui.button(label='Restart', emoji=res(':restart:'))
    async def restartButton(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.perform(interaction, 'restart')

    @discord.ui.button(label='Stop', emoji=res(':stop:'))
    async def stopButton(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.perform(interaction, 'stop')

    @discord.ui.button(label='Terminate', emoji=res(':kill:'))
    async def terminateButton(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.perform(interaction, 'kill')


def _register_power_command(group, bot, server, display_name, power_permission):
    @group.command(name='power', description=f'Open power controls for {display_name}.')
    @app_commands.describe(action='Optional action to perform immediately')
    @app_commands.choices(action=[
        app_commands.Choice(name='Start', value='start'),
        app_commands.Choice(name='Restart', value='restart'),
        app_commands.Choice(name='Stop', value='stop'),
        app_commands.Choice(name='Terminate', value='kill'),
    ])
    async def power(interaction: discord.Interaction, action: app_commands.Choice[str] = None, ephemeral: bool = True):
        await interaction.response.defer(thinking=True, ephemeral=ephemeral)
        if not await _authorized(interaction, bot, power_permission):
            await _deny(interaction, ephemeral)
            return
        if action is None:
            try:
                online = await asyncio.to_thread(server.isOnline)
                status = 'Online' if online else 'Offline'
            except Exception as exc:
                status = f'Unavailable: {truncate(exc, 700)}'
            await interaction.followup.send(
                embed=brandedEmbed(f':circle_power_yellow: {display_name} power', {'Status': status}),
                view=PowerControlView(bot, server, display_name, power_permission, ephemeral),
                ephemeral=ephemeral,
            )
            return
        try:
            await asyncio.to_thread(server.powerAction, action.value)
        except Exception as exc:
            await interaction.followup.send(
                embed=brandedEmbed(':circle_alert: Power action failed', {'Error': truncate(exc, 1000)}),
                ephemeral=ephemeral,
            )
            return
        await interaction.followup.send(
            embed=brandedEmbed(':check: Power action sent', {'Server': display_name, 'Action': action.name}),
            ephemeral=ephemeral,
        )


def _register_server_group(bot, server_config, server):
    display_name = server_config.display_name
    power_permission = f'{server_config.name}.power'
    group = app_commands.Group(name=server_config.name, description=server_config.description)

    @group.command(name='status', description=f'Check {display_name} status.')
    async def status(interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        try:
            server_status = await asyncio.to_thread(server.statusLabel)
        except Exception as exc:
            await interaction.followup.send(
                embed=brandedEmbed(':circle_alert: Status unavailable', {'Error': truncate(exc, 1000)}),
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            embed=brandedEmbed(
                f'{statusEmoji(server_status in {"Online", "HungerBridge reachable"})} {display_name}',
                {'Status': server_status},
            )
        )

    if server_config.minecraft_server:
        @group.command(name='players', description=f'List players on {display_name}.')
        async def players(interaction: discord.Interaction):
            await interaction.response.defer(thinking=True)

            try:
                player_stats = await asyncio.to_thread(server.getPlayerStats)
                players = player_stats.get('players') or []
                names = [discord.utils.escape_markdown(str(player)) for player in players]
                count = player_stats.get('count', len(names))
            except Exception as exc:
                await interaction.followup.send(
                    embed=brandedEmbed(':circle_alert: Players unavailable', {'Error': truncate(exc, 1000)}),
                    ephemeral=True,
                )
                return
            await interaction.followup.send(
                embed=brandedEmbed(
                    f':players: {display_name} players',
                    {'Count': str(count), 'Players': '\n'.join(names) if names else 'No players online.'},
                )
            )

    if server_config.calagoapi_enabled:
        _register_power_command(group, bot, server, display_name, power_permission)

    admin_group = app_commands.Group(name='admin', description=f'Staff controls for {display_name}.')

    @admin_group.command(name='run', description=f'Run a console command on {display_name}.')
    @app_commands.describe(command='Console command to run')
    async def runCommand(interaction: discord.Interaction, command: str, ephemeral: bool = True):
        await interaction.response.defer(thinking=True, ephemeral=ephemeral)
        if not await _authorized(interaction, bot, f'{server_config.name}.admin.run'):
            await _deny(interaction, ephemeral)
            return
        try:
            output = await asyncio.to_thread(server.sendCommand, command, show_console=False)
        except Exception as exc:
            output = f'Error: {exc}'
        await interaction.followup.send(
            embed=brandedEmbed(
                ':terminal_blue: Console command',
                {'Server': display_name, 'Command': f'`{truncate(command, 900)}`', 'Output': f'```\n{truncate(output or "No output", 900)}```'},
            ),
            ephemeral=ephemeral,
        )

    if server_config.minecraft_server:
        @admin_group.command(name='statistics', description=f'Show statistics for {display_name}.')
        async def statistics(interaction: discord.Interaction, ephemeral: bool = True):
            await interaction.response.defer(thinking=True, ephemeral=ephemeral)
            if not await _authorized(interaction, bot, f'{server_config.name}.admin.statistics'):
                await _deny(interaction, ephemeral)
                return
            try:
                stats = await asyncio.to_thread(server.statistics)
            except Exception as exc:
                await interaction.followup.send(
                    embed=brandedEmbed(':circle_alert: Statistics unavailable', {'Error': truncate(exc, 1000)}),
                    ephemeral=ephemeral,
                )
                return

            await interaction.followup.send(
                embed=brandedEmbed(
                        f'{statusEmoji(stats["status"] in {True, "Online", "HungerBridge reachable"})} {display_name} statistics',
                        {key: value for key, value in stats.items() if key != 'status'},
                ),
                ephemeral=ephemeral,
            )

    oxide_id = getattr(server_config, 'oxide_id', None)
    if oxide_id:
        oxide_group = app_commands.Group(name='oxide', description=f'Oxide notifications for {display_name}.')

        @oxide_group.command(name='channel', description='Set the Oxide notification channel.')
        @app_commands.describe(channel='Text channel for Oxide notifications')
        async def oxideChannel(interaction: discord.Interaction, channel: discord.TextChannel, ephemeral: bool = True):
            if await _outsideServer(interaction, ephemeral):
                return
            await bot.database.setServerOxideChannel(interaction.guild_id, getattr(server_config, 'bot_id', server_config.name), channel.id)
            await interaction.response.send_message(
                embed=brandedEmbed(':check: Oxide notification channel updated', {'Server': display_name, 'Channel': channel.mention}),
                ephemeral=ephemeral,
            )

        @oxide_group.command(name='clear', description='Clear the Oxide notification channel.')
        async def clearOxideChannel(interaction: discord.Interaction, ephemeral: bool = True):
            if await _outsideServer(interaction, ephemeral):
                return
            await bot.database.clearServerOxideChannel(interaction.guild_id, getattr(server_config, 'bot_id', server_config.name))
            await interaction.response.send_message(
                embed=brandedEmbed(':undo_blue: Oxide notification channel cleared', {'Server': display_name}),
                ephemeral=ephemeral,
            )

        group.add_command(oxide_group)

    feast_and_famine = getattr(getattr(bot, 'settings', None), 'feast_and_famine', None)
    faf_id = getattr(server_config, 'faf_id', None)
    if faf_id and feast_and_famine is not None and feast_and_famine.enabled:
        faf_group = app_commands.Group(name='faf', description=f'Feast and Famine notifications for {display_name}.')

        @faf_group.command(name='channel', description='Set the Feast and Famine notification channel.')
        @app_commands.describe(channel='Text channel for world-state notifications')
        @app_commands.guild_only()
        async def fafChannel(interaction: discord.Interaction, channel: discord.TextChannel, ephemeral: bool = True):
            if await _outsideServer(interaction, ephemeral):
                return
            await bot.database.setServerFafChannel(interaction.guild_id, getattr(server_config, 'bot_id', server_config.name), channel.id)
            await interaction.response.send_message(
                embed=brandedEmbed(':check: Feast and Famine channel updated', {'Server': display_name, 'Channel': channel.mention}),
                ephemeral=ephemeral,
            )

        @faf_group.command(name='clear', description='Clear the Feast and Famine notification channel.')
        @app_commands.guild_only()
        async def clearFafChannel(interaction: discord.Interaction, ephemeral: bool = True):
            if await _outsideServer(interaction, ephemeral):
                return
            await bot.database.clearServerFafChannel(interaction.guild_id, getattr(server_config, 'bot_id', server_config.name))
            await interaction.response.send_message(
                embed=brandedEmbed(':undo_blue: Feast and Famine channel cleared', {'Server': display_name}),
                ephemeral=ephemeral,
            )

        @faf_group.command(name='status', description='Show the world state the server last reported.')
        async def fafStatus(interaction: discord.Interaction, ephemeral: bool = True):
            record = await bot.database.getFafWorld(getattr(server_config, 'bot_id', server_config.name))
            await interaction.response.send_message(
                embed=worldStatusEmbed(feast_and_famine, record, display_name),
                ephemeral=ephemeral,
            )

        group.add_command(faf_group)

    if getattr(server_config, 'hungernet', None) is not None:
        registerTopCommand(group, server_config)
        if getattr(bot, 'linked_roles', None) is not None:
            registerLinkedRoleCommands(group, bot, server_config)

    group.add_command(admin_group)
    bot.tree.add_command(group)


def registerServerCommands(bot):
    for server_config in bot.settings.servers:
        _register_server_group(bot, server_config, bot.servers[server_config.name])
