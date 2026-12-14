import csv
import io

from fastapi import APIRouter, Depends, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.security import enforce_partner_scope, require_roles
from app.db.models import Campaign, SeedAddressFile, MediaLinkTable, MemberPopulation, Partner, User
from app.db.session import get_db
from app.services.audit import log_audit

from typing import Literal

router = APIRouter(prefix="/api/v1/config-files", tags=["Population and media files"])
FileKind = Literal["member-populations", "media-links", "seed-addresses"]
MODELS = {"member-populations": MemberPopulation, "media-links": MediaLinkTable, "seed-addresses": SeedAddressFile}
MEDIA_FIELDS = ("campaign_id", "media_code", "package_code", "offer_code")
FIELDS = ("member_id", "product_code", "first_name", "last_name", "address_1", "city", "state", "zip")
LIMIT = 8 * 1024 * 1024


def describe(source):
    return {"id": source.id, "filename": source.filename, "status": source.status, "rows": source.record_count}


def parse_population(data, fields=FIELDS):
    reader = csv.DictReader(io.StringIO(data.decode("utf-8-sig")), strict=True)
    headers = reader.fieldnames or []
    if len(set(headers)) != len(headers) or set(fields) - set(headers):
        raise ValueError("Required CSV columns: " + ", ".join(fields))
    rows = []
    for row in reader:
        if None in row or any(not (row[key] or "").strip() for key in fields):
            raise ValueError(f"Row {reader.line_num} has missing or extra values.")
        rows.append({key: (row[key] or "").strip() for key in (*fields, "dob", "last_mailed_date") if key in row})
    if not rows:
        raise ValueError("The file contains no records.")
    return rows


@router.get("/{kind}/{partner_id}")
def list_sources(kind: FileKind, partner_id: int, user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    enforce_partner_scope(user, partner_id)
    model = MODELS[kind]
    columns = (model.id, model.filename, model.status, model.record_count)
    return [describe(s) for s in db.query(*columns).filter_by(partner_id=partner_id).order_by(model.id.desc())]


@router.post("/{kind}/{partner_id}")
async def upload(kind: FileKind, partner_id: int, file: UploadFile, user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    enforce_partner_scope(user, partner_id)
    if not db.get(Partner, partner_id):
        raise HTTPException(404, "Partner not found")
    data = await file.read(LIMIT + 1)
    if len(data) > LIMIT:
        raise HTTPException(413, "Configuration files must be 8 MB or smaller.")
    try:
        rows = parse_population(data, {"media-links": MEDIA_FIELDS, "seed-addresses": FIELDS[2:], "member-populations": FIELDS}[kind])
        if kind == "media-links":
            campaigns = {str(c.id) for c in db.query(Campaign.id).filter_by(partner_id=partner_id)}
            ids = [r["campaign_id"] for r in rows]
            if set(ids) - campaigns or len(ids) != len(set(ids)):
                raise ValueError("Use a unique campaign ID belonging to this partner on each row.")
    except (ValueError, csv.Error) as exc:
        raise HTTPException(422, str(exc)) from exc
    source = MODELS[kind](partner_id=partner_id, filename=(file.filename or "members.csv")[:255],
                              rows=rows, record_count=len(rows), status="DRAFT")
    db.add(source)
    db.flush()
    log_audit(db, user_id=user.id, action="CONFIG_FILE_UPLOAD", entity_type=kind,
              entity_id=source.id, new_value=describe(source))
    db.commit()
    return describe(source)


@router.post("/{kind}/{partner_id}/{source_id}/publish")
def publish(kind: FileKind, partner_id: int, source_id: int, user: User = Depends(require_roles("ADMIN", "DATA_OPS")), db: Session = Depends(get_db)):
    enforce_partner_scope(user, partner_id)
    source = db.query(MODELS[kind]).filter_by(id=source_id, partner_id=partner_id).with_for_update().first()
    if not source:
        raise HTTPException(404, "Configuration file not found")
    if source.status != "PUBLISHED":
        source.status = "PUBLISHED"
        log_audit(db, user_id=user.id, action="CONFIG_FILE_PUBLISH", entity_type=kind,
                  entity_id=source.id, new_value=describe(source))
        db.commit()
    return describe(source)
