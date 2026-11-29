"""Firebase Cloud Messaging provider (HTTP v1 API)."""

import asyncio
import logging

import aiohttp

from app.services.push.base import PushMessage, PushProvider

logger = logging.getLogger(__name__)

_FCM_SCOPE = "https://www.googleapis.com/auth/firebase.messaging"


class FCMProvider(PushProvider):
    """Sends notifications via FCM HTTP v1 using a service-account credential."""

    def __init__(self, project_id: str, credentials_path: str):
        self.project_id = project_id
        self.credentials_path = credentials_path
        self.endpoint = f"https://fcm.googleapis.com/v1/projects/{project_id}/messages:send"

    @property
    def name(self) -> str:
        return "fcm"

    async def _access_token(self) -> str:
        from google.auth.transport.requests import Request
        from google.oauth2 import service_account

        def refresh() -> str:
            credentials = service_account.Credentials.from_service_account_file(
                self.credentials_path, scopes=[_FCM_SCOPE]
            )
            credentials.refresh(Request())
            return credentials.token

        return await asyncio.to_thread(refresh)

    async def send(self, token: str, message: PushMessage) -> bool:
        try:
            access_token = await self._access_token()
        except Exception as e:
            logger.error(f"FCM credential error: {type(e).__name__}: {str(e)[:120]}")
            return False

        payload = {
            "message": {
                "token": token,
                "notification": {"title": message.title, "body": message.body},
                "data": {k: str(v) for k, v in message.data.items()},
            }
        }
        headers = {"Authorization": f"Bearer {access_token}"}

        try:
            async with (
                aiohttp.ClientSession() as session,
                session.post(self.endpoint, json=payload, headers=headers) as resp,
            ):
                if resp.status == 200:
                    return True
                body = await resp.text()
                logger.warning(f"FCM send failed ({resp.status}): {body[:200]}")
                return False
        except Exception as e:
            logger.error(f"FCM request error: {type(e).__name__}: {str(e)[:120]}")
            return False
