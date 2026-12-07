import discord
from discord import app_commands
from mapres import res

from ..embeds import brandedEmbed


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
        server_names = [
            server.name
            for server in getattr(getattr(bot, 'settings', None), 'servers', [])
        ]
        server_commands = ', '.join(
            f'`/{name} status`, `/{name} players`, `/{name} power`'
            for name in server_names
        )
        embed.add_field(
            name=f'{server_icon} Servers',
            value=server_commands or 'No servers configured.',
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
