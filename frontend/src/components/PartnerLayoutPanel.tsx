import { FormEvent, useEffect, useState } from "react";
import { CheckCircle2, FileCog } from "lucide-react";

type Partner = { id: number; code: string; name: string };
type Layout = { id: number; partner_id: number; partner_code: string; partner_name: string; version: number; display_name: string; file_format: string; column_map: Record<string, string> };
type Request = { id: number; partner_id: number; payload: Record<string, unknown>; status: string; comment: string | null; created_at: string };

export default function PartnerLayoutPanel() {
  const [partners, setPartners] = useState<Partner[]>([]);
  const [layouts, setLayouts] = useState<Layout[]>([]);
  const [requests, setRequests] = useState<Request[]>([]);
  const [partnerId, setPartnerId] = useState("");
  const [sourceLayoutId, setSourceLayoutId] = useState("");
  const [fileFormat, setFileFormat] = useState("CSV");
  const [mapping, setMapping] = useState('{\n  "FNAME": "first_name",\n  "POSTAL": "zip"\n}');
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");

  const headers = () => ({ Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` });
  async function refresh() {
    const [partnerResponse, layoutResponse, requestResponse] = await Promise.all([
      fetch("/api/v1/partners", { headers: headers() }),
      fetch("/api/v1/partners/layouts", { headers: headers() }),
      fetch("/api/v1/partners/layout-requests", { headers: headers() }),
    ]);
    if (partnerResponse.ok) {
      const data = await partnerResponse.json();
      setPartners(data.map((item: Partner) => ({ id: item.id, code: item.code, name: item.name })));
      if (!partnerId && data.length) setPartnerId(String(data[0].id));
    }
    if (layoutResponse.ok) setLayouts(await layoutResponse.json());
    if (requestResponse.ok) setRequests(await requestResponse.json());
  }
  useEffect(() => { void refresh(); }, []);

  async function submit(event: FormEvent) {
    event.preventDefault(); setError(""); setMessage("");
    try {
      const response = await fetch(`/api/v1/partners/${partnerId}/layout`, { method: "PUT", headers: { ...headers(), "Content-Type": "application/json" }, body: JSON.stringify({ file_format: fileFormat, source_layout_id: sourceLayoutId ? Number(sourceLayoutId) : null, column_map_json: sourceLayoutId ? {} : JSON.parse(mapping) }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Unable to submit layout");
      setMessage(data.message || "Layout submitted.");
      await refresh();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Layout mapping must contain valid JSON."); }
  }

  return <div style={{ display: "grid", gap: 16 }}>
    <section style={panelStyle}><div style={sectionHeader}><div><h2 style={h2Style}>Partner Layout Mapping</h2><p style={descriptionStyle}>Reuse an approved active layout or submit a new source-to-standard mapping for Admin approval.</p></div><FileCog size={20} color="#162623" /></div><form onSubmit={submit} style={{ display: "grid", gap: 14, marginTop: 14 }}><div style={formGrid}><label style={labelStyle}>Target partner<select value={partnerId} onChange={(event) => setPartnerId(event.target.value)} style={inputStyle} required><option value="">Select partner</option>{partners.map((partner) => <option key={partner.id} value={partner.id}>{partner.name} ({partner.code})</option>)}</select></label><label style={labelStyle}>Reuse approved active layout<select value={sourceLayoutId} onChange={(event) => setSourceLayoutId(event.target.value)} style={inputStyle}><option value="">Do not reuse a layout</option>{layouts.map((layout) => <option key={layout.id} value={layout.id}>{layout.partner_code} — {layout.display_name} ({layout.file_format})</option>)}</select></label><label style={labelStyle}>File format<select value={fileFormat} onChange={(event) => setFileFormat(event.target.value)} style={inputStyle}><option>CSV</option><option>XLSX</option><option>FIXED</option></select></label></div><label style={labelStyle}>Custom source-to-standard mapping (JSON)<textarea value={mapping} onChange={(event) => setMapping(event.target.value)} disabled={Boolean(sourceLayoutId)} style={jsonInputStyle} /></label><div><button type="submit" style={primaryButtonStyle}><CheckCircle2 size={14} /> Submit layout</button></div></form>{error && <div style={errorStyle}>{error}</div>}{message && <div style={messageStyle}>{message}</div>}</section>
    <section style={panelStyle}><h3 style={h3Style}>Layout submission status</h3><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Partner</th><th style={thStyle}>Request</th><th style={thStyle}>Mapping source</th><th style={thStyle}>Status</th><th style={thStyle}>Submitted</th></tr></thead><tbody>{requests.map((item) => <tr key={item.id} style={bodyRow}><td style={tdStyle}>{partners.find((partner) => partner.id === item.partner_id)?.name || `Partner #${item.partner_id}`}</td><td style={tdStyle}>#{item.id}</td><td style={tdStyle}>{item.payload.source_layout_id ? `Approved layout #${item.payload.source_layout_id}` : "Custom mapping"}</td><td style={tdStyle}><span style={statusBadge(item.status)}>{item.status}</span>{item.comment && <div style={smallText}>{item.comment}</div>}</td><td style={tdStyle}>{new Date(item.created_at).toLocaleString()}</td></tr>)}{requests.length === 0 && <tr><td colSpan={5} style={emptyCell}>No layout submissions yet.</td></tr>}</tbody></table></section>
  </div>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const sectionHeader: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const h2Style: React.CSSProperties = { margin: 0, fontSize: 17, color: "#0F172A" };
const h3Style: React.CSSProperties = { margin: 0, fontSize: 15, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 0", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const formGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { width: "100%", boxSizing: "border-box", padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, background: "#FFFFFF", color: "#0F172A", fontSize: 13 };
const jsonInputStyle: React.CSSProperties = { minHeight: 100, padding: 8, border: "1px solid #CBD5E1", borderRadius: 4, fontFamily: "monospace", fontSize: 11.5, resize: "vertical" };
const buttonBase = { display: "inline-flex", alignItems: "center", gap: 6, borderRadius: 5, padding: "7px 11px", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const primaryButtonStyle: React.CSSProperties = { ...buttonBase, border: "1px solid #162623", background: "#162623", color: "#F6F4E8" };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600, whiteSpace: "nowrap" };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B", verticalAlign: "top" };
const emptyCell: React.CSSProperties = { padding: 20, textAlign: "center", color: "#64748B" };
const smallText: React.CSSProperties = { marginTop: 4, color: "#64748B", fontSize: 11 };
function statusBadge(status: string): React.CSSProperties { return { display: "inline-block", borderRadius: 10, padding: "3px 7px", fontSize: 10.5, fontWeight: 700, color: status === "APPROVED" ? "#166534" : status === "REJECTED" ? "#991B1B" : "#92400E", background: status === "APPROVED" ? "#DCFCE7" : status === "REJECTED" ? "#FEE2E2" : "#FEF3C7" }; }
const errorStyle: React.CSSProperties = { padding: 10, borderRadius: 5, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", fontSize: 12.5 };
const messageStyle: React.CSSProperties = { padding: 10, background: "#DCFCE7", border: "1px solid #86EFAC", color: "#166534", borderRadius: 5, fontSize: 12.5 };
