"""Select immutable reference versions for a campaign product."""

from collections.abc import Mapping
import re

from sqlalchemy.orm import Session

from app.db.models import ApprovalRequest, ClientSuppressionRecord, Partner, ReferenceVersion


PRODUCT_SCOPED_TYPES = {"POLICYHOLDERS", "DECEASED", "DO_NOT_MAIL", "PRIOR_RESPONDERS", "INACTIVE_BANK_CUSTOMERS", "CLIENT_SUPPRESSION"}
NEW_RUN_SUPPRESSION_TYPES = {"POLICYHOLDERS", "DECEASED", "DO_NOT_MAIL", "PRIOR_RESPONDERS"}
GLOBAL_SAFEGUARD_TYPES = {"DECEASED", "DO_NOT_MAIL"}
OPTIONAL_SUPPRESSION_TYPES = {"POLICYHOLDERS", "PRIOR_RESPONDERS"}


def client_suppression_storage_key(partner_code: str, dataset_name: str | None, version: int, filename: str | None) -> str:
    slug = re.sub(r"[^A-Za-z0-9_-]+", "-", (dataset_name or "list").lower()).strip("-") or "list"
    safe_name = re.sub(r"[^A-Za-z0-9_.-]", "_", filename or "client-suppression.csv")
    return f"reference/{partner_code}/client-suppression/{slug}/v{version}_{safe_name}"


def client_suppression_owner(db: Session, reference: ReferenceVersion) -> int | None:
    """Resolve a list's partner from rows or upload approval metadata."""
    row_owners = {
        partner_id for (partner_id,) in db.query(ClientSuppressionRecord.partner_id).filter(
            ClientSuppressionRecord.reference_version_id == reference.id,
            ClientSuppressionRecord.partner_id.is_not(None),
        ).distinct().all() if partner_id is not None
    }
    if len(row_owners) == 1:
        return next(iter(row_owners))
    if len(row_owners) > 1:
        return None
    requests = db.query(ApprovalRequest.payload_json).filter(
        ApprovalRequest.entity_type == "SUPPRESSION_LIST",
        ApprovalRequest.entity_id == str(reference.id),
    ).order_by(ApprovalRequest.id.desc()).all()
    request_owners: set[int] = set()
    for (payload,) in requests:
        if not isinstance(payload, dict) or payload.get("ref_type") != "CLIENT_SUPPRESSION":
            continue
        owner = payload.get("partner_id")
        if type(owner) is int:
            request_owners.add(owner)
        elif isinstance(owner, str) and owner.isdigit():
            request_owners.add(int(owner))
    if len(request_owners) == 1:
        return next(iter(request_owners))
    if len(request_owners) > 1:
        return None
    return reference.partner_id


def suppression_owner_partner_id(db: Session, reference: ReferenceVersion) -> int | None:
    """Resolve optional-list scope, including legacy approval metadata and named lists."""
    if reference.partner_id is not None:
        return reference.partner_id
    requests = db.query(ApprovalRequest.payload_json).filter(
        ApprovalRequest.entity_type == "SUPPRESSION_LIST",
        ApprovalRequest.entity_id == str(reference.id),
    ).order_by(ApprovalRequest.id.desc()).all()
    owners = set()
    for (payload,) in requests:
        if not isinstance(payload, dict):
            continue
        owner = payload.get("partner_id")
        if type(owner) is int:
            owners.add(owner)
        elif isinstance(owner, str) and owner.isdigit():
            owners.add(int(owner))
    if len(owners) == 1:
        return next(iter(owners))
    if len(owners) > 1:
        return None

    # Older uploads labeled partner-owned lists by partner name before the
    # upload form saved a structured partner scope.
    label = " ".join(filter(None, (reference.dataset_name, reference.original_file_name))).upper()
    ignored = {"BANK", "INSURANCE", "FINANCIAL", "SERVICES", "COMPANY", "LIMITED", "LTD", "INC"}
    matches = set()
    for partner in db.query(Partner).all():
        words = [word for word in "".join(ch if ch.isalnum() else " " for ch in f"{partner.name} {partner.code}").split()
                 if len(word) >= 3 and word not in ignored]
        if any(word in label for word in words):
            matches.add(partner.id)
    return next(iter(matches)) if len(matches) == 1 else None


def reference_key(ref_type: str, product_code: str | None, dataset_name: str | None = None) -> str:
    base = f"{ref_type}:{product_code}" if product_code else ref_type
    if dataset_name:
        return f"{base}:LIST:{dataset_name}" if product_code else f"{base}:GLOBAL:LIST:{dataset_name}"
    return base


def pinned_keys_for(ref_type: str, product_code: str | None, pinned: Mapping[str, object]) -> list[str]:
    """Find legacy and named-list keys for a reference type and run product."""
    keys = [ref_type]
    if product_code:
        keys.append(reference_key(ref_type, product_code))
    global_prefix = f"{ref_type}:GLOBAL:LIST:"
    product_prefix = f"{ref_type}:{product_code}:LIST:" if product_code else None
    return keys + [key for key in pinned if key.startswith(global_prefix) or (product_prefix and key.startswith(product_prefix))]


def pinned_reference_versions(db: Session, product_code: str, partner_id: int | None = None) -> dict[str, int]:
    """Pin global versions plus versions explicitly scoped to this product."""
    product_code = product_code.strip().upper()
    versions = db.query(ReferenceVersion).filter(
        ReferenceVersion.status == "PUBLISHED",
        ReferenceVersion.is_active.is_(True),
    ).order_by(ReferenceVersion.version_number).all()
    selected: dict[str, ReferenceVersion] = {}
    for version in versions:
        if (version.ref_type in {"CASS", "NCOA"} and version.partner_id not in {None, partner_id}):
            continue
        # Deceased and Do Not Mail are mandatory global safeguards. Filename
        # heuristics must never accidentally scope them to a partner.
        if version.ref_type in OPTIONAL_SUPPRESSION_TYPES and suppression_owner_partner_id(db, version) not in {None, partner_id}:
            continue
        if not ((version.ref_type not in PRODUCT_SCOPED_TYPES or version.ref_type in NEW_RUN_SUPPRESSION_TYPES)
            and (version.ref_type not in GLOBAL_SAFEGUARD_TYPES or version.product_code is None)
            and (version.product_code is None or version.product_code == product_code)):
            continue
        key = reference_key(version.ref_type, version.product_code, version.dataset_name)
        current = selected.get(key)
        # Prefer partner postal data over a global default, then the newest version.
        if current is None or (version.partner_id is not None and current.partner_id is None) or (version.partner_id == current.partner_id and version.version_number > current.version_number):
            selected[key] = version
    return {key: version.id for key, version in selected.items()}


def selected_reference_versions(db: Session, product_code: str, selected_suppression_ids: set[int], partner_id: int | None = None) -> dict[str, int]:
    """Pin explicitly chosen lists plus mandatory global safeguards and postal data.

    Callers validate each selected ID before invoking this function. Global
    deceased and do-not-mail lists remain effective even if not selected.
    """
    available = pinned_reference_versions(db, product_code, partner_id)
    versions = db.query(ReferenceVersion).filter(ReferenceVersion.id.in_(available.values())).all()
    mandatory_ids = {
        version.id for version in versions
        if version.ref_type not in PRODUCT_SCOPED_TYPES
        or (version.ref_type in GLOBAL_SAFEGUARD_TYPES and version.product_code is None)
    }
    included = mandatory_ids | selected_suppression_ids
    return {key: version_id for key, version_id in available.items() if version_id in included}
