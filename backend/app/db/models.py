from datetime import datetime, timezone
import uuid

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
    event,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base
from app.services.encryption import EncryptedJSON, PIIString


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Partner(Base):
    __tablename__ = "partners"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    contacts_json: Mapped[dict] = mapped_column(JSON, default=dict)
    delivery_schedule_cron: Mapped[str] = mapped_column(String(64), default="0 6 * * 1")
    landing_prefix: Mapped[str] = mapped_column(String(255), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    layouts: Mapped[list["PartnerLayout"]] = relationship(back_populates="partner")


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(200), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)  # ADMIN, DATA_OPS, ANALYST, READ_ONLY, CAMPAIGN_CREATOR
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("partners.id"), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    partner_accesses: Mapped[list["UserPartnerAccess"]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )

    @property
    def partner_ids(self) -> list[int]:
        ids = sorted({pa.partner_id for pa in self.partner_accesses})
        if not ids and self.partner_id is not None:
            return [self.partner_id]
        return ids


class UserPartnerAccess(Base):
    __tablename__ = "user_partner_access"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped["User"] = relationship(back_populates="partner_accesses")


class PartnerLayout(Base):
    __tablename__ = "partner_layouts"

    name: Mapped[str] = mapped_column(String(120), default="File layout", server_default="File layout")

    @property
    def display_name(self) -> str:
        return f"{self.partner.name} v{self.version}"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    file_format: Mapped[str] = mapped_column(String(16), default="CSV")
    column_map_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    partner: Mapped["Partner"] = relationship(back_populates="layouts")


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    campaign_code: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    offer_code: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True, index=True)
    product_code: Mapped[str] = mapped_column(String(64), nullable=False)
    max_mail_quantity: Mapped[int] = mapped_column(Integer, default=50000)
    control_group_pct: Mapped[float] = mapped_column(Float, default=5.0)
    drop_date: Mapped[str] = mapped_column(String(32), default="2026-12-15")
    target_states_json: Mapped[list] = mapped_column(JSON, default=list)
    run_schedule_cron: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class RulesetVersion(Base):
    __tablename__ = "ruleset_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    version_number: Mapped[int] = mapped_column(Integer, unique=True, nullable=False)
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("partners.id"), nullable=True, index=True)
    partner: Mapped["Partner | None"] = relationship()
    section_key: Mapped[str] = mapped_column(String(32), default="ALL", server_default="ALL", index=True)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    validation_rules_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    hygiene_rules_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    match_key_config_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    scoring_config_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", index=True)  # DRAFT, PUBLISHED, RETIRED
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ToleranceRule(Base):
    __tablename__ = "tolerance_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ruleset_version_id: Mapped[int] = mapped_column(ForeignKey("ruleset_versions.id"), nullable=False, index=True)
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("partners.id"), nullable=True, index=True)
    step_name: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(64), default="reject_rate")
    warn_threshold_pct: Mapped[float] = mapped_column(Float, nullable=False)
    stop_threshold_pct: Mapped[float] = mapped_column(Float, nullable=False)


class SuppressionRule(Base):
    __tablename__ = "suppression_rules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ruleset_version_id: Mapped[int] = mapped_column(ForeignKey("ruleset_versions.id"), nullable=False, index=True)
    product_code: Mapped[str] = mapped_column(String(64), nullable=False)
    excluded_states_json: Mapped[list] = mapped_column(JSON, default=list)
    contact_frequency_days: Mapped[int] = mapped_column(Integer, default=30)


class ReferenceVersion(Base):
    __tablename__ = "reference_versions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ref_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)  # CASS, NCOA, SUPPRESSION
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("partners.id"), nullable=True, index=True)
    product_code: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    dataset_name: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    version_number: Mapped[int] = mapped_column(Integer, default=1)
    storage_uri: Mapped[str] = mapped_column(String(512), nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    record_count: Mapped[int] = mapped_column(Integer, default=0)
    original_file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="DRAFT", index=True)  # DRAFT, VALIDATED, INVALID, PUBLISHED, RETIRED
    validation_errors_json: Mapped[list] = mapped_column(JSON, default=list)
    uploaded_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    published_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Policyholder(Base):
    __tablename__ = "policyholders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    reference_version_id: Mapped[int] = mapped_column(ForeignKey("reference_versions.id"), nullable=False, index=True)
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("partners.id"), nullable=True, index=True)
    policy_number: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    partner_customer_id: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    first_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    last_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    address_std: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    zip5: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    match_key: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class DeceasedRecord(Base):
    __tablename__ = "deceased_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    reference_version_id: Mapped[int] = mapped_column(ForeignKey("reference_versions.id"), nullable=False, index=True)
    first_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    last_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    address_std: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    zip5: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    date_of_death: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    match_key: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class InactiveBankCustomer(Base):
    __tablename__ = "inactive_bank_customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    reference_version_id: Mapped[int] = mapped_column(ForeignKey("reference_versions.id"), nullable=False, index=True)
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("partners.id"), nullable=True, index=True)
    customer_id: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    first_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    last_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    address_std: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    zip5: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    customer_status: Mapped[str] = mapped_column(String(32), default="INACTIVE")
    inactive_date: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    match_key: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class DoNotMailRecord(Base):
    __tablename__ = "do_not_mail_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    reference_version_id: Mapped[int] = mapped_column(ForeignKey("reference_versions.id"), nullable=False, index=True)
    first_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    last_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    address_std: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    zip5: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    requested_date: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    match_key: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class ClientSuppressionRecord(Base):
    __tablename__ = "client_suppression_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    reference_version_id: Mapped[int] = mapped_column(ForeignKey("reference_versions.id"), nullable=False, index=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    first_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    last_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    address_std: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    zip5: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    added_date: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    match_key: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class PriorResponder(Base):
    __tablename__ = "prior_responders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    reference_version_id: Mapped[int] = mapped_column(ForeignKey("reference_versions.id"), nullable=False, index=True)
    first_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    last_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    address_std: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    zip5: Mapped[str | None] = mapped_column(PIIString(), nullable=True, index=True)
    campaign_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    response_date: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    match_key: Mapped[str] = mapped_column(String(512), nullable=False, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, index=True)


class PipelineVersion(Base):
    __tablename__ = "pipeline_versions"

    id: Mapped[int] = mapped_column(primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), index=True)
    status: Mapped[str] = mapped_column(String(16))
    steps: Mapped[list] = mapped_column(JSON)
    member_action: Mapped[str] = mapped_column(String(32))


class WidgetRelease(Base):
    __tablename__ = "widget_releases"

    id: Mapped[int] = mapped_column(primary_key=True)
    partner_id: Mapped[int | None] = mapped_column(ForeignKey("partners.id"), index=True)
    step: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100))
    category: Mapped[str] = mapped_column(String(40))
    version: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16))
    settings: Mapped[dict] = mapped_column(JSON)


class CustomWidgetDefinition(Base):
    """Executable definition attached to a versioned WidgetRelease."""
    __tablename__ = "custom_widget_definitions"

    widget_release_id: Mapped[int] = mapped_column(ForeignKey("widget_releases.id", ondelete="CASCADE"), primary_key=True)
    widget_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    stage_key: Mapped[str] = mapped_column(String(40), nullable=False)
    execution_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    source_code: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(String(500), default="")
    input_description: Mapped[str] = mapped_column(String(240), default="Candidate records")
    output_description: Mapped[str] = mapped_column(String(240), default="Updated records")
    data_owner: Mapped[str] = mapped_column(String(120), default="MarketFlow")
    settings_schema_json: Mapped[list] = mapped_column(JSON, default=list)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class PipelineWidget(Base):
    __tablename__ = "pipeline_widgets"

    pipeline_id: Mapped[int] = mapped_column(ForeignKey("pipeline_versions.id"), primary_key=True)
    step: Mapped[str] = mapped_column(String(32), primary_key=True)
    widget_id: Mapped[int] = mapped_column(ForeignKey("widget_releases.id"))


class PipelineConfiguration(Base):
    __tablename__ = "pipeline_configurations"

    pipeline_id: Mapped[int] = mapped_column(ForeignKey("pipeline_versions.id"), primary_key=True)
    stages: Mapped[dict] = mapped_column(JSON)


class RunPipeline(Base):
    __tablename__ = "run_pipelines"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    version_id: Mapped[int] = mapped_column(ForeignKey("pipeline_versions.id"))
    member_sources: Mapped[dict] = mapped_column(JSON)


class Run(Base):
    __tablename__ = "runs"

    pipeline_binding: Mapped[RunPipeline | None] = relationship()

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id"), nullable=False, index=True)
    product_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    campaign_target_states_json: Mapped[list] = mapped_column(JSON, default=list)
    ruleset_version_id: Mapped[int] = mapped_column(ForeignKey("ruleset_versions.id"), nullable=False)
    tolerance_ruleset_version_id: Mapped[int | None] = mapped_column(ForeignKey("ruleset_versions.id"), nullable=True)
    layout_version_id: Mapped[int | None] = mapped_column(ForeignKey("partner_layouts.id"), nullable=True, index=True)
    reference_version_ids: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="QUEUED", index=True)
    current_step: Mapped[str] = mapped_column(String(64), default="INTAKE")
    raw_file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    raw_file_uri: Mapped[str] = mapped_column(String(512), nullable=False)
    raw_checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mail_file_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    rejects_file_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    received_date: Mapped[str] = mapped_column(String(32), default="2026-12-08")
    triggered_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    intake_rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    failure_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    data_purged: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    purged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class LandingFile(Base):
    __tablename__ = "landing_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id"), nullable=False, index=True)
    object_key: Mapped[str] = mapped_column(String(512), nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    checksum_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    run_id: Mapped[str | None] = mapped_column(ForeignKey("runs.id"), nullable=True, index=True)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RunStepMetric(Base):
    __tablename__ = "run_step_metrics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), nullable=False, index=True)
    step_name: Mapped[str] = mapped_column(String(64), nullable=False)
    metric_name: Mapped[str] = mapped_column(String(64), default="reject_rate")
    in_count: Mapped[int] = mapped_column(Integer, default=0)
    passed_count: Mapped[int] = mapped_column(Integer, default=0)
    changed_count: Mapped[int] = mapped_column(Integer, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, default=0)
    tolerance_status: Mapped[str] = mapped_column(String(16), default="OK")  # OK, WARN, STOP, N/A, NOT_CONFIGURED
    reason_breakdown_json: Mapped[dict] = mapped_column(JSON, default=dict)
    checkpoint_uri: Mapped[str | None] = mapped_column(String(512), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("user_id", "run_id", "event_key", "channel", name="uq_notification_delivery"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), nullable=False, index=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    event_key: Mapped[str] = mapped_column(String(128), nullable=False)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    channel: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SandboxSimulation(Base):
    __tablename__ = "sandbox_simulations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), nullable=False, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False, index=True)
    draft_rules_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    draft_tolerances_json: Mapped[list] = mapped_column(JSON, default=list)
    original_result_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    simulated_result_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ProspectRecord(Base):
    __tablename__ = "prospect_records"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), nullable=False, index=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), nullable=False, index=True)
    raw_row_num: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    final_step: Mapped[str] = mapped_column(String(64), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    reason_codes_json: Mapped[list] = mapped_column(JSON, default=list)
    survivor_record_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    match_key: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    propensity_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    decile: Mapped[int | None] = mapped_column(Integer, nullable=True)
    key_code: Mapped[str | None] = mapped_column(String(128), nullable=True)
    first_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    last_name: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    address_1: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    address_2: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    city: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    state: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    zip_code: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    dob: Mapped[str | None] = mapped_column(PIIString(), nullable=True)
    last_mailed_date: Mapped[str | None] = mapped_column(PIIString(), nullable=True)


class RecordLineage(Base):
    __tablename__ = "record_lineage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    record_id: Mapped[str] = mapped_column(ForeignKey("prospect_records.id"), nullable=False, index=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), nullable=False, index=True)
    step_name: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason_codes_json: Mapped[list] = mapped_column(JSON, default=list)
    match_key: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    suppression_rule_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    before_snapshot_json: Mapped[dict] = mapped_column(EncryptedJSON(), default=dict)
    after_snapshot_json: Mapped[dict] = mapped_column(EncryptedJSON(), default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    payload_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", index=True)
    maker_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    checker_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(64), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    old_value_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    new_value_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    checker_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)


@event.listens_for(AuditLog, "before_update")
def prevent_audit_update(_, __, ___) -> None:
    raise RuntimeError("Audit logs are append-only and cannot be updated")


@event.listens_for(AuditLog, "before_delete")
def prevent_audit_delete(_, __) -> None:
    raise RuntimeError("Audit logs are append-only and cannot be deleted")
class MemberPopulation(Base):
    __tablename__ = "member_populations"

    id: Mapped[int] = mapped_column(primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="DRAFT")
    record_count: Mapped[int] = mapped_column(Integer)
    rows: Mapped[list] = mapped_column(EncryptedJSON())


class MediaLinkTable(Base):
    __tablename__ = "media_link_tables"

    id: Mapped[int] = mapped_column(primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="DRAFT")
    record_count: Mapped[int] = mapped_column(Integer)
    rows: Mapped[list] = mapped_column(EncryptedJSON())


class SeedAddressFile(Base):
    __tablename__ = "seed_address_files"

    id: Mapped[int] = mapped_column(primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), index=True)
    filename: Mapped[str] = mapped_column(String(255))
    status: Mapped[str] = mapped_column(String(16), default="DRAFT")
    record_count: Mapped[int] = mapped_column(Integer)
    rows: Mapped[list] = mapped_column(EncryptedJSON())


class ClientInstructions(Base):
    __tablename__ = "csi_flags"

    id: Mapped[int] = mapped_column(primary_key=True)
    partner_id: Mapped[int] = mapped_column(ForeignKey("partners.id"), index=True)
    status: Mapped[str] = mapped_column(String(16))
    flags: Mapped[dict] = mapped_column(JSON)


class RunInstructions(Base):
    __tablename__ = "run_client_instructions"

    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id"), primary_key=True)
    instructions_id: Mapped[int] = mapped_column(ForeignKey("csi_flags.id"))


class LayoutIntakePolicy(Base):
    __tablename__ = "layout_intake_policies"

    layout_id: Mapped[int] = mapped_column(ForeignKey("partner_layouts.id"), primary_key=True)
    settings: Mapped[dict] = mapped_column(JSON)
