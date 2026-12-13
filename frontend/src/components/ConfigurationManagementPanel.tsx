import { ChangeEvent, useEffect, useState } from "react";
import { CheckCircle2, FileUp, Plus, Upload, XCircle } from "lucide-react";
import RulesetFields from "./RulesetFields";

type ReferenceType = "CASS" | "NCOA" | "POLICYHOLDERS" | "DECEASED" | "INACTIVE_BANK_CUSTOMERS" | "DO_NOT_MAIL" | "PRIOR_RESPONDERS";
interface ReferenceVersion { id: number; ref_type: ReferenceType | "SUPPRESSION"; version_number: number; original_file_name: string | null; checksum_sha256: string; record_count: number; status: string; validation_errors: string[]; effective_from: string | null; published_at: string | null; }
interface Ruleset { id: number; version_number: number; status: string; is_active: boolean; effective_from: string | null; effective_to: string | null; published_at: string | null; validation_rules: Record<string, unknown>; hygiene_rules: Record<string, unknown>; match_key_config: Record<string, unknown>; scoring_config: Record<string, unknown>; }
interface Props { section?: "rules" | "postal"; onAuditEvent?: () => void; }
interface RuleForm { validation: Record<string, unknown>; hygiene: Record<string, unknown>; matchKey: Record<string, unknown>; scoring: Record<string, unknown>; effectiveFrom: string; effectiveTo: string; }

function localDateTimeInput(value?: string | null): string {
  const date = value ? new Date(value) : new Date();
  const pad = (part: number) => String(part).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

const DEFAULT_RULE_FORM: RuleForm = {
  validation: { required_fields: ["first_name", "last_name", "address_1", "city", "state", "zip"], min_age: 18, max_age: 95, junk_values: ["TEST", "N/A", "NA", "UNKNOWN"] },
  hygiene: {},
  matchKey: { fields: ["last_name", "address_1", "zip5"], level: "INDIVIDUAL" },
  scoring: { base_score: 0, preferred_states: ["IL", "OH", "MI", "WI"], state_boost: 20 },
  effectiveFrom: localDateTimeInput(),
  effectiveTo: "",
};

function rulesObject(value: unknown): Record<string, unknown> {
  const parsed = typeof value === "string" ? JSON.parse(value) : value;
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("Each rules section must be an object.");
  return parsed as Record<string, unknown>;
}

export default function ConfigurationManagementPanel({section = "rules"}: Props) {
  const [references, setReferences] = useState<ReferenceVersion[]>([]);
  const [rulesets, setRulesets] = useState<Ruleset[]>([]);
  const [form, setForm] = useState<RuleForm>(DEFAULT_RULE_FORM);
  const [dirty, markDirty] = useState(false);
  const [editingId, setEditingId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const token = () => sessionStorage.getItem("mf_token") || "";
  const headers = () => ({ Authorization: `Bearer ${token()}` });
  const displayReferences = references.filter((item) => item.ref_type === "CASS" || item.ref_type === "NCOA");

  async function refresh() {
    const [referenceResponse, rulesetResponse] = await Promise.all([fetch("/api/v1/reference-data", { headers: headers() }), fetch("/api/v1/rulesets", { headers: headers() })]);
    if (referenceResponse.ok) setReferences(await referenceResponse.json());
    if (rulesetResponse.ok) setRulesets(await rulesetResponse.json());
  }
  useEffect(() => { void refresh(); }, []);

  async function upload(type: ReferenceType, event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setError(""); setMessage("");
    const body = new FormData(); body.append("file", file);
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
      setForm({ validation: rulesObject(item.validation_rules || {}), hygiene: rulesObject(item.hygiene_rules || {}), matchKey: rulesObject(item.match_key_config || {}), scoring: { ...rulesObject(item.scoring_config || {}), base_score: 0 }, effectiveFrom: item.effective_from ? localDateTimeInput(item.effective_from) : "", effectiveTo: item.effective_to ? localDateTimeInput(item.effective_to) : "" });
      setError("");
    } catch { setError("This ruleset contains an invalid rules section and cannot be edited."); }
  }

  async function saveRuleset() {
    setError(""); setMessage("");
    try {
      const validation = rulesObject(form.validation);
      const hygiene = rulesObject(form.hygiene);
      const matchKey = rulesObject(form.matchKey);
      const scoring = rulesObject(form.scoring);
      if (!Array.isArray(matchKey.fields) || matchKey.fields.length === 0) throw new Error("Choose at least one match-key field.");
      if (!Array.isArray(validation.required_fields) || validation.required_fields.length === 0) throw new Error("Choose at least one required field.");
      if (validation.min_age !== undefined && validation.max_age !== undefined && Number(validation.min_age) > Number(validation.max_age)) throw new Error("Minimum age must not exceed maximum age.");
      if (Array.isArray(scoring.age_bands) && scoring.age_bands.some((band) => { const item = band as Record<string, unknown>; return !Number.isFinite(Number(item.min_age)) || !Number.isFinite(Number(item.max_age)) || Number(item.min_age) > Number(item.max_age); })) throw new Error("Each age band needs a valid age range.");
      if (form.effectiveFrom && form.effectiveTo && new Date(form.effectiveTo) <= new Date(form.effectiveFrom)) throw new Error("Effective to must be after effective from.");
      const payload = { validation_rules: validation, hygiene_rules: hygiene, match_key_config: matchKey, scoring_config: { ...scoring, base_score: 0 }, effective_from: form.effectiveFrom ? new Date(form.effectiveFrom).toISOString() : null, effective_to: form.effectiveTo ? new Date(form.effectiveTo).toISOString() : null };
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
    {error && <div style={errorStyle}>{error}</div>}{message && <div style={messageStyle}>{message}</div>}
    {section === "postal" && <section style={panelStyle}><div style={sectionHeader}><div><h2 style={h2Style}>Postal reference data</h2><p style={descriptionStyle}>Upload a CASS or NCOA file, review its validation result, then publish it for use in a pipeline.</p></div><FileUp size={20} color="#162623" /></div><div style={referenceGrid}>{REFERENCE_TYPES.filter(r=>r.type==="CASS"||r.type==="NCOA").map((item) => <div key={item.type} style={referenceCard}><strong>{item.label}</strong><p style={descriptionStyle}>{item.description}</p><label style={uploadButton}><Upload size={14} /> Upload<input type="file" accept=".csv,.parquet,.xlsx" onChange={(event) => void upload(item.type, event)} style={{ display: "none" }} /></label></div>)}</div><h3 style={h3Style}>Version history</h3><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Type</th><th style={thStyle}>Version</th><th style={thStyle}>File</th><th style={thStyle}>Rows</th><th style={thStyle}>Status</th><th style={thStyle}>Action</th></tr></thead><tbody>{displayReferences.map((item) => <tr key={item.id} style={bodyRow}><td style={tdStyle}>{item.ref_type}</td><td style={tdStyle}>v{item.version_number}</td><td style={tdStyle}>{item.original_file_name || "—"}</td><td style={tdStyle}>{item.record_count.toLocaleString()}</td><td style={tdStyle}><Status status={item.status} />{item.validation_errors.length > 0 && <div style={smallError}>{item.validation_errors.join(" ")}</div>}</td><td style={tdStyle}>{item.status === "VALIDATED" && <button type="button" onClick={() => void publishReference(item.id)} style={smallButton}>Publish</button>}</td></tr>)}{displayReferences.length === 0 && <tr><td colSpan={6} style={emptyCell}>No reference versions yet.</td></tr>}</tbody></table></section>}
    {section === "rules" && <section style={panelStyle}>
      <div style={sectionHeader}><div><h2 style={h2Style}>Business Rules Management</h2><p style={descriptionStyle}>Set validation, address cleanup, matching, and scoring rules for future runs.</p></div><button type="button" onClick={() => { setEditingId(null); setForm({ ...DEFAULT_RULE_FORM, effectiveFrom: localDateTimeInput() }); }} style={smallButton}><Plus size={14} /> New draft</button></div>
      <div style={{ display: "grid", gridTemplateColumns: "minmax(220px, .75fr) minmax(0, 1.5fr)", gap: 18 }}>
        <div><h3 style={h3Style}>Ruleset history</h3>{rulesets.map((item) => <button key={item.id} type="button" onClick={() => selectRuleset(item)} style={ruleVersionButton(item.id === editingId)}><span>Version {item.version_number}</span><Status status={item.status} /><small>{item.effective_from ? new Date(item.effective_from).toLocaleString() : "No effective date"}</small></button>)}{rulesets.length === 0 && <p style={descriptionStyle}>No rulesets yet.</p>}</div>
        <div><h3 style={h3Style}>{editingId ? "Edit draft ruleset" : "New draft ruleset"}</h3><div style={dateGrid}><label style={labelStyle}>Effective from<input type="datetime-local" value={form.effectiveFrom} onChange={(e) => {markDirty(true);setForm({ ...form, effectiveFrom: e.target.value });}} style={inputStyle} /></label><label style={labelStyle}>Effective to (optional)<input type="datetime-local" value={form.effectiveTo} onChange={(e) => {markDirty(true);setForm({ ...form, effectiveTo: e.target.value });}} style={inputStyle} /></label></div><p style={descriptionStyle}>Published rules apply to new runs from the start time until, but not including, the end time. Times use your local timezone.</p>
          <RulesetFields form={form} onChange={(change) => {markDirty(true);setForm((current) => ({ ...current, ...change }));}} />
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
