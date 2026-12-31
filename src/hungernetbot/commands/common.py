from ..embeds import brandedEmbed


async def outsideServer(interaction, ephemeral):
    '''Whether this is a direct message, after telling the user that the command needs a Discord server.'''
    # Discord ignores guild_only on subcommands, so it offers them in direct messages too.
    if interaction.guild_id is not None:
        return False
    await interaction.response.send_message(
        embed=brandedEmbed(':circle_alert: Not available here', {'Reason': 'Use this command in a Discord server.'}),
        ephemeral=ephemeral,
    )
    return True
