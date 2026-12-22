from types import SimpleNamespace

import discord
from discord import app_commands

from ..embeds import brandedEmbed


def _command_paths(commands, parent=()):
    for command in commands:
        path = (*parent, command.name)
        if isinstance(command, app_commands.Group):
            yield from _command_paths(command.commands, path)
        else:
            yield '.'.join(path)


def _normalize_command_path(value):
    parts = [part for part in value.strip().lstrip('/').replace('.', ' ').split() if part]
    return '.'.join(parts)


def registerPermissionCommands(bot):
    # Discord only honours guild_only on the top-level group, not on its subcommands.
    group = app_commands.Group(
        name='permissions',
        description='Inspect command permissions.',
        guild_only=True,
    )

    @group.command(name='check', description='Check whether a member can use a slash command.')
    @app_commands.describe(
        member='Member whose permissions to check',
        command='Slash command, such as /smp players',
    )
    async def check(interaction: discord.Interaction, member: discord.Member, command: str, ephemeral: bool = True):
        if (
            interaction.user.id != interaction.guild.owner_id
            and not interaction.user.guild_permissions.administrator
        ):
            await interaction.response.send_message(
                'Only the server owner or a Discord Administrator can check another member’s permissions.',
                ephemeral=ephemeral,
            )
            return

        command_path = _normalize_command_path(command)
        registered_commands = [
            *bot.tree.get_commands(),
            *bot.tree.get_commands(guild=interaction.guild),
        ]
        if command_path not in set(_command_paths(registered_commands)):
            await interaction.response.send_message(
                embed=brandedEmbed(
                    'Command not found',
                    {'Command': command, 'Example': '/smp players'},
                ),
                ephemeral=ephemeral,
            )
            return

        allowed = bot.permissions.allows(
            SimpleNamespace(guild=interaction.guild, user=member),
            command_path,
        )
        await interaction.response.send_message(
            embed=brandedEmbed(
                'Permission check',
                {
                    'Member': member.mention,
                    'Command': f'/{command_path.replace(".", " ")}',
                    'Can use': 'Yes' if allowed else 'No',
                },
            ),
            ephemeral=ephemeral,
        )

    bot.tree.add_command(group)