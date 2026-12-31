import discord
from discord import app_commands

from ..embeds import brandedEmbed
from ..feastandfamine import worldStatusEmbed
from ..hungernet import HungerNetUnavailable
from .common import outsideServer


def registerFeastAndFamineCommands(group, bot, server_config):
    '''Adds `faf` to a server's commands. Only for servers that run the mod.'''
    display_name = server_config.display_name or server_config.name
    faf_group = app_commands.Group(name='faf', description=f'Feast and Famine on {display_name}.')

    @faf_group.command(name='channel', description='Set the Feast and Famine notification channel.')
    @app_commands.describe(channel='Text channel for world-state notifications')
    @app_commands.guild_only()
    async def fafChannel(interaction: discord.Interaction, channel: discord.TextChannel, ephemeral: bool = True):
        if await outsideServer(interaction, ephemeral):
            return
        await bot.database.setServerFafChannel(interaction.guild_id, server_config.bot_id, channel.id)
        await interaction.response.send_message(
            embed=brandedEmbed(':check: Feast and Famine channel updated', {'Server': display_name, 'Channel': channel.mention}),
            ephemeral=ephemeral,
        )

    @faf_group.command(name='clear', description='Clear the Feast and Famine notification channel.')
    @app_commands.guild_only()
    async def clearFafChannel(interaction: discord.Interaction, ephemeral: bool = True):
        if await outsideServer(interaction, ephemeral):
            return
        await bot.database.clearServerFafChannel(interaction.guild_id, server_config.bot_id)
        await interaction.response.send_message(
            embed=brandedEmbed(':undo_blue: Feast and Famine channel cleared', {'Server': display_name}),
            ephemeral=ephemeral,
        )

    @faf_group.command(name='status', description='Show the state of the world right now.')
    async def fafStatus(interaction: discord.Interaction, ephemeral: bool = True):
        await interaction.response.defer(ephemeral=ephemeral, thinking=True)
        try:
            embed = worldStatusEmbed(
                bot.settings.feast_and_famine, await bot.feast_and_famine.ask(server_config), display_name,
            )
        except HungerNetUnavailable as exc:
            embed = brandedEmbed(':circle_alert: Not available', {'Reason': exc.problem.text})
        await interaction.followup.send(embed=embed, ephemeral=ephemeral)

    group.add_command(faf_group)
