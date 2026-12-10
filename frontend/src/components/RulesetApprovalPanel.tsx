import { useEffect, useState } from "react";
import { Check, X } from "lucide-react";

interface RequestItem { id: number; status: string; maker_id: number; checker_id: number | null; payload: { version?: number }; comment: string | null; created_at: string; }

export default function RulesetApprovalPanel() {
  const [requests, setRequests] = useState<RequestItem[]>([]);
  const [comments, setComments] = useState<Record<number, string>>({});
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const token = () => sessionStorage.getItem("mf_token") || "";
  async function refresh() { const response = await fetch("/api/v1/ruleset-requests", { headers: { Authorization: `Bearer ${token()}` } }); if (response.ok) setRequests(await response.json()); }
  useEffect(() => { void refresh(); }, []);
  async function decide(id: number, decision: "APPROVE" | "REJECT") { const comment = comments[id]?.trim(); if (!comment) { setError("A comment is required for every ruleset decision."); return; } const response = await fetch(`/api/v1/ruleset-requests/${id}/decide`, { method: "POST", headers: { Authorization: `Bearer ${token()}`, "Content-Type": "application/json" }, body: JSON.stringify({ decision, comment }) }); const data = await response.json(); if (!response.ok) setError(data.detail || "Unable to decide ruleset request"); else { setError(""); setMessage(`Ruleset request #${id} ${data.status.toLowerCase()}.`); await refresh(); } }
  return <section style={panelStyle}><h2 style={headingStyle}>Ruleset Approval Requests</h2><p style={descriptionStyle}>Approve business-rule versions submitted by Data Operations. The maker cannot approve their own request.</p>{error && <div style={errorStyle}>{error}</div>}{message && <div style={messageStyle}>{message}</div>}<div style={{ overflowX: "auto", marginTop: 14 }}><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Request</th><th style={thStyle}>Version</th><th style={thStyle}>Maker</th><th style={thStyle}>Comment</th><th style={thStyle}>Action</th></tr></thead><tbody>{requests.map((item) => <tr key={item.id} style={bodyRow}><td style={tdStyle}>#{item.id}<div style={smallText}>{item.status}</div></td><td style={tdStyle}>v{item.payload.version || "—"}</td><td style={tdStyle}>User #{item.maker_id}</td><td style={tdStyle}><input value={comments[item.id] || ""} onChange={(event) => setComments((current) => ({ ...current, [item.id]: event.target.value }))} placeholder="Required checker comment" style={inputStyle} disabled={item.status !== "PENDING"} /></td><td style={tdStyle}>{item.status === "PENDING" && <div style={{ display: "flex", gap: 6 }}><button type="button" onClick={() => void decide(item.id, "APPROVE")} style={approveButton}><Check size={13} /> Approve</button><button type="button" onClick={() => void decide(item.id, "REJECT")} style={rejectButton}><X size={13} /> Reject</button></div>}</td></tr>)}{requests.length === 0 && <tr><td colSpan={5} style={emptyCell}>No ruleset approval requests.</td></tr>}</tbody></table></div></section>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 0", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600, whiteSpace: "nowrap" };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B", verticalAlign: "top" };
const inputStyle: React.CSSProperties = { width: 220, padding: "7px 8px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12 };
const buttonBase = { display: "inline-flex", alignItems: "center", gap: 5, borderRadius: 5, padding: "6px 8px", fontSize: 11.5, fontWeight: 600, cursor: "pointer" };
const approveButton: React.CSSProperties = { ...buttonBase, border: "1px solid #86EFAC", background: "#DCFCE7", color: "#166534" };
const rejectButton: React.CSSProperties = { ...buttonBase, border: "1px solid #DC9B9B", background: "#FDECEC", color: "#8B2C2C" };
const smallText: React.CSSProperties = { color: "#64748B", fontSize: 11 };
const emptyCell: React.CSSProperties = { padding: 20, textAlign: "center", color: "#64748B" };
const errorStyle: React.CSSProperties = { marginTop: 12, padding: 10, borderRadius: 5, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", fontSize: 12.5 };
const messageStyle: React.CSSProperties = { marginTop: 12, padding: 10, background: "#DCFCE7", border: "1px solid #86EFAC", color: "#166534", borderRadius: 5, fontSize: 12.5 };
