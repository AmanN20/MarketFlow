import { ChangeEvent, useEffect, useState } from "react";
import { FileUp } from "lucide-react";

type SuppressionType = "POLICYHOLDERS" | "DECEASED" | "INACTIVE_BANK_CUSTOMERS" | "DO_NOT_MAIL" | "PRIOR_RESPONDERS";
interface RequestItem { id: number; status: string; payload: { ref_type?: string; version?: number }; created_at: string; comment: string | null; }
const TYPES: { value: SuppressionType; label: string; description: string }[] = [
  { value: "POLICYHOLDERS", label: "Existing policyholders", description: "People who already hold policies." },
  { value: "DECEASED", label: "Deceased individuals", description: "People who must not receive mail." },
  { value: "INACTIVE_BANK_CUSTOMERS", label: "Inactive bank customers", description: "Inactive partner customers unlikely to respond." },
  { value: "DO_NOT_MAIL", label: "Do-not-mail records", description: "People who opted out of postal contact." },
  { value: "PRIOR_RESPONDERS", label: "Prior responders", description: "People who already responded to an earlier campaign." },
];

export default function SuppressionManagementPanel() {
  const [type, setType] = useState<SuppressionType>("DECEASED");
  const [requests, setRequests] = useState<RequestItem[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const token = () => sessionStorage.getItem("mf_token") || "";
  const headers = () => ({ Authorization: `Bearer ${token()}` });
  async function refresh() { const response = await fetch("/api/v1/suppression-requests", { headers: headers() }); if (response.ok) setRequests(await response.json()); }
  useEffect(() => { void refresh(); }, []);
  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setError(""); setMessage("");
    const body = new FormData(); body.append("file", file);
    const response = await fetch(`/api/v1/reference-data/${type}/upload`, { method: "POST", headers: headers(), body });
    if (!response.ok) setError(await response.text());
    else { const item = await response.json(); setMessage(`${type} v${item.version_number} validated and submitted for Admin approval.`); await refresh(); }
    event.target.value = "";
  }
  return <section style={panelStyle}><div style={headerStyle}><div><h2 style={headingStyle}>Suppression List Submission</h2><p style={descriptionStyle}>Upload a validated suppression dataset. It remains inactive until an Admin approves it.</p></div><FileUp size={20} color="#162623" /></div><div style={formGrid}><label style={labelStyle}>Dataset<select value={type} onChange={(event) => setType(event.target.value as SuppressionType)} style={inputStyle}>{TYPES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}</select></label><label style={uploadButton}>Upload CSV<input type="file" accept=".csv,.parquet,.xlsx" onChange={(event) => void upload(event)} style={{ display: "none" }} /></label></div><p style={descriptionStyle}>{TYPES.find((item) => item.value === type)?.description}</p>{error && <div style={errorStyle}>{error}</div>}{message && <div style={messageStyle}>{message}</div>}<h3 style={subheadingStyle}>My submissions</h3><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Request</th><th style={thStyle}>Dataset</th><th style={thStyle}>Version</th><th style={thStyle}>Status</th><th style={thStyle}>Submitted</th></tr></thead><tbody>{requests.map((item) => <tr key={item.id} style={bodyRow}><td style={tdStyle}>#{item.id}</td><td style={tdStyle}>{item.payload.ref_type || "—"}</td><td style={tdStyle}>{item.payload.version ? `v${item.payload.version}` : "—"}</td><td style={tdStyle}>{item.status}</td><td style={tdStyle}>{new Date(item.created_at).toLocaleString()}</td></tr>)}{requests.length === 0 && <tr><td colSpan={5} style={emptyCell}>No suppression submissions yet.</td></tr>}</tbody></table></section>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headerStyle: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const subheadingStyle: React.CSSProperties = { margin: "18px 0 10px", fontSize: 14, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 14px", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const formGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "minmax(240px, 1fr) auto", gap: 12, alignItems: "end" };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12.5 };
const uploadButton: React.CSSProperties = { display: "inline-flex", padding: "8px 12px", borderRadius: 5, background: "#162623", color: "#F6F4E8", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600 };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B" };
const emptyCell: React.CSSProperties = { padding: 20, textAlign: "center", color: "#64748B" };
const errorStyle: React.CSSProperties = { padding: 10, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", borderRadius: 5, fontSize: 12.5, marginTop: 12 };
const messageStyle: React.CSSProperties = { padding: 10, background: "#DCFCE7", border: "1px solid #86EFAC", color: "#166534", borderRadius: 5, fontSize: 12.5, marginTop: 12 };
