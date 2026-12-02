import discord
from discord import app_commands

from ..embeds import branded_embed


async def _require_manage_server(interaction):
    if interaction.guild is None or not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            embed=branded_embed(':ban: Access denied', {'Reason': 'Manage Server permission is required.'}),
            ephemeral=True,
        )
        return False
    return True


def register_settings_commands(bot):
    group = app_commands.Group(name='settings', description='Configure this Discord server for the bot.')

    @group.command(name='show', description='Show this server’s bot settings.')
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def show(interaction: discord.Interaction):
        if not await _require_manage_server(interaction):
            return
        settings = await bot.database.get_guild_settings(interaction.guild_id)
        staff = f'<@&{settings.staff_role_id}>' if settings.staff_role_id else 'STAFF'
        channel = (
            f'<#{settings.notification_channel_id}>'
            if settings.notification_channel_id
            else 'Not configured; notifications will be skipped.'
        )
        owner = f'<@{settings.owner_user_id}>' if settings.owner_user_id else 'OWNER'
        embed = branded_embed(
            ':settings_red: Server settings',
            {
                'Server staff role': staff,
                'Notification channel': channel,
                'Alert owner': owner,
            },
        )
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @group.command(name='staff-role', description='Set the role allowed to use server admin commands.')
    @app_commands.describe(role='Role that may run server admin commands')
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def set_staff_role(interaction: discord.Interaction, role: discord.Role):
        if not await _require_manage_server(interaction):
            return
        await bot.database.set_guild_setting(interaction.guild_id, 'staff_role_id', role.id)
        await interaction.response.send_message(
            embed=branded_embed(':shield_check: Staff role updated', {'Role': role.mention}),
            ephemeral=True,
        )

    @group.command(name='notification-channel', description='Set where bot notifications are sent.')
    @app_commands.describe(channel='Text channel for ready and HungerBridge notifications')
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def set_notification_channel(interaction: discord.Interaction, channel: discord.TextChannel):
        if not await _require_manage_server(interaction):
            return
        await bot.database.set_guild_setting(
            interaction.guild_id,
            'notification_channel_id',
            channel.id,
        )
        await interaction.response.send_message(
            embed=branded_embed(':check: Notification channel updated', {'Channel': channel.mention}),
            ephemeral=True,
        )

    @group.command(name='owner', description='Set the user mentioned in critical alerts for this server.')
    @app_commands.describe(user='User to mention in critical server alerts')
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def set_owner(interaction: discord.Interaction, user: discord.User):
        if not await _require_manage_server(interaction):
            return
        await bot.database.set_guild_setting(interaction.guild_id, 'owner_user_id', user.id)
        await interaction.response.send_message(
            embed=branded_embed(':user_check: Alert owner updated', {'Owner': user.mention}),
            ephemeral=True,
        )

    @group.command(name='clear', description='Clear one optional setting for this server.')
    @app_commands.describe(setting='Setting to clear')
    @app_commands.choices(setting=[
        app_commands.Choice(name='Staff role', value='staff_role_id'),
        app_commands.Choice(name='Notification channel', value='notification_channel_id'),
        app_commands.Choice(name='Alert owner', value='owner_user_id'),
    ])
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def clear(interaction: discord.Interaction, setting: app_commands.Choice[str]):
        if not await _require_manage_server(interaction):
            return
        await bot.database.set_guild_setting(interaction.guild_id, setting.value, None)
        await interaction.response.send_message(
            embed=branded_embed(':undo_blue: Setting cleared', {'Setting': setting.name}),
            ephemeral=True,
        )

    bot.tree.add_command(group)
