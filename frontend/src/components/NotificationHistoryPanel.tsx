import { useEffect, useState } from "react";

interface NotificationItem { id: number; run_id: string; partner_id: number; partner_name: string | null; partner_code: string | null; event_type: string; channel: string; status: string; payload: { step_name?: string | null; status?: string }; created_at: string | null; delivered_at: string | null; }

export default function NotificationHistoryPanel() {
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [error, setError] = useState("");

  async function refresh() {
    const response = await fetch("/api/v1/notifications?limit=50", { headers: { Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` } });
    if (!response.ok) { setError(await response.text()); return; }
    setError(""); setItems(await response.json());
  }

  useEffect(() => { void refresh(); }, []);

  return <section style={panelStyle}><div style={headerStyle}><div><h2 style={headingStyle}>Run Notifications</h2><p style={descriptionStyle}>PII-free alerts for completion, failure, tolerance warnings, review gates, and rejection decisions.</p></div><button type="button" onClick={() => void refresh()} style={buttonStyle}>Refresh</button></div>{error && <div style={errorStyle}>{error}</div>}{!error && items.length === 0 && <div style={emptyStyle}>No notifications for your authorized partner scope.</div>}{items.length > 0 && <div style={{ overflowX: "auto", marginTop: 14 }}><table style={tableStyle}><thead><tr><th style={thStyle}>Event</th><th style={thStyle}>Run</th><th style={thStyle}>Partner</th><th style={thStyle}>Step</th><th style={thStyle}>Channel</th><th style={thStyle}>Time</th></tr></thead><tbody>{items.map((item) => <tr key={item.id}><td style={tdStyle}><span style={badgeStyle(item.event_type)}>{formatEvent(item.event_type)}</span></td><td style={tdStyle}><code>{item.run_id.slice(0, 8)}</code></td><td style={tdStyle}><strong>{item.partner_name || `Partner #${item.partner_id}`}</strong><div style={partnerMetaStyle}>{item.partner_code ? `${item.partner_code} · ` : ""}ID {item.partner_id}</div></td><td style={tdStyle}>{item.payload?.step_name || "—"}</td><td style={tdStyle}>{item.channel} · {item.status}</td><td style={tdStyle}>{item.created_at ? new Date(item.created_at).toLocaleString() : "—"}</td></tr>)}</tbody></table></div>}</section>;
}

function formatEvent(event: string): string { return event.split("_").join(" "); }
const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headerStyle: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 17, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 0", color: "#475569", fontSize: 13 };
const buttonStyle: React.CSSProperties = { border: "1px solid #162623", background: "#162623", color: "#F6F4E8", borderRadius: 5, padding: "7px 11px", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12 };
const thStyle: React.CSSProperties = { padding: "9px 10px", textAlign: "left", background: "#E5EEE4", color: "#334155", whiteSpace: "nowrap" };
const tdStyle: React.CSSProperties = { padding: "9px 10px", borderTop: "1px solid #E2E8F0", color: "#1E293B", whiteSpace: "nowrap" };
const partnerMetaStyle: React.CSSProperties = { marginTop: 3, color: "#64748B", fontSize: 11 };
const emptyStyle: React.CSSProperties = { marginTop: 14, padding: 14, color: "#64748B", background: "#F8FAFC", borderRadius: 5 };
const errorStyle: React.CSSProperties = { marginTop: 12, color: "#991B1B", background: "#FEE2E2", padding: 10, borderRadius: 5, fontSize: 12 };
function badgeStyle(event: string): React.CSSProperties { const critical = event === "RUN_FAILED" || event === "NEEDS_REVIEW" || event === "RUN_REJECTED"; return { color: critical ? "#991B1B" : "#166534", background: critical ? "#FEE2E2" : "#DCFCE7", borderRadius: 12, padding: "3px 8px", fontSize: 10, fontWeight: 700 }; }
