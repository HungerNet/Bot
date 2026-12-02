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
    def __init__(self, bot):
        super().__init__(timeout=30)
        self.bot = bot

    async def perform(self, interaction, action):
        await interaction.response.defer(ephemeral=True, thinking=True)
        if not await _authorized(interaction, self.bot):
            await _deny(interaction, self.bot)
            return
        try:
            await asyncio.to_thread(self.bot.server.powerAction, action)
        except Exception as exc:
            await interaction.followup.send(
                embed=branded_embed(':circle_alert: Power action failed', {'Error': truncate(exc, 1000)}),
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            embed=branded_embed(':check: Power action sent', {'Action': action.title()}),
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


def register_server_commands(bot):
    server_group = app_commands.Group(name='server', description='Check and manage the configured Minecraft server.')
    admin_group = app_commands.Group(name='admin', description='Staff server controls.')

    @server_group.command(name='status', description='Check the configured server status.')
    async def status(interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)
        try:
            online = await asyncio.to_thread(bot.server.isOnline)
        except Exception as exc:
            await interaction.followup.send(
                embed=branded_embed(':circle_alert: Status unavailable', {'Error': truncate(exc, 1000)}),
                ephemeral=True,
            )
            return
        label = 'Online' if online else 'Offline'
        await interaction.followup.send(
            embed=branded_embed(
                f'{status_emoji(online)} {bot.settings.server_name}',
                {'Status': label},
            )
        )

    @server_group.command(name='players', description='List online players on the server.')
    async def players(interaction: discord.Interaction):
        await interaction.response.defer(thinking=True)

        def read_players():
            count = bot.server.bridge.getPlayerCount()
            result = bot.server.bridge.getPlayers()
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
        output_text = '\n'.join(names) if names else 'No players online.'
        player_icon = res(':players:')
        await interaction.followup.send(
            embed=branded_embed(
                f'{player_icon} {bot.settings.server_name} players',
                {'Count': str(count), 'Players': output_text},
            )
        )

    @admin_group.command(name='run', description='Run a command on the Minecraft server.')
    @app_commands.describe(command='Console command to run')
    async def run_command(interaction: discord.Interaction, command: str):
        await interaction.response.defer(thinking=True, ephemeral=True)
        if not await _authorized(interaction, bot):
            await _deny(interaction, bot)
            return
        try:
            output = await asyncio.to_thread(bot.server.sendCommand, command, show_console=True)
        except Exception as exc:
            output = f'Error: {exc}'
        output_text = truncate(output or 'No output', 900)
        await interaction.followup.send(
            embed=branded_embed(
                ':terminal_blue: Console command',
                {'Command': f'`{truncate(command, 900)}`', 'Output': f'```\n{output_text}```'},
            ),
            ephemeral=True,
        )

    @admin_group.command(name='power', description='Open server power controls or run a specific action.')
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
                online = await asyncio.to_thread(bot.server.isOnline)
                status = 'Online' if online else 'Offline'
            except Exception as exc:
                status = f'Unavailable: {truncate(exc, 700)}'
            power_icon = res(':circle_power_yellow:')
            await interaction.followup.send(
                embed=branded_embed(f'{power_icon} {bot.settings.server_name} power', {'Status': status}),
                view=PowerControlView(bot),
                ephemeral=True,
            )
            return
        try:
            await asyncio.to_thread(bot.server.powerAction, action.value)
        except Exception as exc:
            await interaction.followup.send(
                embed=branded_embed(':circle_alert: Power action failed', {'Error': truncate(exc, 1000)}),
                ephemeral=True,
            )
            return
        await interaction.followup.send(
            embed=branded_embed(':check: Power action sent', {'Action': action.name}),
            ephemeral=True,
        )

    @admin_group.command(name='statistics', description='Show server resource and Minecraft statistics.')
    async def statistics(interaction: discord.Interaction):
        await interaction.response.defer(thinking=True, ephemeral=True)
        if not await _authorized(interaction, bot):
            await _deny(interaction, bot)
            return

        def read_statistics():
            bot.server.refresh()
            return {
                'status': bot.server.getStatus(),
                'RAM': bot.server.getRAM(gb=True),
                'CPU': bot.server.getCPU(),
                'Disk': bot.server.getDisk(gb=True),
                'Network in': bot.server.getNetworkIn(),
                'Network out': bot.server.getNetworkOut(),
                'Uptime': bot.server.getUptime(formatted=True),
                'TPS': bot.server.bridge.getTPS('1m'),
            }

        try:
            stats = await asyncio.to_thread(read_statistics)
        except Exception as exc:
            await interaction.followup.send(
                embed=branded_embed(':circle_alert: Statistics unavailable', {'Error': truncate(exc, 1000)}),
                ephemeral=True,
            )
            return

        status_icon = status_emoji(stats['status'] == 'running')
        statistics_icon = res(':statistics:')
        cpu = stats['CPU']
        ram = stats['RAM']
        disk = stats['Disk']
        network_in = stats['Network in']
        network_out = stats['Network out']
        fields = {
            f'{status_icon} Status': stats['status'],
            f'{statistics_icon} CPU': f'{cpu}%',
            'RAM': f'{ram} GiB',
            'Disk': f'{disk} GiB',
            'Network': f'In {network_in} MiB · Out {network_out} MiB',
            'Uptime': str(stats['Uptime']),
            'TPS (1m)': str(stats['TPS']),
        }
        await interaction.followup.send(
            embed=branded_embed(f'{statistics_icon} {bot.settings.server_name} statistics', fields),
            ephemeral=True,
        )

    server_group.add_command(admin_group)
    bot.tree.add_command(server_group)
