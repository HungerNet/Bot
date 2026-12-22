import logging

import discord

from .events import buildEventEmbed, getReleaseChannel, isFailedWorkflow


logger = logging.getLogger(__name__)


class GitHubDispatcher:
    def __init__(self, bot, database):
        self.bot = bot
        self.database = database

    async def handle(self, event, payload):
        if event == 'ping':
            logger.info(
                'Received a GitHub ping for %s.',
                (payload.get('repository') or {}).get('full_name', 'unknown repository'),
            )
            return 0

        repo = payload.get('repository') or {}
        owner = (repo.get('owner') or {}).get('login')
        name = repo.get('name')
        if not owner or not name:
            logger.warning('Skipping GitHub event %s without repository details.', event)
            return 0

        category, embed = buildEventEmbed(event, payload, None)
        if category is None or embed is None:
            return 0

        links = await self.database.findRepoLinks(owner, name)
        delivered = 0
        for link in links:
            try:
                if not await self.database.isGuildCategoryEnabled(link.guild_id, category):
                    continue
                if event == 'release':
                    release_channel = getReleaseChannel(payload)
                    if release_channel not in await self.database.getGuildReleaseChannels(link.guild_id):
                        continue
                guild_settings = await self.database.getGuildSettings(link.guild_id)
                _, guild_embed = buildEventEmbed(event, payload, guild_settings.owner_user_id)
                if guild_embed is None:
                    continue
                if await self._send_to_link(
                    link,
                    category,
                    guild_embed,
                    event,
                    payload,
                    guild_settings,
                ):
                    delivered += 1
            except Exception:
                logger.exception(
                    'Failed sending GitHub event %s for %s/%s to guild %s.',
                    event,
                    owner,
                    name,
                    link.guild_id,
                )
        return delivered

    async def _send_to_link(self, link, category, embed, event, payload, guild_settings):
        channel_id = await self.database.resolveTargetChannel(link, category)
        if channel_id is None:
            return False

        channel = self.bot.get_channel(channel_id)
        if channel is None:
            try:
                channel = await self.bot.fetch_channel(channel_id)
            except (discord.NotFound, discord.Forbidden):
                logger.warning('Cannot access GitHub destination channel %s.', channel_id)
                return False

        if not isinstance(channel, discord.abc.Messageable):
            return False

        # Discord only notifies for mentions in the message content, not inside embeds.
        owner_id = guild_settings.owner_user_id if isFailedWorkflow(event, payload) else None
        mentions = discord.AllowedMentions(
            users=[discord.Object(id=owner_id)] if owner_id else False,
            roles=False,
            everyone=False,
            replied_user=False,
        )
        try:
            await channel.send(
                content=f'<@{owner_id}>' if owner_id else None,
                embed=embed,
                allowed_mentions=mentions,
            )
            return True
        except (discord.Forbidden, discord.HTTPException):
            logger.exception('Discord rejected GitHub event delivery to channel %s.', channel_id)
            return False
