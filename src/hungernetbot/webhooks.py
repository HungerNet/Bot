import logging

import discord
from mapres import res
from hungercore.webhook import WebhookServer

from .embeds import branded_embed, truncate


logger = logging.getLogger(__name__)


def create_bridge_webhook(bot):
    settings = bot.settings
    server = WebhookServer(
        port=settings.webhook_port,
        token=settings.bridge_webhook_token,
        host=settings.webhook_host,
        logLevel='info',
    )

    async def endpoint_handler(event, data):
        logger.info('Received HungerBridge event %s.', event or 'unknown')

    async def send_notification(title, fields, alert_owner=False):
        guild_settings = await bot.database.list_guild_settings()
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
                    embed=branded_embed(title, fields),
                    allowed_mentions=mentions,
                )
            except (discord.Forbidden, discord.HTTPException):
                logger.exception(
                    'Could not send HungerBridge event notification to channel %s.',
                    configured.notification_channel_id,
                )

    async def restart_action_sent(data):
        emoji = res(':bolt_blue:')
        await send_notification(
            f'{emoji} Restart action sent',
            {'Server': data.get('server', settings.server_name), 'Details': 'A restart command was issued.'},
        )

    async def server_back_online(data):
        emoji = res(':status_online:')
        await send_notification(
            f'{emoji} Server back online',
            {'Server': data.get('server', settings.server_name), 'Status': 'The server is back online.'},
        )

    async def server_failed_restart(data):
        emoji = res(':status_warning:')
        await send_notification(
            f'{emoji} Server restart failed',
            {'Server': data.get('server', settings.server_name), 'Status': 'The server failed to restart.'},
            alert_owner=True,
        )

    async def restart_scheduled(data):
        emoji = res(':clock_white:')
        await send_notification(
            f'{emoji} Restart scheduled',
            {'Server': data.get('server', settings.server_name), 'Scheduled time': data.get('time', 'Unknown time')},
        )

    async def validation_failed(data):
        emoji = res(':shield_alert:')
        await send_notification(
            f'{emoji} Validation failed',
            {'Server': data.get('server', settings.server_name), 'Status': 'Panel or server is unreachable.'},
            alert_owner=True,
        )

    async def unexpected_error(data):
        emoji = res(':circle_alert:')
        await send_notification(
            f'{emoji} Unexpected error',
            {
                'Server': data.get('server', settings.server_name),
                'Error': truncate(data.get('error', 'No traceback provided'), 1800),
            },
            alert_owner=True,
        )

    async def sampling_failed(data):
        emoji = res(':stats_blue:')
        await send_notification(
            f'{emoji} Sampling error',
            {'Server': data.get('server', settings.server_name), 'Error': 'The API returned invalid values.'},
        )

    async def unknown_event(data):
        emoji = res(':circle_question_red:')
        await send_notification(
            f'{emoji} Unknown event',
            {'Event': data.get('event', 'unknown'), 'Details': 'This event type is unrecognized.'},
            alert_owner=True,
        )

    server.addEndpoint('/webhook', endpoint_handler)
    server.addHandler('restart_action_sent', restart_action_sent)
    server.addHandler('server_back_online', server_back_online)
    server.addHandler('server_failed_restart', server_failed_restart)
    server.addHandler('restart_scheduled', restart_scheduled)
    server.addHandler('validation_fail', validation_failed)
    server.addHandler('unexpected_error', unexpected_error)
    server.addHandler('sampling_fail', sampling_failed)
    server.addHandler('', unknown_event)
    server.addHandler('unknown', unknown_event)
    return server
