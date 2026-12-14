import { ChangeEvent, useEffect, useState } from "react";
import { CheckCircle2, FileUp, Plus, Upload, XCircle } from "lucide-react";
import RulesetFields, { type RuleSectionKey } from "./RulesetFields";
import ThresholdRulesFields, { type ThresholdRule } from "./ThresholdRulesFields";

type ReferenceType = "CASS" | "NCOA" | "POLICYHOLDERS" | "DECEASED" | "INACTIVE_BANK_CUSTOMERS" | "DO_NOT_MAIL" | "PRIOR_RESPONDERS";
interface ReferenceVersion { id: number; ref_type: ReferenceType | "SUPPRESSION"; partner_id?: number | null; version_number: number; original_file_name: string | null; checksum_sha256: string; record_count: number; status: string; validation_errors: string[]; effective_from: string | null; published_at: string | null; }
interface Ruleset { id: number; version_number: number; partner_id: number | null; partner_name: string | null; display_name: string; section_key?: "ALL" | RuleSectionKey; status: string; is_active: boolean; effective_from: string | null; effective_to: string | null; published_at: string | null; validation_rules: Record<string, unknown>; hygiene_rules: Record<string, unknown>; match_key_config: Record<string, unknown>; scoring_config: Record<string, unknown>; tolerance_rules?: ThresholdRule[]; }
interface Partner { id: number; name: string; code: string; }
interface Props { section?: "rules" | "postal"; onAuditEvent?: () => void; partnerScopedReferences?: boolean; }
interface RuleForm { validation: Record<string, unknown>; hygiene: Record<string, unknown>; matchKey: Record<string, unknown>; scoring: Record<string, unknown>; toleranceRules: ThresholdRule[]; effectiveFrom: string; effectiveTo: string; }

function localDateTimeInput(value?: string | null): string {
  const date = value ? new Date(value) : new Date();
  const pad = (part: number) => String(part).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

const DEFAULT_RULE_FORM: RuleForm = {
  validation: { required_fields: ["first_name", "last_name", "address_1", "city", "state", "zip"], min_age: 18, max_age: 95, junk_values: ["TEST", "N/A", "NA", "UNKNOWN"] },
  hygiene: {},
  matchKey: { fields: ["last_name", "address_1", "zip5"], level: "INDIVIDUAL" },
  scoring: { base_score: 0, preferred_states: ["IL", "OH", "MI", "WI"], state_boost: 20, attribute_boosts: {} },
  toleranceRules: [
    { step_name: "VALIDATION", metric_name: "reject_rate", warn_threshold_pct: 5, stop_threshold_pct: 10 },
    { step_name: "CASS", metric_name: "reject_rate", warn_threshold_pct: 5, stop_threshold_pct: 8 },
    { step_name: "DEDUPLICATION", metric_name: "reject_rate", warn_threshold_pct: 5, stop_threshold_pct: 15 },
    { step_name: "SUPPRESSION", metric_name: "reject_rate", warn_threshold_pct: 10, stop_threshold_pct: 25 },
  ],
  effectiveFrom: localDateTimeInput(),
  effectiveTo: "",
};
const RULE_SECTIONS: { key: RuleSectionKey; label: string }[] = [
  { key: "VALIDATION", label: "Validation" }, { key: "HYGIENE", label: "Hygiene" },
  { key: "MATCHING", label: "Matching & deduplication" }, { key: "SCORING", label: "Selection scoring" }, { key: "TOLERANCE", label: "Threshold rules" },
];

function rulesObject(value: unknown): Record<string, unknown> {
  const parsed = typeof value === "string" ? JSON.parse(value) : value;
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Each rules section must be an object.");
  return parsed as Record<string, unknown>;
}

function scoringRules(value: unknown): Record<string, unknown> {
  const scoring = rulesObject(value);
  delete scoring.partner_boosts;
  return { ...scoring, base_score: 0, attribute_boosts: rulesObject(scoring.attribute_boosts || {}) };
}

function thresholdsFor(item: Ruleset, partnerId: string): ThresholdRule[] {
  const effective = new Map<string, ThresholdRule>();
  for (const rule of item.tolerance_rules || []) {
    if (rule.partner_id !== null && rule.partner_id !== undefined && Number(rule.partner_id) !== Number(partnerId)) continue;
    const key = `${rule.step_name}:${rule.metric_name}`;
    if (!effective.has(key) || Number(rule.partner_id) === Number(partnerId)) effective.set(key, { ...rule });
  }
  return [...effective.values()];
}

export default function ConfigurationManagementPanel({section = "rules", partnerScopedReferences = false}: Props) {
  const [references, setReferences] = useState<ReferenceVersion[]>([]);
  const [rulesets, setRulesets] = useState<Ruleset[]>([]);
  const [partners, setPartners] = useState<Partner[]>([]);
  const [partnerId, setPartnerId] = useState("");
  const [form, setForm] = useState<RuleForm>(DEFAULT_RULE_FORM);
  const [dirty, markDirty] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [activeSection, setActiveSection] = useState<RuleSectionKey>("VALIDATION");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const token = () => sessionStorage.getItem("mf_token") || "";
  const headers = () => ({ Authorization: `Bearer ${token()}` });
  const displayReferences = references.filter((item) => item.ref_type === "CASS" || item.ref_type === "NCOA");

  async function refresh() {
    const [referenceResponse, rulesetResponse, partnerResponse] = await Promise.all([fetch("/api/v1/reference-data", { headers: headers() }), fetch("/api/v1/rulesets", { headers: headers() }), fetch("/api/v1/partners", { headers: headers() })]);
    if (referenceResponse.ok) setReferences(await referenceResponse.json());
    if (rulesetResponse.ok) setRulesets(await rulesetResponse.json());
    if (partnerResponse.ok) { const data: Partner[] = await partnerResponse.json(); setPartners(data); setPartnerId((current) => current || (data[0] ? String(data[0].id) : "")); }
  }
  useEffect(() => { void refresh(); }, []);

  async function upload(type: ReferenceType, event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setError(""); setMessage("");
    const body = new FormData(); body.append("file", file);
    if (partnerScopedReferences) { if (!partnerId) { setError("Choose a partner before uploading postal reference data."); event.target.value = ""; return; } body.append("partner_id", partnerId); }
    const response = await fetch(`/api/v1/reference-data/${type}/upload`, { method: "POST", headers: headers(), body });
    if (!response.ok) setError(await response.text()); else { const result: ReferenceVersion = await response.json(); setMessage(`${type} version ${result.version_number} uploaded with status ${result.status}.`); await refresh(); }
    event.target.value = "";
  }

  async function publishReference(id: number) {
    const response = await fetch(`/api/v1/reference-data/${id}/publish`, { method: "POST", headers: headers() });
    if (!response.ok) setError(await response.text()); else { setMessage("Reference version published."); await refresh(); }
  }

  function selectRuleset(item: Ruleset) {
    markDirty(false);
    setEditingId(item.status === "DRAFT" ? item.id : null);
    try {
      if (item.partner_id) setPartnerId(String(item.partner_id));
      if (item.section_key && item.section_key !== "ALL") setActiveSection(item.section_key);
      setForm({ validation: rulesObject(item.validation_rules || {}), hygiene: rulesObject(item.hygiene_rules || {}), matchKey: rulesObject(item.match_key_config || {}), scoring: scoringRules(item.scoring_config || {}), toleranceRules: thresholdsFor(item, String(item.partner_id ?? partnerId)), effectiveFrom: item.effective_from ? localDateTimeInput(item.effective_from) : "", effectiveTo: item.effective_to ? localDateTimeInput(item.effective_to) : "" });
      setError("");
    } catch { setError("This ruleset contains an invalid rules section and cannot be edited."); }
  }

  function startNewDraft(targetSection = activeSection, targetPartnerId = partnerId) {
    const source = rulesets.find((item) => item.status === "PUBLISHED" && String(item.partner_id ?? "") === targetPartnerId && item.section_key === targetSection)
      ?? rulesets.find((item) => item.status === "PUBLISHED" && String(item.partner_id ?? "") === targetPartnerId && (item.section_key || "ALL") === "ALL")
      ?? rulesets.find((item) => item.status === "PUBLISHED" && item.partner_id === null && (item.section_key || "ALL") === "ALL");
    setEditingId(null); markDirty(false);
    if (!source) { setForm({ ...DEFAULT_RULE_FORM, effectiveFrom: localDateTimeInput(), effectiveTo: "" }); return; }
    try {
      setForm({ validation: rulesObject(source.validation_rules || {}), hygiene: rulesObject(source.hygiene_rules || {}), matchKey: rulesObject(source.match_key_config || {}), scoring: scoringRules(source.scoring_config || {}), toleranceRules: thresholdsFor(source, targetPartnerId), effectiveFrom: localDateTimeInput(), effectiveTo: "" });
    } catch { setForm({ ...DEFAULT_RULE_FORM, effectiveFrom: localDateTimeInput(), effectiveTo: "" }); }
  }

  async function saveRuleset() {
    setError(""); setMessage("");
    try {
      const validation = rulesObject(form.validation);
      const hygiene = rulesObject(form.hygiene);
      const matchKey = rulesObject(form.matchKey);
      const scoring = rulesObject(form.scoring);
      if (!editingId && !partnerId) throw new Error("Choose a partner for this ruleset.");
      if (activeSection === "MATCHING" && (!Array.isArray(matchKey.fields) || matchKey.fields.length === 0)) throw new Error("Choose at least one match-key field.");
      if (activeSection === "VALIDATION" && (!Array.isArray(validation.required_fields) || validation.required_fields.length === 0)) throw new Error("Choose at least one required field.");
      if (activeSection === "VALIDATION" && validation.min_age !== undefined && validation.max_age !== undefined && Number(validation.min_age) > Number(validation.max_age)) throw new Error("Minimum age must not exceed maximum age.");
      if (activeSection === "SCORING" && Array.isArray(scoring.age_bands) && scoring.age_bands.some((band) => { const item = band as Record<string, unknown>; return !Number.isFinite(Number(item.min_age)) || !Number.isFinite(Number(item.max_age)) || Number(item.min_age) > Number(item.max_age); })) throw new Error("Each age band needs a valid age range.");
      if (activeSection === "TOLERANCE" && form.toleranceRules.some((rule) => rule.stop_threshold_pct < rule.warn_threshold_pct)) throw new Error("Each stop threshold must be at least its warning threshold.");
      if (activeSection === "TOLERANCE" && new Set(form.toleranceRules.map((rule) => `${rule.step_name}:${rule.metric_name}`)).size !== form.toleranceRules.length) throw new Error("Each step and metric can have only one threshold rule.");
      if (form.effectiveFrom && form.effectiveTo && new Date(form.effectiveTo) <= new Date(form.effectiveFrom)) throw new Error("Effective to must be after effective from.");
      const payload = { section_key: editingId ? (rulesets.find((item) => item.id === editingId)?.section_key || "ALL") : activeSection, partner_id: editingId ? (rulesets.find((item) => item.id === editingId)?.partner_id ?? null) : Number(partnerId), validation_rules: validation, hygiene_rules: hygiene, match_key_config: matchKey, scoring_config: { ...scoring, base_score: 0 }, tolerance_rules: form.toleranceRules, effective_from: form.effectiveFrom ? new Date(form.effectiveFrom).toISOString() : null, effective_to: form.effectiveTo ? new Date(form.effectiveTo).toISOString() : null };
      const response = await fetch(editingId ? `/api/v1/rulesets/${editingId}` : "/api/v1/rulesets", { method: editingId ? "PUT" : "POST", headers: { ...headers(), "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      if (!response.ok) throw new Error(await response.text());
      const saved: Ruleset = await response.json();
      setEditingId(saved.id); markDirty(false);
      setMessage(editingId ? "Draft ruleset updated." : "Draft ruleset created."); await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Could not save the ruleset."); }
  }

  async function publishRuleset() {
    if (!editingId || dirty) return;
    const response = await fetch(`/api/v1/rulesets/${editingId}/publish`, { method: "POST", headers: headers() });
    if (!response.ok) setError(await response.text()); else { setMessage("Ruleset published."); setEditingId(null); await refresh(); }
  }

  return <div data-config-panel="true" style={{ display: "grid", gap: 20 }}>
    {partnerScopedReferences && section === "postal" && <label style={{ ...labelStyle, maxWidth: 360 }}>Partner<select value={partnerId} onChange={(e) => setPartnerId(e.target.value)} style={inputStyle}><option value="">Choose partner</option>{partners.map((partner) => <option key={partner.id} value={partner.id}>{partner.name} ({partner.code})</option>)}</select></label>}
    {error && <div style={errorStyle}>{error}</div>}{message && <div style={messageStyle}>{message}</div>}
    {section === "postal" && <section style={panelStyle}><div style={sectionHeader}><div><h2 style={h2Style}>Postal reference data</h2><p style={descriptionStyle}>Upload a CASS or NCOA file, review its validation result, then publish it for use in a pipeline.</p></div><FileUp size={20} color="#162623" /></div><div style={referenceGrid}>{REFERENCE_TYPES.filter(r=>r.type==="CASS"||r.type==="NCOA").map((item) => <div key={item.type} style={referenceCard}><strong>{item.label}</strong><p style={descriptionStyle}>{item.description}</p><label style={uploadButton}><Upload size={14} /> Upload<input type="file" accept=".csv,.parquet,.xlsx" onChange={(event) => void upload(item.type, event)} style={{ display: "none" }} /></label></div>)}</div><h3 style={h3Style}>Version history</h3><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Type</th><th style={thStyle}>Version</th><th style={thStyle}>File</th><th style={thStyle}>Rows</th><th style={thStyle}>Status</th><th style={thStyle}>Action</th></tr></thead><tbody>{displayReferences.map((item) => <tr key={item.id} style={bodyRow}><td style={tdStyle}>{item.ref_type}</td><td style={tdStyle}>v{item.version_number}</td><td style={tdStyle}>{item.original_file_name || "—"}</td><td style={tdStyle}>{item.record_count.toLocaleString()}</td><td style={tdStyle}><Status status={item.status} />{item.validation_errors.length > 0 && <div style={smallError}>{item.validation_errors.join(" ")}</div>}</td><td style={tdStyle}>{item.status === "VALIDATED" && <button type="button" onClick={() => void publishReference(item.id)} style={smallButton}>Publish</button>}</td></tr>)}{displayReferences.length === 0 && <tr><td colSpan={6} style={emptyCell}>No reference versions yet.</td></tr>}</tbody></table></section>}
    {section === "rules" && <section style={panelStyle}>
      <div style={sectionHeader}><div><h2 style={h2Style}>Business Rules Management</h2><p style={descriptionStyle}>Create independent, partner specific versions for each pipeline stage.</p></div><button type="button" onClick={() => startNewDraft()} style={smallButton}><Plus size={14} /> New {RULE_SECTIONS.find((item) => item.key === activeSection)?.label} draft</button></div>
      <label style={{ ...labelStyle, maxWidth: 360, marginTop: 12 }}>Partner<select value={partnerId} onChange={(e) => { setPartnerId(e.target.value); startNewDraft(activeSection, e.target.value); }} style={inputStyle}><option value="">Choose partner</option>{partners.map((partner) => <option key={partner.id} value={partner.id}>{partner.name} ({partner.code})</option>)}</select></label>
      <nav aria-label="Rule categories" style={{ display: "flex", flexWrap: "wrap", gap: 8, margin: "16px 0" }}>{RULE_SECTIONS.map((item) => <button key={item.key} type="button" aria-pressed={activeSection === item.key} onClick={() => { if (dirty && !window.confirm("Discard unsaved edits and switch rule category?")) return; setActiveSection(item.key); startNewDraft(item.key); }} style={{ ...smallButton, background: activeSection === item.key ? "#162623" : "#E5EEE4", color: activeSection === item.key ? "#FFFFFF" : "#162623" }}>{item.label}</button>)}</nav>
      <p style={descriptionStyle}>Each category has its own version history and can be selected separately on the matching pipeline stage. Existing combined versions remain available for compatibility.</p>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(220px, .75fr) minmax(0, 1.5fr)", gap: 18 }}>
        <div><h3 style={h3Style}>{RULE_SECTIONS.find((item) => item.key === activeSection)?.label} version history</h3>{rulesets.filter((item) => (String(item.partner_id ?? "") === partnerId || item.partner_id === null) && ((item.section_key || "ALL") === activeSection || (item.section_key || "ALL") === "ALL")).map((item) => <button key={item.id} type="button" onClick={() => selectRuleset(item)} style={ruleVersionButton(item.id === editingId)}><span>{item.display_name} · {item.section_key && item.section_key !== "ALL" ? item.section_key.toLowerCase() : "combined"}</span><Status status={item.status} /><small>{item.effective_from ? new Date(item.effective_from).toLocaleString() : "No effective date"}</small></button>)}{rulesets.filter((item) => (String(item.partner_id ?? "") === partnerId || item.partner_id === null) && ((item.section_key || "ALL") === activeSection || (item.section_key || "ALL") === "ALL")).length === 0 && <p style={descriptionStyle}>No versions for this partner and category yet.</p>}</div>
        <div><h3 style={h3Style}>{editingId ? "Edit draft ruleset" : "New draft ruleset"}</h3><div style={dateGrid}><label style={labelStyle}>Effective from<input type="datetime-local" value={form.effectiveFrom} onChange={(e) => {markDirty(true);setForm({ ...form, effectiveFrom: e.target.value });}} style={inputStyle} /></label><label style={labelStyle}>Effective to (optional)<input type="datetime-local" value={form.effectiveTo} onChange={(e) => {markDirty(true);setForm({ ...form, effectiveTo: e.target.value });}} style={inputStyle} /></label></div><p style={descriptionStyle}>Published versions can be selected on the matching pipeline stage. Times use your local timezone.</p>
          {activeSection === "TOLERANCE" ? <ThresholdRulesFields value={form.toleranceRules} onChange={(toleranceRules) => { markDirty(true); setForm((current) => ({ ...current, toleranceRules })); }} /> : <RulesetFields form={form} sectionKey={activeSection} onChange={(change) => {markDirty(true);setForm((current) => ({ ...current, ...change }));}} />}
          <div style={{ display: "flex", gap: 8, marginTop: 12 }}><button type="button" onClick={() => void saveRuleset()} style={primaryButtonStyle}>Save draft</button>{editingId && <button type="button" disabled={dirty} title={dirty?"Save your changes before publishing":undefined} onClick={() => void publishRuleset()} style={publishButtonStyle}>Publish version</button>}</div>
        </div>
      </div>
    </section>}
  </div>;
}

function Status({ status }: { status: string }) { return <span style={status === "PUBLISHED" ? publishedBadge : status === "VALIDATED" ? validatedBadge : status === "INVALID" ? invalidBadge : draftBadge}>{status}</span>; }
const REFERENCE_TYPES: { type: ReferenceType; label: string; description: string }[] = [
  { type: "CASS", label: "CASS reference data", description: "Address, ZIP+4, and DPV simulation data." },
  { type: "NCOA", label: "NCOA reference data", description: "Mover and new-address simulation data." },
  { type: "POLICYHOLDERS", label: "Policyholders", description: "People who already hold policies and should not receive acquisition mail." },
  { type: "DECEASED", label: "Deceased records", description: "Records used to remove deceased people from mailing." },
  { type: "DO_NOT_MAIL", label: "Do-not-mail records", description: "People who opted out of postal contact." },
  { type: "PRIOR_RESPONDERS", label: "Prior responders", description: "People who already responded to an earlier campaign." },
];
const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const sectionHeader: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const h2Style: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const h3Style: React.CSSProperties = { margin: "18px 0 10px", fontSize: 14, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 14px", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const referenceGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: 12, margin: "16px 0 20px" };
const referenceCard: React.CSSProperties = { border: "1px solid #D5DDD6", borderRadius: 6, padding: 14, background: "#F6F4E8" };
const uploadButton: React.CSSProperties = { display: "inline-flex", alignItems: "center", gap: 6, padding: "7px 10px", borderRadius: 5, background: "#162623", color: "#F6F4E8", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600, whiteSpace: "nowrap" };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B", verticalAlign: "top" };
const emptyCell: React.CSSProperties = { padding: 20, textAlign: "center", color: "#64748B" };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12.5 };
const dateGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 10 };
const buttonBase = { display: "inline-flex", alignItems: "center", gap: 6, padding: "7px 11px", borderRadius: 5, fontSize: 12, fontWeight: 600, cursor: "pointer" };
const smallButton: React.CSSProperties = { ...buttonBase, border: "1px solid #C0E1D2", background: "#E5EEE4", color: "#162623" };
const primaryButtonStyle: React.CSSProperties = { ...buttonBase, border: "1px solid #162623", background: "#162623", color: "#F6F4E8" };
const publishButtonStyle: React.CSSProperties = { ...buttonBase, border: "1px solid #DC9B9B", background: "#FDECEC", color: "#8B2C2C" };
const statusBase: React.CSSProperties = { display: "inline-block", borderRadius: 10, padding: "3px 7px", fontSize: 10.5, fontWeight: 700 };
const publishedBadge: React.CSSProperties = { ...statusBase, color: "#166534", background: "#DCFCE7" };
const validatedBadge: React.CSSProperties = { ...statusBase, color: "#1D4ED8", background: "#DBEAFE" };
const invalidBadge: React.CSSProperties = { ...statusBase, color: "#991B1B", background: "#FEE2E2" };
const draftBadge: React.CSSProperties = { ...statusBase, color: "#92400E", background: "#FEF3C7" };
const smallError: React.CSSProperties = { color: "#991B1B", marginTop: 5, maxWidth: 240 };
const errorStyle: React.CSSProperties = { padding: 10, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", borderRadius: 5, fontSize: 12.5 };
const messageStyle: React.CSSProperties = { padding: 10, background: "#DCFCE7", border: "1px solid #86EFAC", color: "#166534", borderRadius: 5, fontSize: 12.5 };
function ruleVersionButton(selected: boolean): React.CSSProperties { return { width: "100%", display: "grid", gridTemplateColumns: "1fr auto", gap: 5, textAlign: "left", padding: 10, marginBottom: 7, border: selected ? "1px solid #162623" : "1px solid #D5DDD6", borderRadius: 5, background: selected ? "#E5EEE4" : "#FFFFFF", cursor: "pointer", color: "#0F172A" }; }
