import discord
from discord import app_commands

from ..embeds import brandedEmbed
from ..posts import loadPost


def registerPostCommand(bot):
    @bot.tree.command(name='post', description='Publish a configured Markdown or YAML post here.')
    @app_commands.describe(name='Post file name, optionally ending in .md or .yaml')
    @app_commands.guild_only()
    async def post(interaction: discord.Interaction, name: str, ephemeral: bool = True):
        try:
            definition = loadPost(name, bot.settings.posts_directory)
        except (FileNotFoundError, ValueError) as exc:
            await interaction.response.send_message(
                embed=brandedEmbed(':circle_alert: Post not sent', {'Reason': str(exc)}),
                ephemeral=ephemeral,
            )
            return

        if not isinstance(interaction.channel, discord.abc.Messageable):
            await interaction.response.send_message(
                embed=brandedEmbed(':circle_alert: Post not sent', {'Reason': 'This channel cannot receive messages.'}),
                ephemeral=ephemeral,
            )
            return

        kwargs = {}
        if definition.content:
            kwargs['content'] = definition.content
        if definition.embeds:
            kwargs['embeds'] = definition.embeds
        if definition.poll is not None:
            kwargs['poll'] = definition.poll
        if definition.attachments:
            kwargs['files'] = definition.attachments
        if definition.view is not None:
            kwargs['view'] = definition.view
        if definition.suppress_embeds:
            kwargs['suppress_embeds'] = True
        if definition.silent:
            kwargs['silent'] = True
        if definition.tts:
            kwargs['tts'] = True
        if not kwargs:
            await interaction.response.send_message(
                embed=brandedEmbed(':circle_alert: Post not sent', {'Reason': 'The post definition has no message content.'}),
                ephemeral=ephemeral,
            )
            return
        if definition.allowed_mentions is not None:
            kwargs['allowed_mentions'] = definition.allowed_mentions

        await interaction.response.defer(ephemeral=ephemeral, thinking=True)
        try:
            await interaction.channel.send(**kwargs)
        except (discord.Forbidden, discord.HTTPException) as exc:
            await interaction.followup.send(
                embed=brandedEmbed(':circle_alert: Post not sent', {'Reason': str(exc)}),
                ephemeral=ephemeral,
            )
        else:
            await interaction.followup.send(
                embed=brandedEmbed(':check: Post sent', {'File': name}),
                ephemeral=ephemeral,
            )
        finally:
            for file in definition.attachments:
                file.close()
