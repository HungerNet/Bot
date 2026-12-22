import logging

import discord
from hungercore.webhook import WebhookServer

from .embeds import FIELD_VALUE_LIMIT, brandedEmbed, truncate
from .feastandfamine import registerFeastAndFamineHandlers


logger = logging.getLogger(__name__)


def createBridgeWebhook(bot):
    settings = bot.settings
    server = WebhookServer(
        port=settings.webhook_port,
        token=settings.bridge_webhook_token,
        host=settings.webhook_host,
        logLevel='info',
    )

    def resolveOxideServer(data):
        oxide_id = data.get('oxide_id')
        if not isinstance(oxide_id, str):
            return None
        for configured in settings.servers:
            if configured.oxide_id == oxide_id:
                return configured
        return None

    async def endpointHandler(event, data):
        logger.info('Received HungerBridge event %s.', event or 'unknown')

    async def sendNotification(data, title, fields, alert_owner=False):
        configured_server = resolveOxideServer(data)
        if configured_server is None:
            logger.info('Ignoring HungerBridge event for unknown oxide-id %r.', data.get('oxide_id'))
            return

        server_name = configured_server.display_name or configured_server.name
        fields = {'Server': server_name, **fields}
        destinations = await bot.database.listServerOxideChannels(configured_server.bot_id)
        for destination in destinations:
            guild_id = destination['guild_id']
            channel_id = destination['channel_id']
            channel = bot.get_channel(channel_id)
            if channel is None:
                try:
                    channel = await bot.fetch_channel(channel_id)
                except (discord.NotFound, discord.Forbidden):
                    logger.warning(
                        'Cannot access Oxide notification channel %s for guild %s.',
                        channel_id,
                        guild_id,
                    )
                    continue
            if not isinstance(channel, discord.abc.Messageable):
                continue

            guild_settings = await bot.database.getGuildSettings(guild_id)
            owner_id = guild_settings.owner_user_id
            mentions = discord.AllowedMentions(
                users=[discord.Object(id=owner_id)] if alert_owner and owner_id else False,
                roles=False,
                everyone=False,
                replied_user=False,
            )
            content = f'<@{owner_id}>' if alert_owner and owner_id else None
            try:
                await channel.send(
                    content=content,
                    embed=brandedEmbed(title, fields),
                    allowed_mentions=mentions,
                )
            except (discord.Forbidden, discord.HTTPException):
                logger.exception(
                    'Could not send Oxide notification to channel %s.',
                    channel_id,
                )

    async def oxideStarted(data):
        await sendNotification(
            data,
            ':check: Oxide successfully started and connected to the server!',
            {'Status': 'Oxide is running.'},
        )

    async def restartActionSent(data):
        await sendNotification(data, ':bolt_blue: Restart action sent', {'Details': 'A restart command was issued.'})

    async def serverBackOnline(data):
        await sendNotification(data, ':status_online: Server back online', {'Status': 'The server is back online.'})

    async def serverFailedRestart(data):
        await sendNotification(
            data,
            ':status_warning: Server restart failed',
            {'Status': 'The server failed to restart.'},
            alert_owner=True,
        )

    async def restartScheduled(data):
        await sendNotification(
            data,
            ':clock_white: Restart scheduled',
            {'Scheduled time': data.get('time', 'Unknown time')},
        )

    async def restartCancelled(data):
        await sendNotification(
            data,
            ':check: Scheduled restart cancelled',
            {
                'Scheduled time': data.get('time', 'Unknown time'),
                'Status': 'The server recovered; the restart was cancelled.',
            },
        )

    async def validationFailed(data):
        await sendNotification(
            data,
            ':shield_alert: Validation failed',
            {'Status': 'Panel or server is unreachable.'},
            alert_owner=True,
        )

    async def unexpectedError(data):
        await sendNotification(
            data,
            ':circle_alert: Unexpected error',
            {'Error': truncate(data.get('error', 'No traceback provided'), FIELD_VALUE_LIMIT)},
            alert_owner=True,
        )

    async def samplingFailed(data):
        await sendNotification(
            data,
            ':stats_blue: Sampling error',
            {'Error': 'The API returned invalid values.'},
        )

    async def unknownEvent(data):
        await sendNotification(
            data,
            ':circle_question_red: Unknown event',
            {'Event': data.get('event', 'unknown'), 'Details': 'This event type is unrecognized.'},
            alert_owner=True,
        )

    server.addEndpoint('/webhook', endpointHandler)
    server.addHandler('restartActionSent', restartActionSent)
    server.addHandler('oxide_started', oxideStarted)
    server.addHandler('serverBackOnline', serverBackOnline)
    server.addHandler('serverFailedRestart', serverFailedRestart)
    server.addHandler('restartScheduled', restartScheduled)
    server.addHandler('restartCancelled', restartCancelled)
    server.addHandler('validation_fail', validationFailed)
    server.addHandler('unexpectedError', unexpectedError)
    server.addHandler('sampling_fail', samplingFailed)
    server.addHandler('', unknownEvent)
    server.addHandler('unknown', unknownEvent)

    feast_and_famine = getattr(settings, 'feast_and_famine', None)
    if feast_and_famine is not None and feast_and_famine.enabled:
        registerFeastAndFamineHandlers(server, bot)
        logger.info('Feast and Famine notifications enabled.')
    return server
