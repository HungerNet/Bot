import discord
from discord import app_commands

from ..embeds import branded_embed, resolve_emojis as res


def register_general_commands(bot):
    @bot.tree.command(name='ping', description='Check whether the bot is responding.')
    async def ping(interaction: discord.Interaction):
        latency = round(bot.latency * 1000)
        await interaction.response.send_message(
            embed=branded_embed(':wave: Pong', {'Latency': f'{latency} ms'}),
            ephemeral=True,
        )

    @bot.tree.command(name='help', description='Show the bot command overview.')
    async def help_command(interaction: discord.Interaction):
        embed = branded_embed(
            'HungerNet Bot',
            description='Server management, GitHub activity, and configurable posts.',
        )
        server_icon = res(':status_online:')
        github_icon = res(':git_branch:')
        settings_icon = res(':settings_red:')
        posts_icon = res(':hungernet:')
        embed.add_field(
            name=f'{server_icon} Server',
            value='`/server status`, `/server players`, `/server admin run`, '
                  '`/server admin power`, `/server admin statistics`',
            inline=False,
        )
        embed.add_field(
            name=f'{settings_icon} Settings',
            value='`/settings show`, `/settings staff-role`, `/settings notification-channel`, '
                  '`/settings owner`, `/settings clear`',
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
        await interaction.response.send_message(embed=embed, ephemeral=True)
