import asyncio

import discord
from discord import app_commands
from mapres import res

from ..embeds import branded_embed, status_emoji, truncate


async def _authorized(interaction, bot):
    settings = await bot.database.get_guild_settings(interaction.guild_id)
    if settings.staff_role_id is None:
        return False
    return any(role.id == settings.staff_role_id for role in interaction.user.roles)


async def _deny(interaction, bot):
    settings = await bot.database.get_guild_settings(interaction.guild_id)
    staff = f'<@&{settings.staff_role_id}>' if settings.staff_role_id else 'STAFF'
    await interaction.followup.send(
        embed=branded_embed(':ban: Access denied', {'Required staff role': staff}),
        ephemeral=True,
    )


class PowerControlView(discord.ui.View):
    def __init__(self, bot, server, display_name):
        super().__init__(timeout=30)
        self.bot = bot
        self.server = server
        self.display_name = display_name

    async def perform(self, interaction, action):
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not await _authorized(interaction, self.bot):
            await _deny(interaction, self.bot)
            return
        try:
            await asyncio.to_thread(self.server.powerAction, action)
        except Exception as exc:
            await interaction.followup.send(
                embed=branded_embed(':circle_alert: Power action failed', {'Error': truncate(exc, 1000)}),
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            embed=branded_embed(':check: Power action sent', {'Server': self.display_name, 'Action': action.title()}),
            ephemeral=True,
        )

    @discord.ui.button(label='Start', emoji=res(':start:'))
    async def start_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.perform(interaction, 'start')

    @discord.ui.button(label='Restart', emoji=res(':restart:'))
    async def restart_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.perform(interaction, 'restart')

    @discord.ui.button(label='Stop', emoji=res(':stop:'))
    async def stop_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.perform(interaction, 'stop')

    @discord.ui.button(label='Terminate', emoji=res(':kill:'))
    async def terminate_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.perform(interaction, 'kill')


def _register_server_group(bot, server_config, server):
    display_name = server_config.display_name
    group = app_commands.Group(name=server_config.name, description=server_config.description)

    @group.command(name='status', description=f'Check {display_name} status.')
    async def status(interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        try:
            online = await asyncio.to_thread(server.isOnline)
        except Exception as exc:
            await interaction.followup.send(
                embed=branded_embed(':circle_alert: Status unavailable', {'Error': truncate(exc, 1000)}),
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            embed=branded_embed(f'{status_emoji(online)} {display_name}', {'Status': 'Online' if online else 'Offline'})
        )

    if server_config.minecraft_server:
        @group.command(name='players', description=f'List players on {display_name}.')
        async def players(interaction: discord.Interaction):
            await interaction.response.defer(thinking=True)

            def read_players():
                count = server.bridge.getPlayerCount()
                result = server.bridge.getPlayers()
                if isinstance(result, dict):
                    result = result.get('players', [])
                if isinstance(result, list):
                    names = [
                        player.get('name', str(player)) if isinstance(player, dict) else str(player)
                        for player in result
                    ]
                else:
                    names = [str(result)] if result else []
                return count, names

            try:
                count, names = await asyncio.to_thread(read_players)
            except Exception as exc:
                await interaction.followup.send(
                    embed=branded_embed(':circle_alert: Players unavailable', {'Error': truncate(exc, 1000)}),
                    ephemeral=True,
                )
                return
            await interaction.followup.send(
                embed=branded_embed(
                    f':players: {display_name} players',
                    {'Count': str(count), 'Players': '\n'.join(names) if names else 'No players online.'},
                )
            )

    @group.command(name='power', description=f'Open power controls for {display_name}.')
    @app_commands.describe(action='Optional action to perform immediately')
    @app_commands.choices(action=[
        app_commands.Choice(name='Start', value='start'),
        app_commands.Choice(name='Restart', value='restart'),
        app_commands.Choice(name='Stop', value='stop'),
        app_commands.Choice(name='Terminate', value='kill'),
    ])
    async def power(interaction: discord.Interaction, action: app_commands.Choice[str] = None):
        await interaction.response.defer(thinking=True, ephemeral=True)
        if not await _authorized(interaction, bot):
            await _deny(interaction, bot)
            return
        if action is None:
            try:
                online = await asyncio.to_thread(server.isOnline)
                status = 'Online' if online else 'Offline'
            except Exception as exc:
                status = f'Unavailable: {truncate(exc, 700)}'
            await interaction.followup.send(
                embed=branded_embed(f':circle_power_yellow: {display_name} power', {'Status': status}),
                view=PowerControlView(bot, server, display_name),
                ephemeral=True,
            )
            return
        try:
            await asyncio.to_thread(server.powerAction, action.value)
        except Exception as exc:
            await interaction.followup.send(
                embed=branded_embed(':circle_alert: Power action failed', {'Error': truncate(exc, 1000)}),
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            embed=branded_embed(':check: Power action sent', {'Server': display_name, 'Action': action.name}),
            ephemeral=True,
        )

    admin_group = app_commands.Group(name='admin', description=f'Staff controls for {display_name}.')

    @admin_group.command(name='run', description=f'Run a console command on {display_name}.')
    @app_commands.describe(command='Console command to run')
    async def run_command(interaction: discord.Interaction, command: str):
        await interaction.response.defer(thinking=True, ephemeral=True)
        if not await _authorized(interaction, bot):
            await _deny(interaction, bot)
            return
        try:
            output = await asyncio.to_thread(server.sendCommand, command, show_console=False)
        except Exception as exc:
            output = f'Error: {exc}'
        await interaction.followup.send(
            embed=branded_embed(
                ':terminal_blue: Console command',
                {'Server': display_name, 'Command': f'`{truncate(command, 900)}`', 'Output': f'```\n{truncate(output or "No output", 900)}```'},
            ),
            ephemeral=True,
        )

    if server_config.minecraft_server:
        @admin_group.command(name='statistics', description=f'Show statistics for {display_name}.')
        async def statistics(interaction: discord.Interaction):
            await interaction.response.defer(thinking=True, ephemeral=True)
            if not await _authorized(interaction, bot):
                await _deny(interaction, bot)
                return

            def read_statistics():
                server.refresh()
                return {
                    'status': server.getStatus(),
                    'RAM': server.getRAM(gb=True),
                    'CPU': server.getCPU(),
                    'Disk': server.getDisk(gb=True),
                    'Network in': server.getNetworkIn(),
                    'Network out': server.getNetworkOut(),
                    'Uptime': server.getUptime(formatted=True),
                    'TPS': server.bridge.getTPS('1m'),
                }

            try:
                stats = await asyncio.to_thread(read_statistics)
            except Exception as exc:
                await interaction.followup.send(
                    embed=branded_embed(':circle_alert: Statistics unavailable', {'Error': truncate(exc, 1000)}),
                    ephemeral=True,
                )
                return

            await interaction.followup.send(
                embed=branded_embed(
                    f':statistics: {display_name} statistics',
                    {
                        f'{status_emoji(stats["status"] == "running")} Status': stats['status'],
                        ':statistics: CPU': f"{stats['CPU']}%",
                        'RAM': f"{stats['RAM']} GiB",
                        'Disk': f"{stats['Disk']} GiB",
                        'Network': f"In {stats['Network in']} MiB · Out {stats['Network out']} MiB",
                        'Uptime': str(stats['Uptime']),
                        'TPS (1m)': str(stats['TPS']),
                    },
                ),
                ephemeral=True,
            )

    group.add_command(admin_group)
    bot.tree.add_command(group)


def register_server_commands(bot):
    for server_config in bot.settings.servers:
        _register_server_group(bot, server_config, bot.servers[server_config.name])
