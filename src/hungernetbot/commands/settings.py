import discord
from discord import app_commands

from ..embeds import brandedEmbed


def registerSettingsCommands(bot):
    # Discord only honours guild_only on the top-level group, not on its subcommands.
    group = app_commands.Group(
        name='settings',
        description='Configure this Discord server for the bot.',
        guild_only=True,
    )

    @group.command(name='show', description='Show this server’s bot settings.')
    async def show(interaction: discord.Interaction, ephemeral: bool = True):
        settings = await bot.database.getGuildSettings(interaction.guild_id)
        channel = (
            f'<#{settings.notification_channel_id}>'
            if settings.notification_channel_id
            else 'Not configured; notifications will be skipped.'
        )
        owner = (
            f'<@{settings.owner_user_id}>'
            if settings.owner_user_id
            else 'Not configured; critical alerts will mention nobody.'
        )
        embed = brandedEmbed(
            ':settings_red: Server settings',
            {
                'Bot notification channel': channel,
                'Alert owner': owner,
            },
        )
        await interaction.response.send_message(embed=embed, ephemeral=ephemeral)

    @group.command(name='notification-channel', description='Set where bot notifications are sent.')
    @app_commands.describe(channel='Text channel for the bot ready notification')
    async def setNotificationChannel(interaction: discord.Interaction, channel: discord.TextChannel, ephemeral: bool = True):
        await bot.database.setGuildSetting(
            interaction.guild_id,
            'notification_channel_id',
            channel.id,
        )
        await interaction.response.send_message(
            embed=brandedEmbed(':check: Notification channel updated', {'Channel': channel.mention}),
            ephemeral=ephemeral,
        )

    @group.command(name='owner', description='Set the user mentioned in critical alerts for this server.')
    @app_commands.describe(user='User to mention in critical server alerts')
    async def setOwner(interaction: discord.Interaction, user: discord.User, ephemeral: bool = True):
        await bot.database.setGuildSetting(interaction.guild_id, 'owner_user_id', user.id)
        await interaction.response.send_message(
            embed=brandedEmbed(':user_check: Alert owner updated', {'Owner': user.mention}),
            ephemeral=ephemeral,
        )

    @group.command(name='clear', description='Clear one optional setting for this server.')
    @app_commands.describe(setting='Setting to clear')
    @app_commands.choices(setting=[
        app_commands.Choice(name='Notification channel', value='notification_channel_id'),
        app_commands.Choice(name='Alert owner', value='owner_user_id'),
    ])
    async def clear(interaction: discord.Interaction, setting: app_commands.Choice[str], ephemeral: bool = True):
        await bot.database.setGuildSetting(interaction.guild_id, setting.value, None)
        await interaction.response.send_message(
            embed=brandedEmbed(':undo_blue: Setting cleared', {'Setting': setting.name}),
            ephemeral=ephemeral,
        )

    bot.tree.add_command(group)
