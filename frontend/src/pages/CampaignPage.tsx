import { FormEvent, useEffect, useState } from "react";
import { Edit2, Plus, RefreshCw } from "lucide-react";
import RoleLayout from "../components/RoleLayout";

interface Partner { id: number; code: string; name: string; }
interface Campaign {
  id: number; partner_id: number; partner_code: string; partner_name: string;
  name: string; campaign_code: string | null; offer_code: string | null; product_code: string; max_mail_quantity: number;
  control_group_pct: number; drop_date: string; target_states: string[];
}
interface FormState {
  partner_id: string; name: string; product_code: string; max_mail_quantity: string;
  control_group_pct: string; drop_date: string; target_states: string[];
}

const STATES = ["AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC"];
const blankForm = (): FormState => ({ partner_id: "", name: "", product_code: "", max_mail_quantity: "50000", control_group_pct: "5", drop_date: "", target_states: [] });
const tomorrowIso = () => {
  const value = new Date();
  value.setDate(value.getDate() + 1);
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, "0");
  const day = String(value.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
};

export function CampaignManagementPanel() {
  const [partners, setPartners] = useState<Partner[]>([]);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [form, setForm] = useState<FormState>(blankForm());
  const [editing, setEditing] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const token = () => sessionStorage.getItem("mf_token") || "";
  const headers = () => ({ Authorization: `Bearer ${token()}` });

  async function refresh() {
    const [partnerResponse, campaignResponse] = await Promise.all([
      fetch("/api/v1/auth/partners", { headers: headers() }),
      fetch("/api/v1/campaigns", { headers: headers() }),
    ]);
    if (partnerResponse.ok) setPartners(await partnerResponse.json());
    if (campaignResponse.ok) setCampaigns(await campaignResponse.json());
  }

  useEffect(() => { void refresh(); }, []);

  function edit(item: Campaign) {
    setEditing(item.id);
    setMessage(""); setError("");
    setForm({ partner_id: String(item.partner_id), name: item.name, product_code: item.product_code, max_mail_quantity: String(item.max_mail_quantity), control_group_pct: String(item.control_group_pct), drop_date: item.drop_date, target_states: item.target_states || [] });
  }

  function reset() { setEditing(null); setForm(blankForm()); setError(""); }

  async function submit(event: FormEvent) {
    event.preventDefault(); setError(""); setMessage("");
    if (!form.target_states.length) { setError("Select at least one campaign state."); return; }
    const payload = { partner_id: Number(form.partner_id), name: form.name, product_code: form.product_code, max_mail_quantity: Number(form.max_mail_quantity), control_group_pct: Number(form.control_group_pct), drop_date: form.drop_date, target_states: form.target_states };
    const response = await fetch(editing ? `/api/v1/campaigns/${editing}` : "/api/v1/campaigns", { method: editing ? "PUT" : "POST", headers: { ...headers(), "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    if (!response.ok) { setError(await response.text()); return; }
    reset(); setMessage(editing ? "Campaign updated." : "Campaign created."); await refresh();
  }

  return <div style={{ display: "grid", gap: 18 }}>
      <div style={headerStyle}><div><h2 style={headingStyle}>Campaigns</h2><p style={subStyle}>Campaigns are marketing offers. Operations selects an existing campaign when uploading a partner file.</p></div><button type="button" onClick={() => void refresh()} style={secondaryButton}><RefreshCw size={14} /> Refresh</button></div>
      {message && <div style={successStyle}>{message}</div>}
      <section style={panelStyle}><h3 style={sectionHeading}>{editing ? "Edit campaign" : "Create campaign"}</h3><form onSubmit={submit} style={formGrid}>
        <label style={labelStyle}>Partner<select required value={form.partner_id} onChange={(e) => setForm({ ...form, partner_id: e.target.value })} style={inputStyle}><option value="">Select partner</option>{partners.map((partner) => <option key={partner.id} value={partner.id}>{partner.name} ({partner.code})</option>)}</select></label>
        <label style={labelStyle}>Campaign name<input required value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} style={inputStyle} placeholder="AXIS Term Life — December 2026" /></label>
        <label style={labelStyle}>Product code<input required value={form.product_code} onChange={(e) => setForm({ ...form, product_code: e.target.value })} style={inputStyle} placeholder="TERM_LIFE_2026" /></label>
        <label style={labelStyle}>Maximum mail quantity<input required type="number" min="1" value={form.max_mail_quantity} onChange={(e) => setForm({ ...form, max_mail_quantity: e.target.value })} style={inputStyle} /></label>
        <label style={labelStyle}>Control-group percentage<input required type="number" min="0" max="100" step="0.1" value={form.control_group_pct} onChange={(e) => setForm({ ...form, control_group_pct: e.target.value })} style={inputStyle} /></label>
        <label style={labelStyle}>Drop date<input required type="date" min={tomorrowIso()} value={form.drop_date} onChange={(e) => setForm({ ...form, drop_date: e.target.value })} style={inputStyle} /></label>
        <fieldset style={statesFieldset}><legend>Campaign states</legend><div style={stateHeader}><span style={hintStyle}>Select the states this campaign targets. Other states will be suppressed.</span><span style={stateActions}><button type="button" onClick={() => setForm({ ...form, target_states: STATES })} style={smallAction}>Select all</button><button type="button" onClick={() => setForm({ ...form, target_states: [] })} style={smallAction}>Clear</button></span></div><div style={stateGrid}>{STATES.map((state) => <label key={state} style={stateOption}><input type="checkbox" checked={form.target_states.includes(state)} onChange={(e) => setForm({ ...form, target_states: e.target.checked ? [...form.target_states, state] : form.target_states.filter((item) => item !== state) })} />{state}</label>)}</div><div style={selectedCount}>{form.target_states.length} state{form.target_states.length === 1 ? "" : "s"} selected</div></fieldset>
        {error && <div style={errorStyle}>{error}</div>}
        <div style={{ display: "flex", gap: 8, gridColumn: "1 / -1" }}><button type="submit" style={primaryButton}>{editing ? "Save changes" : <><Plus size={14} /> Create campaign</>}</button>{editing && <button type="button" onClick={reset} style={secondaryButton}>Cancel</button>}</div>
      </form></section>
      <section style={panelStyle}><h3 style={sectionHeading}>Campaign history</h3><div style={{ overflowX: "auto" }}><table style={tableStyle}><thead><tr><th style={thStyle}>Campaign</th><th style={thStyle}>Campaign code</th><th style={thStyle}>Offer code</th><th style={thStyle}>Partner</th><th style={thStyle}>Product</th><th style={thStyle}>States</th><th style={thStyle}>Mail limit</th><th style={thStyle}>Control</th><th style={thStyle}>Drop date</th><th style={thStyle}>Action</th></tr></thead><tbody>{campaigns.map((campaign) => <tr key={campaign.id}><td style={tdStyle}>{campaign.name}</td><td style={tdStyle}><code>{campaign.campaign_code || "—"}</code></td><td style={tdStyle}><code>{campaign.offer_code || "—"}</code></td><td style={tdStyle}>{campaign.partner_name}</td><td style={tdStyle}><code>{campaign.product_code}</code></td><td style={tdStyle}>{campaign.target_states?.join(", ") || "None"}</td><td style={tdStyle}>{campaign.max_mail_quantity.toLocaleString()}</td><td style={tdStyle}>{campaign.control_group_pct}%</td><td style={tdStyle}>{campaign.drop_date}</td><td style={tdStyle}><button type="button" onClick={() => edit(campaign)} style={linkButton}><Edit2 size={13} /> Edit</button></td></tr>)}{campaigns.length === 0 && <tr><td colSpan={10} style={emptyCell}>No campaigns have been created.</td></tr>}</tbody></table></div></section>
    </div>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20 };
const headerStyle: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center", flexWrap: "wrap" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 18, color: "#0F172A" };
const sectionHeading: React.CSSProperties = { margin: "0 0 14px", fontSize: 15, color: "#0F172A" };
const subStyle: React.CSSProperties = { margin: "5px 0 0", color: "#475569", fontSize: 13 };
const formGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const hintStyle: React.CSSProperties = { color: "#64748B", fontSize: 11, fontWeight: 400, lineHeight: 1.35 };
const statesFieldset: React.CSSProperties = { gridColumn: "1 / -1", border: "1px solid #CBD5E1", borderRadius: 6, padding: "10px 12px 12px", margin: 0 };
const stateHeader: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center", flexWrap: "wrap", marginBottom: 9 };
const stateActions: React.CSSProperties = { display: "flex", gap: 6 };
const smallAction: React.CSSProperties = { border: "1px solid #C0E1D2", background: "#E5EEE4", color: "#162623", borderRadius: 4, padding: "4px 7px", fontSize: 11, cursor: "pointer" };
const stateGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(70px, 1fr))", gap: 6 };
const stateOption: React.CSSProperties = { display: "flex", alignItems: "center", gap: 6, border: "1px solid #E2E8F0", borderRadius: 4, padding: "6px 8px", color: "#334155", fontSize: 12, cursor: "pointer", background: "#FFFFFF" };
const selectedCount: React.CSSProperties = { marginTop: 9, color: "#475569", fontSize: 11 };
const inputStyle: React.CSSProperties = { width: "100%", boxSizing: "border-box", padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, background: "#FFFFFF", color: "#0F172A", fontSize: 13 };
const buttonBase: React.CSSProperties = { display: "inline-flex", alignItems: "center", gap: 6, borderRadius: 5, padding: "8px 11px", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const primaryButton: React.CSSProperties = { ...buttonBase, border: "1px solid #162623", background: "#162623", color: "#F6F4E8" };
const secondaryButton: React.CSSProperties = { ...buttonBase, border: "1px solid #C0E1D2", background: "#E5EEE4", color: "#162623" };
const linkButton: React.CSSProperties = { ...buttonBase, padding: "5px 7px", border: "1px solid #D5DDD6", background: "#FFFFFF", color: "#162623" };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 13 };
const thStyle: React.CSSProperties = { padding: "10px 12px", textAlign: "left", background: "#E5EEE4", color: "#334155", whiteSpace: "nowrap" };
const tdStyle: React.CSSProperties = { padding: "10px 12px", borderTop: "1px solid #E2E8F0", color: "#1E293B", verticalAlign: "top" };
const emptyCell: React.CSSProperties = { padding: 24, textAlign: "center", color: "#64748B" };
const errorStyle: React.CSSProperties = { gridColumn: "1 / -1", padding: 10, borderRadius: 5, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", fontSize: 12.5 };
const successStyle: React.CSSProperties = { padding: 10, borderRadius: 5, background: "#E8F7EE", border: "1px solid #A8D5B5", color: "#166534", fontSize: 12.5 };

export default function CampaignPage() {
  return <RoleLayout expectedRole="CAMPAIGN_CREATOR" title="Campaign Management" subtitle="Create and maintain marketing offers used by partner file runs" accentColor="#C0E1D2">
    {() => <CampaignManagementPanel/>}
  </RoleLayout>;
}
