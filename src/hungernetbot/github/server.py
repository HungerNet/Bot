import json
import logging

from fastapi import FastAPI, Header, HTTPException, Request, status
from fastapi.responses import JSONResponse

from .security import verify_signature


logger = logging.getLogger(__name__)


def create_github_app(settings, dispatcher):
    app = FastAPI(
        title='HungerNet Bot GitHub Webhooks',
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.get('/', include_in_schema=False)
    async def root():
        return {'service': 'hungernetbot-github'}

    @app.get('/health', include_in_schema=False)
    async def health():
        return {'status': 'ok'}

    @app.post('/github/webhook')
    async def github_webhook(
        request: Request,
        x_github_event: str = Header(default=None),
        x_hub_signature_256: str = Header(default=None),
        x_github_delivery: str = Header(default=None),
    ):
        raw = await request.body()
        if not verify_signature(settings.github_webhook_secret, raw, x_hub_signature_256):
            logger.warning('Rejected GitHub delivery %s: signature check failed.', x_github_delivery)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, 'Invalid webhook signature.')
        if not x_github_event:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, 'Missing X-GitHub-Event header.')

        try:
            payload = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, 'Webhook body must be valid JSON.') from exc
        if not isinstance(payload, dict):
            raise HTTPException(status.HTTP_400_BAD_REQUEST, 'Webhook body must be a JSON object.')

        logger.info(
            'Accepted GitHub event %s (%s) for %s.',
            x_github_event,
            x_github_delivery,
            (payload.get('repository') or {}).get('full_name', 'unknown repository'),
        )
        delivered = await dispatcher.handle(x_github_event, payload)
        return JSONResponse({'ok': True, 'delivered_to': delivered})

    return app
