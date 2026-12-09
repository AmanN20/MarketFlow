import { useEffect, useState } from "react";
import { RefreshCw } from "lucide-react";

interface Run { run_id: string; partner_id: number; campaign_id: number; status: string; current_step: string; created_at: string | null; }
interface Metric { step_name: string; metric_name: string; in_count: number; passed_count: number; changed_count: number; rejected_count: number; tolerance_status: string; reason_breakdown: Record<string, number>; }
export default function RunMetricsPanel() {
  const [runs, setRuns] = useState<Run[]>([]);
  const [selected, setSelected] = useState("");
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [error, setError] = useState("");
  const token = () => localStorage.getItem("mf_token") || "";
  const headers = () => ({ Authorization: `Bearer ${token()}` });
  async function refreshRuns() { const response = await fetch("/api/v1/runs", { headers: headers() }); if (response.ok) setRuns(await response.json()); }
  async function refreshMetrics(runId: string) { if (!runId) { setMetrics([]); return; } const response = await fetch(`/api/v1/runs/${runId}/metrics`, { headers: headers() }); if (response.ok) setMetrics((await response.json()).metrics); }
  useEffect(() => { void refreshRuns(); }, []);
  useEffect(() => { void refreshMetrics(selected); }, [selected]);
  async function evaluate() { if (!selected) return; const response = await fetch(`/api/v1/runs/${selected}/evaluate-tolerances`, { method: "POST", headers: headers() }); if (!response.ok) setError(await response.text()); else { setError(""); setMetrics((await response.json()).metrics); await refreshRuns(); } }
  return <section style={panelStyle}><div style={headerStyle}><div><h2 style={headingStyle}>Pipeline Run Metrics</h2><p style={descriptionStyle}>Review counts and configured tolerance status for each completed processing station.</p></div><button type="button" onClick={() => void refreshRuns()} style={iconButton}><RefreshCw size={15} /></button></div><label style={labelStyle}>Pipeline run<select value={selected} onChange={(event) => setSelected(event.target.value)} style={inputStyle}><option value="">Select a run</option>{runs.map((run) => <option key={run.run_id} value={run.run_id}>{run.run_id.slice(0, 8)} · Partner {run.partner_id} · {run.status}</option>)}</select></label>{error && <div style={errorStyle}>{error}</div>}{selected && <><div style={{ display: "flex", justifyContent: "flex-end", marginTop: 12 }}><button type="button" onClick={() => void evaluate()} style={primaryButton}>Evaluate tolerances</button></div><div style={{ overflowX: "auto", marginTop: 14 }}><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Step</th><th style={thStyle}>In</th><th style={thStyle}>Passed</th><th style={thStyle}>Changed</th><th style={thStyle}>Rejected</th><th style={thStyle}>Tolerance</th><th style={thStyle}>Reasons</th></tr></thead><tbody>{metrics.map((metric) => <tr key={`${metric.step_name}-${metric.metric_name}`} style={bodyRow}><td style={tdStyle}>{metric.step_name}</td><td style={tdStyle}>{metric.in_count}</td><td style={tdStyle}>{metric.passed_count}</td><td style={tdStyle}>{metric.changed_count}</td><td style={tdStyle}>{metric.rejected_count}</td><td style={tdStyle}><span style={statusStyle(metric.tolerance_status)}>{metric.tolerance_status}</span></td><td style={tdStyle}>{Object.entries(metric.reason_breakdown).map(([reason, count]) => `${reason}: ${count}`).join(", ") || "—"}</td></tr>)}{metrics.length === 0 && <tr><td colSpan={7} style={emptyCell}>No completed step metrics for this run yet.</td></tr>}</tbody></table></div></>}</section>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headerStyle: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 14px", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12.5 };
const iconButton: React.CSSProperties = { display: "inline-flex", padding: 8, border: "1px solid #CBD5E1", borderRadius: 5, background: "#FFFFFF", cursor: "pointer" };
const primaryButton: React.CSSProperties = { padding: "8px 11px", border: "1px solid #162623", borderRadius: 5, background: "#162623", color: "#F6F4E8", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600 };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B", verticalAlign: "top" };
const emptyCell: React.CSSProperties = { padding: 20, textAlign: "center", color: "#64748B" };
const errorStyle: React.CSSProperties = { padding: 10, marginTop: 12, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", borderRadius: 5, fontSize: 12.5 };
function statusStyle(status: string): React.CSSProperties { const stop = status === "STOP"; const warn = status === "WARN"; return { display: "inline-block", borderRadius: 10, padding: "3px 7px", fontSize: 10.5, fontWeight: 700, color: stop ? "#991B1B" : warn ? "#92400E" : "#166534", background: stop ? "#FEE2E2" : warn ? "#FEF3C7" : "#DCFCE7" }; }
