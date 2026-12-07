import asyncio
import logging

import discord
from discord import app_commands

from ..embeds import brandedEmbed, truncate


logger = logging.getLogger(__name__)


class RestartConfirmationView(discord.ui.View):
    def __init__(self, bot, requester_id, ephemeral=True):
        super().__init__(timeout=45)
        self.bot = bot
        self.requester_id = requester_id
        self.ephemeral = ephemeral

    async def interaction_check(self, interaction):
        if interaction.user.id != self.requester_id:
            await interaction.response.send_message(
                'Only the administrator who requested this restart can confirm it.',
                ephemeral=self.ephemeral,
            )
            return False
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                'Discord Administrator permission is required to restart the bot.',
                ephemeral=self.ephemeral,
            )
            return False
        return True

    @discord.ui.button(label='Restart bot', style=discord.ButtonStyle.danger)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.bot.bot_server is None:
            await interaction.response.edit_message(
                content='Restart is not configured. Set `bot.server-id` in `config.yaml` and restart the bot.',
                embed=None,
                view=None,
            )
            return

        await interaction.response.edit_message(
            content='Restart requested. The bot may disconnect briefly.',
            embed=None,
            view=None,
        )
        asyncio.create_task(self._restart(interaction))

    @discord.ui.button(label='Cancel', style=discord.ButtonStyle.secondary)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(content='Restart cancelled.', embed=None, view=None)

    async def _restart(self, interaction):
        await asyncio.sleep(1)
        try:
            await asyncio.to_thread(self.bot.bot_server.restart)
        except Exception as exc:
            logger.exception('Could not restart the bot server.')
            try:
                await interaction.followup.send(
                    embed=brandedEmbed(':circle_alert: Restart failed', {'Error': truncate(exc, 1000)}),
                    ephemeral=self.ephemeral,
                )
            except discord.HTTPException:
                logger.warning('Could not report the failed restart request to Discord.')


def registerRestartCommand(bot):
    @bot.tree.command(name='restart', description='Restart the HungerNet Bot container.')
    @app_commands.guild_only()
    async def restart(interaction: discord.Interaction, ephemeral: bool = True):
        if not interaction.user.guild_permissions.administrator:
            await interaction.response.send_message(
                'Discord Administrator permission is required to restart the bot.',
                ephemeral=ephemeral,
            )
            return

        if bot.bot_server is None:
            await interaction.response.send_message(
                'Restart is not configured. Set `bot.server-id` in `config.yaml` and restart the bot.',
                ephemeral=ephemeral,
            )
            return

        await interaction.response.send_message(
            embed=brandedEmbed(
                'Restart HungerNet Bot?',
                {'Impact': 'The bot will briefly disconnect from every Discord server it serves.'},
            ),
            view=RestartConfirmationView(bot, interaction.user.id, ephemeral),
            ephemeral=ephemeral,
        )