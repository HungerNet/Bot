import asyncio

import discord
from discord import app_commands

from ..embeds import brandedEmbed


WAIT_SECONDS = 20  # Discord allows about one role change per second, so a big server takes longer.


def _count(number):
    return f'{number} member' if number == 1 else f'{number} members'


async def _finished(task):
    '''The task's result if it is ready soon, otherwise None; the task goes on.'''
    done, _ = await asyncio.wait({task}, timeout=WAIT_SECONDS)
    return task.result() if done else None


def _withProblem(fields, result):
    if result.problem is not None:
        fields['Problem'] = result.problem.text
    return fields


def registerLinkedRoleCommands(group, bot, server_config):
    '''Adds /<bot-id> linked-role; only called for servers with `hungernet` in server.yaml.'''
    display_name = server_config.display_name
    linked_group = app_commands.Group(
        name='linked-role',
        description='The role for players who linked their Minecraft account on HungerNet.',
    )

    async def currentGuild(interaction, ephemeral):
        '''The Discord server the command was used in, or None after telling the user why not.'''
        guild = bot.get_guild(interaction.guild_id) if interaction.guild_id else None
        if guild is None or guild.me is None:
            await interaction.followup.send(
                embed=brandedEmbed(
                    ':circle_alert: Not available here',
                    {'Reason': 'Use this command in a Discord server the bot has joined.'},
                ),
                ephemeral=ephemeral,
            )
            return None
        return guild

    @linked_group.command(name='set', description='Give a role to members who linked their Minecraft account.')
    @app_commands.describe(role='Role for linked players; it must be below the bot’s own role')
    @app_commands.guild_only()
    async def setLinkedRole(interaction: discord.Interaction, role: discord.Role, ephemeral: bool = True):
        await interaction.response.defer(thinking=True, ephemeral=ephemeral)
        guild = await currentGuild(interaction, ephemeral)
        if guild is None:
            return
        role = guild.get_role(role.id) or role
        problem = await bot.linked_roles.checkRole(server_config, guild, role)
        reason = problem.text if problem is not None else None
        # The same rule Discord has: linking an account must not get staff a role above their own.
        if reason is None and interaction.user.id != guild.owner_id and role >= interaction.user.top_role:
            reason = 'Choose a role below your own highest role.'
        if reason is not None:
            await interaction.followup.send(
                embed=brandedEmbed(':circle_alert: That role cannot be used', {'Role': role.mention, 'Reason': reason}),
                ephemeral=ephemeral,
            )
            return

        result = await _finished(await bot.linked_roles.setRole(server_config, guild, role))
        fields = {'Server': display_name, 'Role': role.mention}
        if result is None:
            fields['Members'] = 'The bot is giving it out now, about one member per second.'
        else:
            if result.problem is None or result.present:
                fields['Members'] = (
                    f'{_count(result.present)} here linked their account; '
                    f'the bot gave the role to {result.given} of them just now.'
                )
            if result.taken:
                fields['Previous role'] = f'Taken from {_count(result.taken)}.'
            _withProblem(fields, result)
        await interaction.followup.send(
            embed=brandedEmbed(
                ':check: Linked player role updated',
                fields,
                description='The bot checks every 5 minutes who linked or unlinked their account.',
            ),
            ephemeral=ephemeral,
        )

    @linked_group.command(name='clear', description='Stop giving the role and take it from everyone the bot gave it to.')
    @app_commands.guild_only()
    async def clearLinkedRole(interaction: discord.Interaction, ephemeral: bool = True):
        await interaction.response.defer(thinking=True, ephemeral=ephemeral)
        guild = await currentGuild(interaction, ephemeral)
        if guild is None:
            return
        result = await _finished(await bot.linked_roles.clearRole(server_config, guild))
        fields = {'Server': display_name}
        if result is None:
            fields['Members'] = 'The bot is taking it back now, about one member per second.'
        else:
            fields['Members'] = f'The bot took the role from {_count(result.taken)}.'
            if result.kept:
                fields['Still to do'] = f'{_count(result.kept)} may still have it; the bot keeps trying every 5 minutes.'
            _withProblem(fields, result)
        await interaction.followup.send(
            embed=brandedEmbed(
                ':undo_blue: Linked player role cleared',
                fields,
                description='Members who were given the role by hand keep it.',
            ),
            ephemeral=ephemeral,
        )

    group.add_command(linked_group)
