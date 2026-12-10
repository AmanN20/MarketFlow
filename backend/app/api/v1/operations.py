"""Administrative operational controls."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.security import require_roles
from app.db.models import User
from app.db.session import get_db
from app.services.observability import purge_expired_runs

router = APIRouter(prefix="/api/v1/operations", tags=["Operations"])


@router.post("/retention/purge")
def run_retention_purge(
    dry_run: bool = Query(default=True),
    user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> dict:
    """Preview or execute the configured retention purge; execution is Admin-only."""
    return purge_expired_runs(db, dry_run=dry_run, requested_by=user.id)
