import { useEffect, useState } from "react";
import { Check, X } from "lucide-react";

interface RequestItem { id: number; status: string; maker_id: number; maker_role: string | null; payload: { ref_type?: string; product_code?: string | null; dataset_name?: string | null; version?: number }; created_at: string; }
export default function SuppressionApprovalPanel({ currentUserId, currentRole }: { currentUserId: number; currentRole: "ADMIN" | "DATA_OPS" }) {
  const [requests, setRequests] = useState<RequestItem[]>([]);
  const [comments, setComments] = useState<Record<number, string>>({});
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const token = () => sessionStorage.getItem("mf_token") || "";
  const headers = () => ({ Authorization: `Bearer ${token()}` });
  async function refresh() {
    try {
      const response = await fetch("/api/v1/suppression-requests", { headers: headers() });
      if (!response.ok) throw new Error("Could not load suppression reviews.");
      setRequests(await response.json());
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not load suppression reviews."); }
  }
  useEffect(() => { void refresh(); const onSubmitted = () => { void refresh(); }; window.addEventListener("marketflow:suppression-request-submitted", onSubmitted); const interval = window.setInterval(() => { void refresh(); }, 15000); return () => { window.removeEventListener("marketflow:suppression-request-submitted", onSubmitted); window.clearInterval(interval); }; }, []);
  async function decide(id: number, decision: "APPROVE" | "REJECT") {
    const comment = comments[id]?.trim();
    if (!comment) { setError("A decision comment is required."); return; }
    const response = await fetch(`/api/v1/suppression-requests/${id}/decide`, { method: "POST", headers: { ...headers(), "Content-Type": "application/json" }, body: JSON.stringify({ decision, comment }) });
    if (!response.ok) setError(await response.text()); else { setError(""); setMessage(`Suppression request #${id} ${decision === "APPROVE" ? "approved" : "rejected"}.`); await refresh(); window.dispatchEvent(new Event("marketflow:suppression-request-decided")); }
  }
  const receivingRole = currentRole === "ADMIN" ? "DATA_OPS" : "ADMIN";
  const canDecide = (item: RequestItem) => item.status === "PENDING" && item.maker_id !== currentUserId && item.maker_role === receivingRole;
  return <section style={panelStyle}><div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}><h2 style={headingStyle}>Suppression Approval Requests</h2><button type="button" onClick={() => void refresh()} style={refreshButton}>Refresh</button></div><p style={descriptionStyle}>{currentRole === "ADMIN" ? "Review Operations submissions" : "Review Admin submissions"}. A different role reviews each submission; makers cannot decide their own requests.</p>{error && <div style={errorStyle}>{error}</div>}{message && <div style={messageStyle}>{message}</div>}<div style={{ overflowX: "auto", marginTop: 14 }}><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Request</th><th style={thStyle}>Dataset</th><th style={thStyle}>Version</th><th style={thStyle}>Maker</th><th style={thStyle}>Comment</th><th style={thStyle}>Action</th></tr></thead><tbody>{requests.map((item) => <tr key={item.id} style={bodyRow}><td style={tdStyle}>#{item.id}<div style={smallText}>{item.status}</div></td><td style={tdStyle}>{item.payload.ref_type || "—"}{item.payload.dataset_name ? ` · ${item.payload.dataset_name}` : ""}{item.payload.product_code ? ` · ${item.payload.product_code}` : " · all products"}</td><td style={tdStyle}>{item.payload.version ? `v${item.payload.version}` : "—"}</td><td style={tdStyle}>User #{item.maker_id}<div style={smallText}>{item.maker_role || "Unknown role"}</div></td><td style={tdStyle}><input value={comments[item.id] || ""} onChange={(event) => setComments((current) => ({ ...current, [item.id]: event.target.value }))} placeholder="Required decision comment" style={inputStyle} disabled={!canDecide(item)} /></td><td style={tdStyle}>{item.status === "PENDING" && (canDecide(item) ? <div style={{ display: "flex", gap: 6 }}><button type="button" onClick={() => void decide(item.id, "APPROVE")} style={approveButton}><Check size={13} /> Approve</button><button type="button" onClick={() => void decide(item.id, "REJECT")} style={rejectButton}><X size={13} /> Reject</button></div> : `Awaiting ${item.maker_role === "ADMIN" ? "Operations" : "Admin"} review`)}</td></tr>)}{requests.length === 0 && <tr><td colSpan={6} style={emptyCell}>No suppression approval requests.</td></tr>}</tbody></table></div></section>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const refreshButton: React.CSSProperties = { border: "1px solid #B7C8BD", background: "#E5EEE4", color: "#162623", borderRadius: 5, padding: "7px 10px", cursor: "pointer", fontSize: 12, fontWeight: 600 };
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
