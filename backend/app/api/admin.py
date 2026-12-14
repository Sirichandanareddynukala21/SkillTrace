"""Admin-only routes."""
from collections.abc import Sequence

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import require_role
from app.db.models import User
from app.db.session import get_db
from app.schemas.auth import UserOut

router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_role("admin"))])


@router.get("/users", response_model=list[UserOut])
def users(db: Session = Depends(get_db)) -> Sequence[User]:
    """List every user, newest first."""
    return db.scalars(select(User).order_by(User.created_at.desc())).all()
