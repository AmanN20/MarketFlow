import { useEffect, useState } from "react";
import { Check, RefreshCw, X } from "lucide-react";

interface ApprovalRequest {
  id: number;
  run_id: string;
  partner_id: number;
  raw_file_name: string;
  run_status: string;
  status: string;
  maker_id: number;
  checker_id: number | null;
  payload: { requested_decision?: string; stop_step?: string; comment?: string };
  comment: string | null;
  created_at: string;
  decided_at: string | null;
}

export default function RunApprovalRequestsPanel({ currentUserId }: { currentUserId: number }) {
  const [requests, setRequests] = useState<ApprovalRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [comments, setComments] = useState<Record<number, string>>({});
  const [decidingId, setDecidingId] = useState<number | null>(null);

  async function refresh() {
    setLoading(true);
    try {
      const token = sessionStorage.getItem("mf_token") || "";
      const response = await fetch("/api/v1/runs/approvals", { headers: { Authorization: `Bearer ${token}` } });
      if (!response.ok) throw new Error(`Unable to load requests (${response.status}).`);
      setRequests(await response.json());
      setError("");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to load requests.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => { void refresh(); }, []);

  async function decide(id: number, decision: "APPROVE" | "REJECT") {
    const comment = comments[id]?.trim();
    if (!comment) { setError("Enter a decision comment before approving or rejecting."); return; }
    setDecidingId(id);
    setError("");
    setMessage("");
    try {
      const token = sessionStorage.getItem("mf_token") || "";
      const response = await fetch(`/api/v1/runs/approvals/${id}/decide`, {
        method: "POST",
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
        body: JSON.stringify({ decision, comment }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(body?.detail || `Unable to decide request (${response.status}).`);
      }
      setMessage(`Request #${id} ${decision === "APPROVE" ? "approved" : "rejected"}.`);
      await refresh();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Unable to decide request.");
    } finally {
      setDecidingId(null);
    }
  }

  return <section style={panelStyle}>
    <div style={headingRow}>
      <div>
        <h2 style={headingStyle}>Run approval requests</h2>
        <p style={descriptionStyle}>Approve or reject run decision requests for runs you can access. Approving applies the requested action; rejecting leaves the run in review. The submitter cannot decide their own request.</p>
      </div>
      <button type="button" onClick={() => void refresh()} disabled={loading} style={refreshButton}><RefreshCw size={14} /> Refresh</button>
    </div>
    {error && <div role="alert" style={errorStyle}>{error}</div>}
    {message && <div role="status" style={messageStyle}>{message}</div>}
    <div style={{ overflowX: "auto", marginTop: 14 }}>
      <table style={tableStyle}>
        <thead><tr style={headerRow}><th style={thStyle}>Request</th><th style={thStyle}>Run</th><th style={thStyle}>Requested action</th><th style={thStyle}>Stopped step</th><th style={thStyle}>Submitted by</th><th style={thStyle}>Submitted</th><th style={thStyle}>Decision</th><th style={thStyle}>Action</th></tr></thead>
        <tbody>
          {requests.map((item) => <tr key={item.id} style={bodyRow}>
            <td style={tdStyle}><strong>#{item.id}</strong><div style={statusStyle(item.status)}>{item.status}</div></td>
            <td style={tdStyle}><strong>{item.raw_file_name}</strong><div style={smallText}>Partner #{item.partner_id} · {item.run_id}</div><div style={smallText}>Run: {item.run_status}</div></td>
            <td style={tdStyle}>{item.payload.requested_decision === "APPROVE" ? "Continue run" : "Reject run"}{item.payload.comment && <div style={smallText}>{item.payload.comment}</div>}</td>
            <td style={tdStyle}>{item.payload.stop_step || "—"}</td>
            <td style={tdStyle}>User #{item.maker_id}</td>
            <td style={tdStyle}>{formatDate(item.created_at)}</td>
            <td style={tdStyle}>{item.status === "PENDING" ? "Awaiting review" : <>{item.status === "APPROVED" ? "Approved" : "Rejected"}{item.checker_id && <div style={smallText}>User #{item.checker_id} · {formatDate(item.decided_at)}</div>}{item.comment && <div style={smallText}>{item.comment}</div>}</>}</td>
            <td style={tdStyle}>{item.status === "PENDING" && (item.maker_id === currentUserId ? <span style={smallText}>Submitted by you</span> : <div style={actionBox}><input aria-label={`Decision comment for request ${item.id}`} value={comments[item.id] || ""} onChange={(event) => setComments((current) => ({ ...current, [item.id]: event.target.value }))} placeholder="Required decision comment" style={inputStyle} /><div style={actionButtons}><button type="button" onClick={() => void decide(item.id, "APPROVE")} disabled={decidingId !== null} style={approveButton}><Check size={13} /> Approve request</button><button type="button" onClick={() => void decide(item.id, "REJECT")} disabled={decidingId !== null} style={rejectButton}><X size={13} /> Reject request</button></div></div>)}</td>
          </tr>)}
          {!loading && requests.length === 0 && <tr><td colSpan={8} style={emptyCell}>No run approval requests for your accessible partners.</td></tr>}
          {loading && requests.length === 0 && <tr><td colSpan={8} style={emptyCell}>Loading requests…</td></tr>}
        </tbody>
      </table>
    </div>
  </section>;
}

function formatDate(value: string | null) {
  return value ? new Date(value).toLocaleString() : "—";
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headingRow: React.CSSProperties = { display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 12, flexWrap: "wrap" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 0", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const refreshButton: React.CSSProperties = { display: "inline-flex", alignItems: "center", gap: 6, padding: "7px 10px", borderRadius: 5, border: "1px solid #CBD5E1", background: "#FFFFFF", color: "#334155", cursor: "pointer" };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600, whiteSpace: "nowrap" };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B", verticalAlign: "top" };
const smallText: React.CSSProperties = { color: "#64748B", fontSize: 11, marginTop: 4, overflowWrap: "anywhere" };
const emptyCell: React.CSSProperties = { padding: 20, textAlign: "center", color: "#64748B" };
const errorStyle: React.CSSProperties = { padding: 10, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", borderRadius: 5, fontSize: 12.5 };
const messageStyle: React.CSSProperties = { padding: 10, background: "#DCFCE7", border: "1px solid #86EFAC", color: "#166534", borderRadius: 5, fontSize: 12.5 };
const actionBox: React.CSSProperties = { display: "grid", gap: 6, minWidth: 190 };
const actionButtons: React.CSSProperties = { display: "flex", flexWrap: "wrap", gap: 6 };
const inputStyle: React.CSSProperties = { padding: "7px 8px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12 };
const buttonBase: React.CSSProperties = { display: "inline-flex", alignItems: "center", gap: 5, padding: "7px 9px", borderRadius: 5, fontSize: 11.5, fontWeight: 600, cursor: "pointer" };
const approveButton: React.CSSProperties = { ...buttonBase, border: "1px solid #86EFAC", background: "#DCFCE7", color: "#166534" };
const rejectButton: React.CSSProperties = { ...buttonBase, border: "1px solid #DC9B9B", background: "#FDECEC", color: "#8B2C2C" };
function statusStyle(status: string): React.CSSProperties {
  return { ...smallText, fontWeight: 700, color: status === "APPROVED" ? "#166534" : status === "REJECTED" ? "#991B1B" : "#92400E" };
}
