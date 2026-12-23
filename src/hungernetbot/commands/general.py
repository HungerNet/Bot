import discord
from discord import app_commands
from mapres import res

from ..embeds import FIELD_VALUE_LIMIT, brandedEmbed


def _serversText(servers):
    '''A line with the commands of each server, for as many servers as Discord has room for.'''
    lines = []
    for index, server in enumerate(servers):
        names = ['status']
        if server.minecraft_server:
            names.append('players')
        if getattr(server, 'hungernet', None) is not None:
            names.append('top')
        if server.calagoapi_enabled:
            names.append('power')
        names.append('admin run')
        if server.minecraft_server:
            names.append('admin statistics')
        line = f'`/{server.name}` {", ".join(names)}'
        rest = f'And {len(servers) - index} more'
        if len('\n'.join([*lines, line, rest])) > FIELD_VALUE_LIMIT:
            lines.append(rest)
            break
        lines.append(line)
    return '\n'.join(lines) or 'No servers configured.'


def registerGeneralCommands(bot):
    @bot.tree.command(name='ping', description='Check whether the bot is responding.')
    async def ping(interaction: discord.Interaction, ephemeral: bool = True):
        latency = round(bot.latency * 1000)
        await interaction.response.send_message(
            embed=brandedEmbed(':wave: Pong', {'Latency': f'{latency} ms'}),
            ephemeral=ephemeral,
        )

    @bot.tree.command(name='help', description='Show the bot command overview.')
    async def helpCommand(interaction: discord.Interaction, ephemeral: bool = True):
        embed = brandedEmbed(
            'HungerNet Bot',
            description='Server management, GitHub activity, and configurable posts.',
        )
        server_icon = res(':status_online:')
        github_icon = res(':git_branch:')
        settings_icon = res(':settings_red:')
        posts_icon = res(':hungernet:')
        embed.add_field(
            name=f'{server_icon} Servers',
            value=_serversText(getattr(getattr(bot, 'settings', None), 'servers', [])),
            inline=False,
        )
        embed.add_field(
            name=f'{settings_icon} Settings',
            value='`/settings show`, `/settings notification-channel`, '
                  '`/settings owner`, `/settings clear`, and per-server `/smp oxide channel`',
            inline=False,
        )
        embed.add_field(
            name=f'{github_icon} GitHub',
            value='`/github link`, `/github unlink`, `/github list`, `/github route`',
            inline=False,
        )
        embed.add_field(
            name=f'{posts_icon} Posts',
            value='`/post <name>` sends a configured `.md` or `.yaml` post to this channel.',
            inline=False,
        )
        await interaction.response.send_message(embed=embed, ephemeral=ephemeral)
