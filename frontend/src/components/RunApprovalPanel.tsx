import { useEffect, useState } from "react";
import { Check, X } from "lucide-react";

interface Approval { id: number; run_id: string; status: string; maker_id: number; payload: { requested_decision?: string; stop_step?: string; comment?: string }; created_at: string; }
export default function RunApprovalPanel() {
  const [approvals, setApprovals] = useState<Approval[]>([]);
  const [comments, setComments] = useState<Record<number, string>>({});
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const token = () => sessionStorage.getItem("mf_token") || "";
  const headers = () => ({ Authorization: `Bearer ${token()}` });
  async function refresh() { const response = await fetch("/api/v1/runs/approvals", { headers: headers() }); if (response.ok) setApprovals(await response.json()); }
  useEffect(() => { void refresh(); }, []);
  async function decide(id: number, decision: "APPROVE" | "REJECT") {
    const comment = comments[id]?.trim();
    if (!comment) { setError("A checker comment is required."); return; }
    const response = await fetch(`/api/v1/runs/approvals/${id}/decide`, { method: "POST", headers: { ...headers(), "Content-Type": "application/json" }, body: JSON.stringify({ decision, comment }) });
    if (!response.ok) setError(await response.text()); else { setError(""); setMessage(`Run approval #${id} ${decision.toLowerCase()}d.`); await refresh(); }
  }
  return <section style={panelStyle}><h2 style={headingStyle}>Run Stop-Breach Approvals</h2><p style={descriptionStyle}>Review run decision requests. The submitting user cannot approve their own request; another Admin or Operations user can decide it.</p>{error && <div style={errorStyle}>{error}</div>}{message && <div style={messageStyle}>{message}</div>}<div style={{ overflowX: "auto", marginTop: 14 }}><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Request</th><th style={thStyle}>Run</th><th style={thStyle}>Stopped step</th><th style={thStyle}>Requested</th><th style={thStyle}>Maker</th><th style={thStyle}>Comment</th><th style={thStyle}>Action</th></tr></thead><tbody>{approvals.map((item) => <tr key={item.id} style={bodyRow}><td style={tdStyle}>#{item.id}<div style={smallText}>{item.status}</div></td><td style={tdStyle}><code>{item.run_id.slice(0, 8)}</code></td><td style={tdStyle}>{item.payload.stop_step || "—"}</td><td style={tdStyle}>{item.payload.requested_decision || "—"}</td><td style={tdStyle}>User #{item.maker_id}</td><td style={tdStyle}><input value={comments[item.id] || ""} onChange={(event) => setComments((current) => ({ ...current, [item.id]: event.target.value }))} placeholder="Required checker comment" style={inputStyle} disabled={item.status !== "PENDING"} /></td><td style={tdStyle}>{item.status === "PENDING" && <div style={{ display: "flex", gap: 6 }}><button type="button" onClick={() => void decide(item.id, "APPROVE")} style={approveButton}><Check size={13} /> Approve</button><button type="button" onClick={() => void decide(item.id, "REJECT")} style={rejectButton}><X size={13} /> Reject</button></div>}</td></tr>)}{approvals.length === 0 && <tr><td colSpan={7} style={emptyCell}>No run approval requests.</td></tr>}</tbody></table></div></section>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 14px", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600 };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B", verticalAlign: "top" };
const inputStyle: React.CSSProperties = { padding: "7px 8px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12 };
const smallText: React.CSSProperties = { color: "#64748B", fontSize: 11, marginTop: 3 };
const emptyCell: React.CSSProperties = { padding: 20, textAlign: "center", color: "#64748B" };
const buttonBase: React.CSSProperties = { display: "inline-flex", alignItems: "center", gap: 5, padding: "7px 9px", borderRadius: 5, fontSize: 11.5, fontWeight: 600, cursor: "pointer" };
const approveButton: React.CSSProperties = { ...buttonBase, border: "1px solid #86EFAC", background: "#DCFCE7", color: "#166534" };
const rejectButton: React.CSSProperties = { ...buttonBase, border: "1px solid #DC9B9B", background: "#FDECEC", color: "#8B2C2C" };
const errorStyle: React.CSSProperties = { padding: 10, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", borderRadius: 5, fontSize: 12.5 };
const messageStyle: React.CSSProperties = { padding: 10, background: "#DCFCE7", border: "1px solid #86EFAC", color: "#166534", borderRadius: 5, fontSize: 12.5 };
