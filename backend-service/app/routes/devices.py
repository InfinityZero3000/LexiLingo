"""
Device Routes

Endpoints for device registration and FCM token management
"""

from datetime import datetime, timezone
import logging

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import and_, case, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.database import AsyncSessionLocal, get_db
from app.core.dependencies import get_current_user
from app.models.user import User, UserDevice
from app.schemas.devices import (
    DeviceRegisterRequest,
    DeviceResponse
)
from app.schemas.common import MessageResponse
from app.schemas.response import ApiResponse
from app.services.starter_reward_service import StarterRewardService

router = APIRouter(prefix="/devices", tags=["Devices"])
logger = logging.getLogger(__name__)


async def _deliver_pending_push(user_id, token: str, lang: str | None) -> None:
    """Runs after the response: waiting on FCM must not hold the request or its DB connection."""
    try:
        async with AsyncSessionLocal() as session:
            await StarterRewardService.deliver_pending_push(session, user_id, tokens=[token], lang=lang)
    except Exception:
        logger.warning("Starter reward push delivery failed", exc_info=True)


def _session_dialect_name(db: AsyncSession) -> str | None:
    """Return the SQL dialect when available without coupling route tests to DB internals."""
    try:
        get_bind = getattr(db, "get_bind", None)
        bind = get_bind() if callable(get_bind) else getattr(db, "bind", None)
        dialect = getattr(bind, "dialect", None)
        name = getattr(dialect, "name", None)
        return name if isinstance(name, str) else None
    except Exception:
        return None


@router.post("", response_model=ApiResponse[DeviceResponse], status_code=status.HTTP_201_CREATED)
async def register_device(
    request: DeviceRegisterRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """
    Register a device for push notifications.
    
    If device already exists, updates FCM token and returns existing device.
    A token belongs to one device row, and never follows the row to another user.
    """
    now = datetime.now(timezone.utc)

    if _session_dialect_name(db) == "postgresql":
        # Atomic upsert avoids duplicate registrations when the app starts
        # and refreshes the same FCM token from multiple requests.
        insert_stmt = pg_insert(UserDevice).values(
            user_id=current_user.id,
            device_id=request.device_id,
            device_type=request.device_type,
            device_name=request.device_name,
            fcm_token=request.fcm_token,
            last_active=now,
        )
        stmt = insert_stmt.on_conflict_do_update(
            index_elements=["device_id"],
            set_=dict(
                user_id=current_user.id,
                device_type=request.device_type,
                fcm_token=func.coalesce(
                    insert_stmt.excluded.fcm_token,
                    case(
                        (
                            UserDevice.user_id == insert_stmt.excluded.user_id,
                            UserDevice.fcm_token,
                        ),
                        else_=None,
                    ),
                ),
                device_name=request.device_name,
                last_active=now,
            ),
        ).returning(UserDevice)
        result = await db.execute(stmt)
        device = result.scalar_one()
    else:
        result = await db.execute(
            select(UserDevice).where(UserDevice.device_id == request.device_id)
        )
        device = result.scalar_one_or_none()

        if device:
            if request.fcm_token or device.user_id != current_user.id:
                device.fcm_token = request.fcm_token
            device.user_id = current_user.id
            device.device_type = request.device_type
            device.device_name = request.device_name
            device.last_active = now
        else:
            device = UserDevice(
                user_id=current_user.id,
                device_id=request.device_id,
                device_type=request.device_type,
                device_name=request.device_name,
                fcm_token=request.fcm_token,
                last_active=now,
            )
            db.add(device)

    if request.fcm_token:
        await db.execute(
            update(UserDevice)
            .where(
                UserDevice.fcm_token == request.fcm_token,
                UserDevice.device_id != request.device_id,
            )
            .values(fcm_token=None)
        )

    await db.commit()
    if _session_dialect_name(db) != "postgresql":
        await db.refresh(device)  # the upsert already returned the full row on PostgreSQL

    if request.fcm_token:
        background_tasks.add_task(
            _deliver_pending_push,
            current_user.id,
            request.fcm_token,
            request.locale or current_user.native_language,
        )

    return ApiResponse(
        success=True,
        message="Device registered",
        data=DeviceResponse(
            id=str(device.id),
            device_id=device.device_id,
            device_type=device.device_type,
            device_name=device.device_name,
            fcm_token=device.fcm_token,
            last_active=device.last_active,
            created_at=device.created_at
        )
    )


@router.delete("/{device_id}", response_model=MessageResponse)
async def unregister_device(
    device_id: str,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: User = Depends(get_current_user)
):
    """Unregister a device."""
    result = await db.execute(
        select(UserDevice).where(
            and_(
                UserDevice.user_id == current_user.id,
                UserDevice.device_id == device_id
            )
        )
    )
    device = result.scalar_one_or_none()
    
    if not device:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Device not found"
        )
    
    await db.delete(device)
    await db.commit()
    
    return MessageResponse(message="Device unregistered successfully")
