from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_csrf, require_manager
from app.models import ManagerSettings, User
from app.risk_engine import apply_daily_loss_breach
from app.trading_schedule import manager_override_is_active, next_trading_window_start
from app.schemas import ManagerSettingsResponse, ManagerSettingsUpdate

router = APIRouter(prefix="/manager/settings", tags=["manager settings"])


def _response(settings: ManagerSettings | None, now: datetime | None = None) -> ManagerSettingsResponse:
    now = now or datetime.now(timezone.utc)
    if settings is None:
        return ManagerSettingsResponse(
            fixed_lot_size=None,
            maximum_daily_loss=None,
            maximum_open_positions=None,
            trading_enabled=False,
            trading_override_until=None,
            is_configured=False,
            updated_at=None,
        )
    configured = all((settings.fixed_lot_size is not None, settings.maximum_daily_loss is not None, settings.maximum_open_positions is not None))
    return ManagerSettingsResponse(
        fixed_lot_size=settings.fixed_lot_size,
        maximum_daily_loss=settings.maximum_daily_loss,
        maximum_open_positions=settings.maximum_open_positions,
        trading_enabled=manager_override_is_active(settings, now),
        trading_override_until=settings.trading_override_until,
        is_configured=configured,
        updated_at=settings.updated_at,
    )


@router.get("", response_model=ManagerSettingsResponse)
def read_manager_settings(
    _manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> ManagerSettingsResponse:
    return _response(db.get(ManagerSettings, 1))


@router.put("", response_model=ManagerSettingsResponse)
def save_manager_settings(
    payload: ManagerSettingsUpdate,
    manager: User = Depends(require_manager),
    _csrf: None = Depends(require_csrf),
    db: Session = Depends(get_db),
) -> ManagerSettingsResponse:
    settings = db.get(ManagerSettings, 1)
    if settings is None:
        settings = ManagerSettings(id=1, trading_enabled=False, updated_at=datetime.now(timezone.utc))
        db.add(settings)
    settings.fixed_lot_size = payload.fixed_lot_size
    settings.maximum_daily_loss = payload.maximum_daily_loss
    settings.maximum_open_positions = payload.maximum_open_positions
    # Permission changes only when the Manager explicitly submits this value.
    settings.trading_enabled = payload.trading_enabled
    settings.trading_override_until = next_trading_window_start(settings.updated_at) if payload.trading_enabled else None
    settings.updated_by_id = manager.id
    settings.updated_at = datetime.now(timezone.utc)
    apply_daily_loss_breach(db, settings.updated_at)
    db.commit()
    db.refresh(settings)
    return _response(settings, settings.updated_at)
