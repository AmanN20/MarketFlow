import { useEffect, useState } from "react";
import { Save } from "lucide-react";

interface Rule { id: number; ruleset_version_id: number; product_code: string; excluded_states: string[]; contact_frequency_days: number; }
export default function SuppressionRulesPanel() {
  const [rules, setRules] = useState<Rule[]>([]);
  const [product, setProduct] = useState("");
  const [states, setStates] = useState("");
  const [cooldown, setCooldown] = useState("30");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const token = () => sessionStorage.getItem("mf_token") || "";
  const headers = () => ({ Authorization: `Bearer ${token()}` });
  async function refresh() { const response = await fetch("/api/v1/suppression-rules", { headers: headers() }); if (response.ok) setRules(await response.json()); }
  useEffect(() => { void refresh(); }, []);
  function edit(rule: Rule) { setEditingId(rule.id); setProduct(rule.product_code); setStates(rule.excluded_states.join(", ")); setCooldown(String(rule.contact_frequency_days)); setError(""); setMessage(""); }
  function reset() { setEditingId(null); setProduct(""); setStates(""); setCooldown("30"); }
  async function save() {
    setError(""); setMessage("");
    const payload = { product_code: product.trim(), excluded_states: states.split(",").map((value) => value.trim()).filter(Boolean), contact_frequency_days: Number(cooldown) };
    const response = await fetch(editingId ? `/api/v1/suppression-rules/${editingId}` : "/api/v1/suppression-rules", { method: editingId ? "PUT" : "POST", headers: { ...headers(), "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    if (!response.ok) setError(await response.text()); else { setMessage("Suppression rule saved for the active ruleset."); reset(); await refresh(); }
  }
  return <section style={panelStyle}><h2 style={headingStyle}>Configurable Exclusions</h2><p style={descriptionStyle}>Configure product-specific state exclusions and contact-frequency cooldowns. These values are stored with the ruleset used by each run.</p><div style={formGrid}><label style={labelStyle}>Product code<input value={product} onChange={(event) => setProduct(event.target.value)} placeholder="TERM_LIFE_2026" style={inputStyle} /></label><label style={labelStyle}>Excluded states<input value={states} onChange={(event) => setStates(event.target.value)} placeholder="NY, CA" style={inputStyle} /></label><label style={labelStyle}>Cooldown days<input type="number" min="0" value={cooldown} onChange={(event) => setCooldown(event.target.value)} style={inputStyle} /></label><div style={{ display: "flex", gap: 8 }}><button type="button" onClick={() => void save()} style={primaryButton}><Save size={14} /> {editingId ? "Update rule" : "Add rule"}</button>{editingId && <button type="button" onClick={reset} style={secondaryButton}>Cancel</button>}</div></div>{error && <div style={errorStyle}>{error}</div>}{message && <div style={messageStyle}>{message}</div>}<h3 style={subheadingStyle}>Configured rules</h3><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Product</th><th style={thStyle}>States</th><th style={thStyle}>Cooldown</th><th style={thStyle}>Ruleset</th><th style={thStyle}>Action</th></tr></thead><tbody>{rules.map((rule) => <tr key={rule.id} style={bodyRow}><td style={tdStyle}>{rule.product_code}</td><td style={tdStyle}>{rule.excluded_states.join(", ") || "None"}</td><td style={tdStyle}>{rule.contact_frequency_days} days</td><td style={tdStyle}>v{rule.ruleset_version_id}</td><td style={tdStyle}><button type="button" onClick={() => edit(rule)} style={linkButton}>Edit</button></td></tr>)}{rules.length === 0 && <tr><td colSpan={5} style={emptyCell}>No configurable exclusion rules.</td></tr>}</tbody></table></section>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const subheadingStyle: React.CSSProperties = { margin: "18px 0 10px", fontSize: 14, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 14px", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const formGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10, alignItems: "end" };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12.5 };
const buttonBase: React.CSSProperties = { display: "inline-flex", alignItems: "center", gap: 6, padding: "8px 11px", borderRadius: 5, fontSize: 12, fontWeight: 600, cursor: "pointer" };
const primaryButton: React.CSSProperties = { ...buttonBase, border: "1px solid #162623", background: "#162623", color: "#F6F4E8" };
const secondaryButton: React.CSSProperties = { ...buttonBase, border: "1px solid #CBD5E1", background: "#FFFFFF", color: "#334155" };
const linkButton: React.CSSProperties = { border: 0, background: "transparent", color: "#166534", fontWeight: 700, cursor: "pointer" };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600 };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B" };
const emptyCell: React.CSSProperties = { padding: 20, textAlign: "center", color: "#64748B" };
const errorStyle: React.CSSProperties = { padding: 10, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", borderRadius: 5, fontSize: 12.5, marginTop: 12 };
const messageStyle: React.CSSProperties = { padding: 10, background: "#DCFCE7", border: "1px solid #86EFAC", color: "#166534", borderRadius: 5, fontSize: 12.5, marginTop: 12 };
