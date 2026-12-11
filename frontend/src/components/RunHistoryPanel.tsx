import { useEffect, useState } from "react";

interface RunSummary {
  run_id: string;
  partner_id: number;
  campaign_id: number;
  partner_name: string | null;
  campaign_name: string | null;
  status: string;
  received_date: string;
  created_at: string | null;
  counts: { input: number; mail: number; rejected: number; pending: number };
  tolerance_breaches: { step_name: string; status: string }[];
}

interface RunReport {
  run_id: string;
  status: string;
  metrics: { step_name: string; in_count: number; passed_count: number; rejected_count: number; tolerance_status: string }[];
}

export default function RunHistoryPanel() {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [status, setStatus] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [report, setReport] = useState<RunReport | null>(null);
  const [error, setError] = useState("");
  const invalidDateRange = Boolean(dateFrom && dateTo && dateTo < dateFrom);

  async function refresh() {
    if (dateFrom && dateTo && dateTo < dateFrom) {
      setError("Received to must be on or after Received from.");
      return;
    }
    const token = sessionStorage.getItem("mf_token") || "";
    const params = new URLSearchParams();
    if (status) params.set("status", status);
    if (dateFrom) params.set("date_from", dateFrom);
    if (dateTo) params.set("date_to", dateTo);
    const response = await fetch(`/api/v1/runs?${params.toString()}`, { headers: { Authorization: `Bearer ${token}` } });
    if (!response.ok) { setError(await response.text()); return; }
    setError("");
    setRuns(await response.json());
  }

  async function openReport(runId: string) {
    const token = sessionStorage.getItem("mf_token") || "";
    const response = await fetch(`/api/v1/runs/${runId}/report`, { headers: { Authorization: `Bearer ${token}` } });
    if (!response.ok) { setError(await response.text()); return; }
    setError("");
    setReport(await response.json());
  }

  useEffect(() => { void refresh(); }, []);

  return <section style={panelStyle}>
    <div style={headerStyle}>
      <div><h2 style={headingStyle}>Run History</h2><p style={descriptionStyle}>Review authorized pipeline runs, outcomes, and tolerance breaches.</p></div>
      <button type="button" onClick={() => void refresh()} style={secondaryButton}>Refresh</button>
    </div>
    <div style={filtersStyle}>
      <label style={labelStyle}>Status<select value={status} onChange={(event) => setStatus(event.target.value)} style={inputStyle}><option value="">All statuses</option><option value="QUEUED">Queued</option><option value="RUNNING">Running</option><option value="COMPLETED">Completed</option><option value="NEEDS_REVIEW">Needs review</option><option value="FAILED">Failed</option><option value="REJECTED_BY_USER">Rejected</option></select></label>
      <label style={labelStyle}>Received from<input type="date" value={dateFrom} max={dateTo || undefined} onChange={(event) => { setDateFrom(event.target.value); setError(""); }} style={inputStyle} /></label>
      <label style={labelStyle}>Received to<input type="date" value={dateTo} min={dateFrom || undefined} onChange={(event) => { setDateTo(event.target.value); setError(""); }} style={inputStyle} /></label>
      <button type="button" disabled={invalidDateRange} onClick={() => void refresh()} style={primaryButton}>Apply filters</button>
    </div>
    {invalidDateRange && <div role="alert" style={errorStyle}>Received to must be on or after Received from.</div>}
    {error && <div style={errorStyle}>{error}</div>}
    <div style={{ overflowX: "auto" }}><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Run</th><th style={thStyle}>Partner</th><th style={thStyle}>Campaign</th><th style={thStyle}>Status</th><th style={thStyle}>Input</th><th style={thStyle}>Final mail</th><th style={thStyle}>Rejected</th><th style={thStyle}>Awaiting outcome</th><th style={thStyle}>Tolerance</th><th style={thStyle}>Report</th></tr></thead><tbody>
      {runs.map((run) => <tr key={run.run_id} style={bodyRow}><td style={tdStyle}>{run.run_id.slice(0, 8)}<div style={mutedStyle}>{run.received_date}</div></td><td style={tdStyle}>{run.partner_name || `Partner #${run.partner_id}`}</td><td style={tdStyle}>{run.campaign_name || `Campaign #${run.campaign_id}`}</td><td style={tdStyle}><span style={statusBadge(run.status)}>{run.status}</span></td><td style={tdStyle}>{run.counts.input}</td><td style={tdStyle}>{run.status === "COMPLETED" ? run.counts.mail : "Pending"}</td><td style={tdStyle}>{run.counts.rejected}</td><td style={tdStyle}>{run.counts.pending}</td><td style={tdStyle}>{run.tolerance_breaches.length ? run.tolerance_breaches.map((item) => <span key={`${item.step_name}-${item.status}`} style={badge(item.status)}>{item.step_name} {item.status === "NOT_CONFIGURED" ? "Not configured" : item.status}</span>) : <span style={badge("OK")}>OK</span>}</td><td style={tdStyle}><button type="button" onClick={() => void openReport(run.run_id)} style={linkButton}>View report</button></td></tr>)}
      {!runs.length && <tr><td colSpan={10} style={emptyCell}>No runs match the selected filters.</td></tr>}
    </tbody></table></div>
    {report && <div style={reportStyle}><strong>Run report · {report.run_id.slice(0, 8)} · {report.status}</strong><table style={{ ...tableStyle, marginTop: 8 }}><thead><tr style={headerRow}><th style={thStyle}>Step</th><th style={thStyle}>In</th><th style={thStyle}>Passed</th><th style={thStyle}>Rejected</th><th style={thStyle}>Tolerance</th></tr></thead><tbody>{report.metrics.map((metric) => <tr key={metric.step_name} style={bodyRow}><td style={tdStyle}>{metric.step_name}</td><td style={tdStyle}>{metric.in_count}</td><td style={tdStyle}>{metric.passed_count}</td><td style={tdStyle}>{metric.rejected_count}</td><td style={tdStyle}><span style={badge(metric.tolerance_status)}>{metric.tolerance_status === "NOT_CONFIGURED" ? "Not configured" : metric.tolerance_status}</span></td></tr>)}</tbody></table></div>}
  </section>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headerStyle: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 14px", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const filtersStyle: React.CSSProperties = { display: "flex", gap: 10, alignItems: "end", flexWrap: "wrap", padding: "12px 0 16px" };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12.5 };
const primaryButton: React.CSSProperties = { padding: "8px 11px", border: "1px solid #162623", borderRadius: 5, background: "#162623", color: "#F6F4E8", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const secondaryButton: React.CSSProperties = { ...primaryButton, background: "#E5EEE4", color: "#162623", borderColor: "#C0E1D2" };
const linkButton: React.CSSProperties = { border: 0, background: "transparent", color: "#236B55", fontSize: 12, fontWeight: 600, cursor: "pointer", padding: 0 };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600, whiteSpace: "nowrap" };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B", verticalAlign: "top" };
const mutedStyle: React.CSSProperties = { color: "#64748B", fontSize: 11, marginTop: 3 };
const emptyCell: React.CSSProperties = { padding: 20, textAlign: "center", color: "#64748B" };
const errorStyle: React.CSSProperties = { padding: 10, marginBottom: 12, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", borderRadius: 5, fontSize: 12.5 };
const reportStyle: React.CSSProperties = { marginTop: 16, padding: 12, border: "1px solid #D5DDD6", borderRadius: 6, background: "#F8FBF7", color: "#334155", fontSize: 12 };
function badge(value: string): React.CSSProperties { const stop = value === "STOP"; const warn = value === "WARN" || value === "NOT_CONFIGURED"; const neutral = value === "N/A"; return { display: "inline-block", margin: "0 4px 3px 0", borderRadius: 10, padding: "3px 7px", fontSize: 10, fontWeight: 700, color: stop ? "#991B1B" : warn ? "#92400E" : neutral ? "#475569" : "#166534", background: stop ? "#FEE2E2" : warn ? "#FEF3C7" : neutral ? "#E2E8F0" : "#DCFCE7" }; }
function statusBadge(value: string): React.CSSProperties { return { ...badge(value), background: value === "COMPLETED" ? "#DCFCE7" : value === "FAILED" || value === "NEEDS_REVIEW" ? "#FEE2E2" : "#E2E8F0" }; }
