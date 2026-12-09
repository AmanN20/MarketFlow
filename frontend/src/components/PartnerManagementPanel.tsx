import { FormEvent, useState } from "react";
import { Edit2, Eye, Plus, ToggleLeft, ToggleRight, X } from "lucide-react";

interface PartnerLayout { id: number; version: number; file_format: string; column_map: Record<string, string>; }
interface PartnerSummary { id: number; code: string; name: string; contacts: Record<string, string>; delivery_schedule_cron: string; landing_prefix: string; is_active: boolean; layout?: PartnerLayout | null; }
interface ToleranceRule { step_name: string; metric_name: string; warn_threshold_pct: number; stop_threshold_pct: number; is_partner_override?: boolean; is_effective?: boolean; }
interface PartnerDetail extends PartnerSummary { tolerances: ToleranceRule[]; campaigns: { id: number; name: string; product_code: string }[]; }
interface FormState { code: string; name: string; contactPerson: string; email: string; phone: string; landingPrefix: string; frequency: "daily" | "weekly" | "monthly"; day: string; time: string; active: boolean; }
interface Props { partners: PartnerSummary[]; onPartnersChanged: () => void; }

const DEFAULT_TOLERANCES: ToleranceRule[] = [
  { step_name: "VALIDATION", metric_name: "REJECT_RATE", warn_threshold_pct: 5, stop_threshold_pct: 10 },
  { step_name: "CASS", metric_name: "REJECT_RATE", warn_threshold_pct: 5, stop_threshold_pct: 8 },
  { step_name: "DEDUPLICATION", metric_name: "REJECT_RATE", warn_threshold_pct: 5, stop_threshold_pct: 15 },
  { step_name: "SUPPRESSION", metric_name: "REJECT_RATE", warn_threshold_pct: 10, stop_threshold_pct: 25 },
];

export default function PartnerManagementPanel({ partners, onPartnersChanged }: Props) {
  const [selected, setSelected] = useState<PartnerDetail | null>(null);
  const [editing, setEditing] = useState<PartnerDetail | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [form, setForm] = useState<FormState>(blankForm());
  const [tolerances, setTolerances] = useState<ToleranceRule[]>(cloneDefaults());
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const token = () => sessionStorage.getItem("mf_token") || "";

  async function viewPartner(id: number) {
    const response = await fetch(`/api/v1/partners/${id}`, { headers: { Authorization: `Bearer ${token()}` } });
    if (response.ok) setSelected(await response.json());
  }

  function openCreate() {
    setError(""); setMessage(""); setEditing(null); setForm(blankForm()); setTolerances(cloneDefaults()); setFormOpen(true);
  }

  async function openEdit(partner: PartnerSummary) {
    const response = await fetch(`/api/v1/partners/${partner.id}`, { headers: { Authorization: `Bearer ${token()}` } });
    if (!response.ok) return;
    const detail: PartnerDetail = await response.json();
    const overrides = detail.tolerances.filter((rule) => rule.is_partner_override);
    setError(""); setMessage(""); setSelected(null); setEditing(detail); setFormOpen(true);
    const schedule = parseSchedule(detail.delivery_schedule_cron);
    setForm({ code: detail.code, name: detail.name, contactPerson: detail.contacts?.contact_person || "", email: detail.contacts?.email || "", phone: detail.contacts?.phone || "", landingPrefix: detail.landing_prefix, ...schedule, active: detail.is_active });
    setTolerances(overrides.length ? overrides.map((rule) => ({ ...rule })) : cloneDefaults());
  }

  async function submit(event: FormEvent) {
    event.preventDefault(); setLoading(true); setError("");
    try {
      const payload = { code: form.code, name: form.name, contacts_json: { contact_person: form.contactPerson, email: form.email, phone: form.phone }, delivery_schedule_cron: buildCron(form), landing_prefix: form.landingPrefix, is_active: form.active };
      const endpoint = editing ? `/api/v1/partners/${editing.id}` : "/api/v1/partners";
      const response = await fetch(endpoint, { method: editing ? "PUT" : "POST", headers: { Authorization: `Bearer ${token()}`, "Content-Type": "application/json" }, body: JSON.stringify(payload) });
      if (!response.ok) throw new Error(await response.text());
      const saved: PartnerDetail = await response.json();
      const toleranceResponse = await fetch(`/api/v1/partners/${saved.id}/tolerances`, { method: "PUT", headers: { Authorization: `Bearer ${token()}`, "Content-Type": "application/json" }, body: JSON.stringify({ rules: tolerances }) });
      let notice = "";
      if (!toleranceResponse.ok) {
        const toleranceError = await toleranceResponse.text();
        if (toleranceResponse.status === 400 && toleranceError.includes("No active ruleset is configured")) {
          notice = "Partner saved. Publish an active ruleset before configuring tolerance overrides.";
        } else {
          throw new Error(toleranceError);
        }
      }
      setEditing(null); setFormOpen(false); setMessage(notice); onPartnersChanged(); await viewPartner(saved.id);
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to save partner"); }
    finally { setLoading(false); }
  }

  async function toggleStatus(partner: PartnerSummary) {
    const response = await fetch(`/api/v1/partners/${partner.id}`, { method: "PUT", headers: { Authorization: `Bearer ${token()}`, "Content-Type": "application/json" }, body: JSON.stringify({ is_active: !partner.is_active }) });
    if (response.ok) onPartnersChanged();
  }

  return <div style={{ display: "grid", gap: 16 }}>
    {message && <div style={messageStyle}>{message}</div>}
    <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center", flexWrap: "wrap" }}><div><h2 style={h2Style}>Partner Administration</h2><p style={descriptionStyle}>Manage partner profiles, contacts, schedules, status, and tolerance overrides.</p></div><button type="button" onClick={openCreate} style={primaryButtonStyle}><Plus size={15} /> Add Partner</button></div>
    <section style={panelStyle}><div style={{ overflowX: "auto" }}><table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}><thead><tr style={{ background: "#E5EEE4", textAlign: "left" }}><th style={thStyle}>Partner</th><th style={thStyle}>Contact</th><th style={thStyle}>Delivery schedule</th><th style={thStyle}>Saved layout</th><th style={thStyle}>Status</th><th style={thStyle}>Actions</th></tr></thead><tbody>{partners.map((partner) => <tr key={partner.id} style={{ borderTop: "1px solid #E2E8F0" }}><td style={tdStyle}><div style={{ fontWeight: 700 }}>{partner.name}</div><code>{partner.code}</code></td><td style={tdStyle}>{partner.contacts?.contact_person || "—"}<div style={{ color: "#64748B" }}>{partner.contacts?.email || "No email"}</div></td><td style={tdStyle}>{describeSchedule(partner.delivery_schedule_cron)}</td><td style={tdStyle}>{partner.layout ? `v${partner.layout.version} ${partner.layout.file_format}` : "Not configured"}</td><td style={tdStyle}><span style={partner.is_active ? activeBadge : inactiveBadge}>{partner.is_active ? "Active" : "Inactive"}</span></td><td style={tdStyle}><div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}><button type="button" onClick={() => void viewPartner(partner.id)} style={linkButtonStyle}><Eye size={13} /> View</button><button type="button" onClick={() => void openEdit(partner)} style={linkButtonStyle}><Edit2 size={13} /> Edit</button><button type="button" onClick={() => void toggleStatus(partner)} style={linkButtonStyle}>{partner.is_active ? <ToggleLeft size={13} /> : <ToggleRight size={13} />} {partner.is_active ? "Deactivate" : "Activate"}</button></div></td></tr>)}{partners.length === 0 && <tr><td colSpan={6} style={{ ...tdStyle, textAlign: "center", color: "#64748B", padding: 24 }}>No partners found.</td></tr>}</tbody></table></div></section>
    {selected && <PartnerDetails partner={selected} onClose={() => setSelected(null)} />}
    {formOpen && <PartnerForm form={form} setForm={setForm} tolerances={tolerances} setTolerances={setTolerances} error={error} loading={loading} editing={Boolean(editing)} onSubmit={submit} onCancel={() => { setEditing(null); setFormOpen(false); }} />}
  </div>;
}

function PartnerDetails({ partner, onClose }: { partner: PartnerDetail; onClose: () => void }) {
  return <section style={panelStyle}><div style={{ display: "flex", justifyContent: "space-between" }}><div><h3 style={h3Style}>{partner.name}</h3><code>{partner.code}</code></div><button type="button" onClick={onClose} style={iconButtonStyle}><X size={16} /></button></div><div style={detailGrid}><div><strong>Contact</strong><div>{partner.contacts?.contact_person || "—"}</div><div>{partner.contacts?.email || "—"}</div><div>{partner.contacts?.phone || "—"}</div></div><div><strong>Schedule</strong><div>{describeSchedule(partner.delivery_schedule_cron)}</div><strong style={{ display: "block", marginTop: 10 }}>Status</strong><div>{partner.is_active ? "Active" : "Inactive"}</div></div><div><strong>Saved layout</strong><div>{partner.layout ? `Version ${partner.layout.version} (${partner.layout.file_format})` : "Not configured"}</div><strong style={{ display: "block", marginTop: 10 }}>Campaigns</strong><div>{partner.campaigns.length}</div></div></div><h4 style={h4Style}>Effective tolerance configuration</h4><table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}><thead><tr style={{ textAlign: "left", background: "#F6F4E8" }}><th style={thStyle}>Step</th><th style={thStyle}>Warn %</th><th style={thStyle}>Stop %</th><th style={thStyle}>Source</th></tr></thead><tbody>{partner.tolerances.filter((rule) => rule.is_effective).map((rule) => <tr key={`${rule.step_name}-${rule.metric_name}`} style={{ borderTop: "1px solid #E2E8F0" }}><td style={tdStyle}>{rule.step_name}</td><td style={tdStyle}>{rule.warn_threshold_pct}</td><td style={tdStyle}>{rule.stop_threshold_pct}</td><td style={tdStyle}>{rule.is_partner_override ? "Partner override" : "Global default"}</td></tr>)}</tbody></table></section>;
}

interface PartnerFormProps { form: FormState; setForm: React.Dispatch<React.SetStateAction<FormState>>; tolerances: ToleranceRule[]; setTolerances: React.Dispatch<React.SetStateAction<ToleranceRule[]>>; error: string; loading: boolean; editing: boolean; onSubmit: (event: FormEvent) => void; onCancel: () => void; }

function PartnerForm({ form, setForm, tolerances, setTolerances, error, loading, editing, onSubmit, onCancel }: PartnerFormProps) {
  const update = (key: keyof FormState, value: string | boolean) => setForm((current) => ({ ...current, [key]: value }));
  return <section style={panelStyle}><div style={{ display: "flex", justifyContent: "space-between" }}><div><h3 style={h3Style}>{editing ? "Edit partner" : "Add partner"}</h3><p style={descriptionStyle}>Partner file mappings are created during file upload, not during partner onboarding.</p></div><button type="button" onClick={onCancel} style={iconButtonStyle}><X size={16} /></button></div><form onSubmit={onSubmit} style={{ display: "grid", gap: 16, marginTop: 14 }}><div style={formGrid}><label style={labelStyle}>Partner code<input required value={form.code} onChange={(e) => update("code", e.target.value.toUpperCase())} style={inputStyle} placeholder="PARTNER_CODE" /></label><label style={labelStyle}>Partner name<input required value={form.name} onChange={(e) => update("name", e.target.value)} style={inputStyle} /></label></div><fieldset style={fieldsetStyle}><legend>Contacts</legend><div style={formGrid}><label style={labelStyle}>Contact person<input value={form.contactPerson} onChange={(e) => update("contactPerson", e.target.value)} style={inputStyle} /></label><label style={labelStyle}>Email<input type="email" value={form.email} onChange={(e) => update("email", e.target.value)} style={inputStyle} /></label><label style={labelStyle}>Phone<input value={form.phone} onChange={(e) => update("phone", e.target.value)} style={inputStyle} /></label></div></fieldset><fieldset style={fieldsetStyle}><legend>Delivery schedule</legend><div style={formGrid}><label style={labelStyle}>Frequency<select value={form.frequency} onChange={(e) => update("frequency", e.target.value)} style={inputStyle}><option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option></select></label>{form.frequency === "weekly" && <label style={labelStyle}>Day<select value={form.day} onChange={(e) => update("day", e.target.value)} style={inputStyle}>{DAYS.map((day) => <option key={day.value} value={day.value}>{day.label}</option>)}</select></label>}{form.frequency === "monthly" && <label style={labelStyle}>Day of month<select value={form.day} onChange={(e) => update("day", e.target.value)} style={inputStyle}>{Array.from({ length: 28 }, (_, index) => <option key={index + 1} value={String(index + 1)}>{index + 1}</option>)}</select></label>}<label style={labelStyle}>Time<input type="time" required value={form.time} onChange={(e) => update("time", e.target.value)} style={inputStyle} /></label></div><div style={{ color: "#64748B", fontSize: 11.5, marginTop: 8 }}>MarketFlow stores this schedule internally for future automated file-intake monitoring.</div></fieldset><fieldset style={fieldsetStyle}><legend>Partner-specific tolerance overrides</legend><div style={{ display: "grid", gap: 8 }}>{tolerances.map((rule, index) => <div key={rule.step_name} style={toleranceRow}><strong>{rule.step_name}</strong><label style={smallLabel}>Warn %<input type="number" min="0" max="100" step="0.1" value={rule.warn_threshold_pct} onChange={(e) => setTolerances((current) => current.map((item, i) => i === index ? { ...item, warn_threshold_pct: Number(e.target.value) } : item))} style={smallInput} /></label><label style={smallLabel}>Stop %<input type="number" min="0" max="100" step="0.1" value={rule.stop_threshold_pct} onChange={(e) => setTolerances((current) => current.map((item, i) => i === index ? { ...item, stop_threshold_pct: Number(e.target.value) } : item))} style={smallInput} /></label></div>)}</div></fieldset><label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}><input type="checkbox" checked={form.active} onChange={(e) => update("active", e.target.checked)} /> Partner is active</label>{error && <div style={errorStyle}>{error}</div>}<div style={{ display: "flex", gap: 8 }}><button type="submit" disabled={loading} style={primaryButtonStyle}>{loading ? "Saving..." : editing ? "Save changes" : "Create partner"}</button><button type="button" onClick={onCancel} style={secondaryButtonStyle}>Cancel</button></div></form></section>;
}

function blankForm(): FormState { return { code: "", name: "", contactPerson: "", email: "", phone: "", landingPrefix: "", frequency: "weekly", day: "1", time: "06:00", active: true }; }
function cloneDefaults() { return DEFAULT_TOLERANCES.map((rule) => ({ ...rule })); }
const DAYS = [
  { value: "0", label: "Sunday" }, { value: "1", label: "Monday" }, { value: "2", label: "Tuesday" },
  { value: "3", label: "Wednesday" }, { value: "4", label: "Thursday" }, { value: "5", label: "Friday" }, { value: "6", label: "Saturday" },
];
function buildCron(form: FormState): string {
  const [hour, minute] = form.time.split(":");
  if (form.frequency === "daily") return `${Number(minute)} ${Number(hour)} * * *`;
  if (form.frequency === "monthly") return `${Number(minute)} ${Number(hour)} ${Number(form.day)} * *`;
  return `${Number(minute)} ${Number(hour)} * * ${Number(form.day)}`;
}
function parseSchedule(cron: string): Pick<FormState, "frequency" | "day" | "time"> {
  const parts = cron.trim().split(/\s+/);
  if (parts.length !== 5) return { frequency: "weekly", day: "1", time: "06:00" };
  const [minute, hour, date, , weekday] = parts;
  const time = `${String(Number(hour)).padStart(2, "0")}:${String(Number(minute)).padStart(2, "0")}`;
  if (date !== "*" && weekday === "*") return { frequency: "monthly", day: date, time };
  if (date === "*" && weekday === "*") return { frequency: "daily", day: "1", time };
  if (date === "*" && /^\d+$/.test(weekday)) return { frequency: "weekly", day: weekday, time };
  return { frequency: "weekly", day: "1", time };
}
function describeSchedule(cron: string): string {
  const parsed = parseSchedule(cron);
  const time = parsed.time;
  if (parsed.frequency === "daily") return `Daily at ${time}`;
  if (parsed.frequency === "monthly") return `Monthly on day ${parsed.day} at ${time}`;
  return `Every ${DAYS.find((day) => day.value === parsed.day)?.label || "week"} at ${time}`;
}
const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const h2Style: React.CSSProperties = { margin: 0, fontSize: 17, color: "#0F172A" };
const h3Style: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const h4Style: React.CSSProperties = { margin: "18px 0 8px", fontSize: 14, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 0", color: "#475569", fontSize: 13 };
const buttonBase = { display: "inline-flex", alignItems: "center", gap: 6, borderRadius: 5, padding: "7px 11px", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const primaryButtonStyle: React.CSSProperties = { ...buttonBase, border: "1px solid #162623", background: "#162623", color: "#F6F4E8" };
const secondaryButtonStyle: React.CSSProperties = { ...buttonBase, border: "1px solid #C0E1D2", background: "#E5EEE4", color: "#162623" };
const linkButtonStyle: React.CSSProperties = { ...buttonBase, padding: "5px 7px", border: "1px solid #D5DDD6", background: "#FFFFFF", color: "#162623" };
const iconButtonStyle: React.CSSProperties = { border: "0", background: "transparent", color: "#64748B", cursor: "pointer" };
const thStyle: React.CSSProperties = { padding: "10px 12px", fontWeight: 600, color: "#334155", whiteSpace: "nowrap" };
const tdStyle: React.CSSProperties = { padding: "10px 12px", color: "#1E293B", verticalAlign: "top" };
const activeBadge: React.CSSProperties = { color: "#166534", background: "#DCFCE7", borderRadius: 12, padding: "3px 8px", fontSize: 11, fontWeight: 700 };
const inactiveBadge: React.CSSProperties = { color: "#991B1B", background: "#FEE2E2", borderRadius: 12, padding: "3px 8px", fontSize: 11, fontWeight: 700 };
const detailGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 16, marginTop: 16, color: "#475569", fontSize: 13, lineHeight: 1.55 };
const formGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { width: "100%", boxSizing: "border-box", padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, background: "#FFFFFF", color: "#0F172A", fontSize: 13 };
const fieldsetStyle: React.CSSProperties = { border: "1px solid #D5DDD6", borderRadius: 6, padding: 14 };
const toleranceRow: React.CSSProperties = { display: "grid", gridTemplateColumns: "1fr 110px 110px", alignItems: "center", gap: 10, padding: "7px 0", borderBottom: "1px solid #F1F5F9", fontSize: 12.5 };
const smallLabel: React.CSSProperties = { display: "grid", gap: 3, fontSize: 11, color: "#64748B" };
const smallInput: React.CSSProperties = { width: "100%", boxSizing: "border-box", padding: "5px 6px", border: "1px solid #CBD5E1", borderRadius: 4 };
const errorStyle: React.CSSProperties = { padding: 10, borderRadius: 5, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", fontSize: 12.5 };
const messageStyle: React.CSSProperties = { padding: 10, borderRadius: 5, background: "#E8F7EE", border: "1px solid #A8D5B5", color: "#166534", fontSize: 12.5 };
