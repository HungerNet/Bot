import logging

import discord
from hungercore.webhook import WebhookServer
from mapres import res

from .embeds import brandedEmbed, truncate


logger = logging.getLogger(__name__)


def createBridgeWebhook(bot):
    settings = bot.settings
    server = WebhookServer(
        port=settings.webhook_port,
        token=settings.bridge_webhook_token,
        host=settings.webhook_host,
        logLevel='info',
    )

    async def endpointHandler(event, data):
        logger.info('Received HungerBridge event %s.', event or 'unknown')

    async def sendNotification(title, fields, alert_owner=False):
        guild_settings = await bot.database.listGuildSettings()
        for configured in guild_settings:
            channel = bot.get_channel(configured.notification_channel_id)
            if channel is None:
                try:
                    channel = await bot.fetch_channel(configured.notification_channel_id)
                except (discord.NotFound, discord.Forbidden):
                    logger.warning(
                        'Cannot access notification channel %s for guild %s.',
                        configured.notification_channel_id,
                        configured.guild_id,
                    )
                    continue
            if not isinstance(channel, discord.abc.Messageable):
                continue

            owner_id = configured.owner_user_id
            mentions = discord.AllowedMentions(
                users=[discord.Object(id=owner_id)] if alert_owner and owner_id else False,
                roles=False,
                everyone=False,
                replied_user=False,
            )
            content = (f'<@{owner_id}>' if owner_id else 'OWNER') if alert_owner else None
            try:
                await channel.send(
                    content=content,
                    embed=brandedEmbed(title, fields),
                    allowed_mentions=mentions,
                )
            except (discord.Forbidden, discord.HTTPException):
                logger.exception(
                    'Could not send HungerBridge event notification to channel %s.',
                    configured.notification_channel_id,
                )

    async def restartActionSent(data):
        await sendNotification(
            res(':bolt_blue: Restart action sent'),
            {'Server': data.get('server', 'Unknown server'), 'Details': 'A restart command was issued.'},
        )

    async def serverBackOnline(data):
        await sendNotification(
            res(':status_online: Server back online'),
            {'Server': data.get('server', 'Unknown server'), 'Status': 'The server is back online.'},
        )

    async def serverFailedRestart(data):
        await sendNotification(
            res(':status_warning: Server restart failed'),
            {'Server': data.get('server', 'Unknown server'), 'Status': 'The server failed to restart.'},
            alert_owner=True,
        )

    async def restartScheduled(data):
        await sendNotification(
            res(':clock_white: Restart scheduled'),
            {'Server': data.get('server', 'Unknown server'), 'Scheduled time': data.get('time', 'Unknown time')},
        )

    async def validationFailed(data):
        await sendNotification(
            res(':shield_alert: Validation failed'),
            {'Server': data.get('server', 'Unknown server'), 'Status': 'Panel or server is unreachable.'},
            alert_owner=True,
        )

    async def unexpectedError(data):
        await sendNotification(
            res(':circle_alert: Unexpected error'),
            {
                'Server': data.get('server', 'Unknown server'),
                'Error': truncate(data.get('error', 'No traceback provided'), 1800),
            },
            alert_owner=True,
        )

    async def samplingFailed(data):
        await sendNotification(
            res(':stats_blue: Sampling error'),
            {'Server': data.get('server', 'Unknown server'), 'Error': 'The API returned invalid values.'},
        )

    async def unknownEvent(data):
        await sendNotification(
            res(':circle_question_red: Unknown event'),
            {'Event': data.get('event', 'unknown'), 'Details': 'This event type is unrecognized.'},
            alert_owner=True,
        )

    server.addEndpoint('/webhook', endpointHandler)
    server.addHandler('restartActionSent', restartActionSent)
    server.addHandler('serverBackOnline', serverBackOnline)
    server.addHandler('serverFailedRestart', serverFailedRestart)
    server.addHandler('restartScheduled', restartScheduled)
    server.addHandler('validation_fail', validationFailed)
    server.addHandler('unexpectedError', unexpectedError)
    server.addHandler('sampling_fail', samplingFailed)
    server.addHandler('', unknownEvent)
    server.addHandler('unknown', unknownEvent)
    return server
