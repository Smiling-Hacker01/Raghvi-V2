"""Device token endpoints for push notification registration."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user
from app.db.session import get_db_session
from app.models.user import User
from app.schemas.device import DeviceRegisterRequest, DeviceResponse
from app.services.device_service import DeviceService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/devices", tags=["devices"])

CurrentUser = Annotated[User, Depends(get_current_user)]
DbSession = Annotated[AsyncSession, Depends(get_db_session)]


@router.post("/register", response_model=DeviceResponse, status_code=201)
async def register_device(
    request: DeviceRegisterRequest,
    current_user: CurrentUser,
    session: DbSession,
) -> DeviceResponse:
    """Register (or refresh) a push device token for the current user."""
    try:
        device = await DeviceService.register(
            user_id=str(current_user.id),
            token=request.token,
            platform=request.platform,
            session=session,
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(e)) from e

    return DeviceResponse(
        id=str(device.id),
        platform=device.platform,
        created_at=device.created_at.isoformat(),
    )


@router.delete("/{token}", status_code=204)
async def unregister_device(
    token: str,
    current_user: CurrentUser,
    session: DbSession,
) -> None:
    """Unregister a push device token owned by the current user."""
    removed = await DeviceService.unregister(
        user_id=str(current_user.id), token=token, session=session
    )
    if not removed:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Device not found")
