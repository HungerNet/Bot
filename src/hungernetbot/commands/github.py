import discord
from discord import app_commands

from ..database import EVENT_CATEGORIES, RELEASE_CHANNELS
from ..embeds import brandedEmbed, truncate
from ..github.repo import parseRepository


async def _require_manage_server(interaction):
    if interaction.guild is None or not interaction.user.guild_permissions.manage_guild:
        await interaction.response.send_message(
            embed=brandedEmbed(':ban: Access denied', {'Reason': 'Manage Server permission is required.'}),
            ephemeral=True,
        )
        return False
    return True


class ReleaseChannelSelect(discord.ui.Select):
    def __init__(self, database, guild_id, selected_channels):
        self.database = database
        self.guild_id = guild_id
        options = [
            discord.SelectOption(
                label=channel.title(),
                value=channel,
                default=channel in selected_channels,
            )
            for channel in RELEASE_CHANNELS
        ]
        super().__init__(
            placeholder='Select release channels',
            min_values=1,
            max_values=len(RELEASE_CHANNELS),
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        selected_channels = set(self.values)
        await self.database.setGuildReleaseChannels(self.guild_id, selected_channels)
        label = ', '.join(channel.title() for channel in RELEASE_CHANNELS if channel in selected_channels)
        await interaction.response.edit_message(
            embed=brandedEmbed(':schedule_check: Release channels updated', {'Channels': label}),
            view=None,
        )


class ReleaseChannelView(discord.ui.View):
    def __init__(self, database, guild_id, selected_channels):
        super().__init__(timeout=300)
        self.add_item(ReleaseChannelSelect(database, guild_id, selected_channels))


def registerGithubCommands(bot):
    group = app_commands.Group(name='github', description='Manage GitHub repositories and event routing.')

    @group.command(name='link', description='Link a GitHub repository to this server.')
    @app_commands.describe(repository='owner/name or a GitHub URL', channel='Default event channel')
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def link(interaction: discord.Interaction, repository: str, channel: discord.TextChannel = None):
        if not await _require_manage_server(interaction):
            return
        try:
            owner, name = parseRepository(repository)
        except ValueError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return
        target = channel or interaction.channel
        channel_id = target.id if isinstance(target, discord.TextChannel) else None
        await bot.database.linkRepo(interaction.guild_id, owner, name, channel_id)
        destination = target.mention if target else 'no default channel'
        await interaction.response.send_message(
            embed=brandedEmbed(':user_plus: Repository linked', {'Repository': f'`{owner}/{name}`', 'Channel': destination}),
            ephemeral=True,
        )

    @group.command(name='unlink', description='Unlink a repository from this server.')
    @app_commands.describe(repository='owner/name or a GitHub URL')
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def unlink(interaction: discord.Interaction, repository: str):
        if not await _require_manage_server(interaction):
            return
        try:
            owner, name = parseRepository(repository)
        except ValueError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return
        removed = await bot.database.unlinkRepo(interaction.guild_id, owner, name)
        label = ':trash: Repository unlinked' if removed else ':circle_question_red: Repository was not linked'
        await interaction.response.send_message(
            embed=brandedEmbed(label, {'Repository': f'`{owner}/{name}`'}),
            ephemeral=True,
        )

    @group.command(name='list', description='List repositories linked to this server.')
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def listRepositories(interaction: discord.Interaction):
        if not await _require_manage_server(interaction):
            return
        repositories = await bot.database.listRepos(interaction.guild_id)
        if not repositories:
            await interaction.response.send_message(
                embed=brandedEmbed(':file_question_yellow: No repositories linked', {'Next step': 'Use `/github link` to add one.'}),
                ephemeral=True,
            )
            return
        lines = []
        for repo in repositories:
            channel_text = f'<#{repo.channel_id}>' if repo.channel_id else 'no default channel'
            lines.append(f'• `{repo.fullName}` → {channel_text}')
        embed = brandedEmbed(':git_branch: Linked repositories', description=truncate('\n'.join(lines), 4000))
        embed.set_footer(text=f'{len(repositories)} linked')
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @group.command(name='category', description='Enable or disable a GitHub event category for this server.')
    @app_commands.describe(
        category='GitHub event category',
        enabled='Whether this category should be delivered to this server',
    )
    @app_commands.choices(category=[app_commands.Choice(name=value.title(), value=value) for value in EVENT_CATEGORIES])
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def category(interaction: discord.Interaction, category: app_commands.Choice[str], enabled: bool):
        if not await _require_manage_server(interaction):
            return
        await bot.database.setGuildCategoryEnabled(interaction.guild_id, category.value, enabled)
        status = 'enabled' if enabled else 'disabled'
        embed = brandedEmbed(
            ':schedule_check: GitHub category updated',
            {
                'Category': category.value,
                'Status': status,
                'Scope': 'All linked repositories in this server',
            },
        )
        if category.value == 'releases' and enabled:
            selected_channels = await bot.database.getGuildReleaseChannels(interaction.guild_id)
            await interaction.response.send_message(
                embed=embed,
                view=ReleaseChannelView(bot.database, interaction.guild_id, selected_channels),
                ephemeral=True,
            )
            return
        await interaction.response.send_message(
            embed=embed,
            ephemeral=True,
        )

    @group.command(name='route', description='Route one GitHub event category to a channel.')
    @app_commands.describe(repository='owner/name or a GitHub URL', category='GitHub event category', channel='Destination channel')
    @app_commands.choices(category=[app_commands.Choice(name=value.title(), value=value) for value in EVENT_CATEGORIES])
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.guild_only()
    async def route(
        interaction: discord.Interaction,
        repository: str,
        category: app_commands.Choice[str],
        channel: discord.TextChannel,
    ):
        if not await _require_manage_server(interaction):
            return
        try:
            owner, name = parseRepository(repository)
        except ValueError as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)
            return
        await bot.database.setChannelRoute(
            interaction.guild_id,
            owner,
            name,
            category.value,
            channel.id,
        )
        await interaction.response.send_message(
            embed=brandedEmbed(
                ':schedule_check: Route updated',
                {'Repository': f'`{owner}/{name}`', 'Category': category.value, 'Channel': channel.mention},
            ),
            ephemeral=True,
        )

    bot.tree.add_command(group)
