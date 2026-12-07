import discord
from discord import app_commands

from ..embeds import brandedEmbed


def registerOxideCommands(bot):
    group = app_commands.Group(name='oxide', description='Configure Oxide notifications.')

    @group.command(name='channel', description='Set where Oxide notifications are sent.')
    @app_commands.describe(channel='Text channel for Oxide notifications')
    @app_commands.guild_only()
    async def setChannel(interaction: discord.Interaction, channel: discord.TextChannel, ephemeral: bool = True):
        await bot.database.setGuildSetting(interaction.guild_id, 'oxide_channel_id', channel.id)
        await interaction.response.send_message(
            embed=brandedEmbed(':check: Oxide notification channel updated', {'Channel': channel.mention}),
            ephemeral=ephemeral,
        )

    bot.tree.add_command(group)