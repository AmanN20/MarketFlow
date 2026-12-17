import { useEffect, useState } from "react";
import { Download, Mail, RefreshCw } from "lucide-react";

interface Run { pipeline_version_id?: number; run_id: string; run_number: number; partner_id: number; partner_name: string | null; partner_code: string | null; campaign_id: number; campaign_name: string | null; product_code: string | null; raw_file_name: string; received_date: string; status: string; current_step: string; created_at: string | null; }
interface Metric { step_name: string; metric_name: string; in_count: number; passed_count: number; changed_count: number; rejected_count: number; tolerance_status: string; rate_pct: number; stop_threshold_pct: number | null; reason_breakdown: Record<string, number>; }
interface RecordResult { record_id: string; input_row: number; status: string; final_step: string; reason_code: string | null; reason_codes: string[]; reason_details?: string[]; values: Record<string, string | null>; }
interface RunReport { run_id: string; stages: {name:string;operations:string[];skipped?:boolean}[]; metrics: Metric[]; status: string; raw_in: number; final_mail_count: number; reject_count: number; pending_count: number; output_ready: boolean; reconciliation: { expected_reject_count: number | null; reconciled: boolean | null }; rejects_by_step_and_reason: Record<string, Record<string, number>>; }
interface RunApproval { id: number; run_id: string; status: string; payload: { requested_decision?: string }; comment: string | null; }

interface RunReport {
  delivery?: { recipient: string | null; issue: string | null } | null;
}

function PartnerReport({ run, delivery }: { run: Run; delivery: NonNullable<RunReport["delivery"]> }) {
  const [busy, setBusy] = useState<"pdf" | "email" | null>(null);
  const [message, setMessage] = useState("");
  const [accepted, setAccepted] = useState(false);
  const { recipient, issue } = delivery;

  async function submit(action: "pdf" | "email") {
    const email = action === "email";
    if (busy) return;
    if (email && (!recipient || issue || !window.confirm(
      `Email the ${run.status.replace(/_/g, " ").toLowerCase()} run #${run.run_number} PDF to ${run.partner_name} at ${recipient}?`
    ))) return;
    setBusy(action);
    setMessage("");
    try {
      const response = await fetch(`/api/v1/runs/${run.run_id}/report${email ? "/email" : ".pdf"}`, {
        method: email ? "POST" : "GET",
        headers: { Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}`, "Content-Type": "application/json" },
        body: email ? JSON.stringify({ recipient, status: run.status }) : undefined,
      });
      if (!response.ok) {
        const error = await response.json();
        setMessage(typeof error.detail === "string" ? error.detail : "Unable to process the report.");
      } else if (email) {
        setAccepted(true);
        setMessage(`SendGrid accepted the report for delivery to ${recipient}.`);
      } else {
        const link = document.createElement("a");
        link.href = URL.createObjectURL(await response.blob());
        link.download = `run-${run.run_id}.pdf`;
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
      }
    } catch {
      setMessage(email ? "Delivery status unknown. Check SendGrid before resending." : "Could not download the PDF.");
    } finally {
      setBusy(null);
    }
  }

  return <section style={reportStyle} aria-label="Partner report">
    <strong>Partner report</strong>
    <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", marginTop: 8 }}>
      <button type="button" style={downloadButton} disabled={!!busy} onClick={() => void submit("pdf")}>
        <Download size={14} />{busy === "pdf" ? "Preparing PDF…" : "Download PDF"}
      </button>
      <button type="button" style={{ ...downloadButton, opacity: issue || busy ? 0.6 : 1, cursor: issue || busy ? "default" : "pointer" }}
        disabled={!!busy || !!issue} onClick={() => void submit("email")}>
        <Mail size={14} />{busy === "email" ? "Sending…" : accepted ? "Email again" : "Email report"}
      </button>
      <span>{run.partner_name}{recipient && ` · ${recipient}`}</span>
    </div>
    <div role="status" style={descriptionStyle}>{message || issue}</div>
  </section>;
}

export default function RunMetricsPanel({ initialRunId = "" }: { initialRunId?: string }) {
  const [runs, setRuns] = useState<Run[]>([]);
  const [selected, setSelected] = useState(initialRunId);
  const [partnerFilter, setPartnerFilter] = useState("");
  const [productFilter, setProductFilter] = useState("");
  const [metrics, setMetrics] = useState<Metric[]>([]);
  const [report, setReport] = useState<RunReport | null>(null);
  const [reviewComment, setReviewComment] = useState("");
  const [approvals, setApprovals] = useState<RunApproval[]>([]);
  const [approvalsLoaded, setApprovalsLoaded] = useState(false);
  const [submittingDecision, setSubmittingDecision] = useState(false);
  const [error, setError] = useState("");
  const token = () => sessionStorage.getItem("mf_token") || "";
  const headers = () => ({ Authorization: `Bearer ${token()}` });
  const selectedRun = runs.find((run) => run.run_id === selected);
  const partnerOptions = Array.from(new Map(runs.map((run) => [run.partner_id, { id: run.partner_id, name: run.partner_name || `Partner ${run.partner_id}`, code: run.partner_code }])).values()).sort((a, b) => a.name.localeCompare(b.name));
  const activePartnerId = partnerFilter || String(selectedRun?.partner_id || runs[0]?.partner_id || "");
  const partnerRuns = runs.filter((run) => String(run.partner_id) === activePartnerId);
  const productOptions = Array.from(new Set(partnerRuns.map((run) => run.product_code || "Unspecified product"))).sort();
  const activeProduct = productFilter || (selectedRun && String(selectedRun.partner_id) === activePartnerId ? selectedRun.product_code || "Unspecified product" : productOptions[0] || "");
  const visibleRuns = partnerRuns.filter((run) => (run.product_code || "Unspecified product") === activeProduct);
  const stopMetric = metrics.find(metric => metric.tolerance_status === "STOP" &&
    (selectedRun?.status !== "NEEDS_REVIEW" || metric.step_name === selectedRun.current_step));
  const runApprovals = approvals.filter((approval) => approval.run_id === selected);
  const pendingApproval = runApprovals.find((approval) => approval.status === "PENDING");
  const lastDecidedApproval = runApprovals.find((approval) => approval.status !== "PENDING");
  const outputUnavailable = report !== null && ["FAILED", "REJECTED_INTAKE", "REJECTED_BY_USER"].includes(report.status);

  async function refreshRuns() {
    const response = await fetch("/api/v1/runs?limit=25", { headers: headers() });
    if (response.ok) setRuns(await response.json());
  }
  async function refreshReport(runId: string) {
    if (!runId) { setReport(null); setMetrics([]); return; }
    const response = await fetch(`/api/v1/runs/${runId}/report`, { headers: headers() });
    if (response.ok) {
      const data = await response.json();
      setReport(data);
      setMetrics(data.metrics || []);
    }
  }
  async function refreshApprovals() {
    const response = await fetch("/api/v1/runs/approvals", { headers: headers() });
    if (response.ok) { setApprovals(await response.json()); setApprovalsLoaded(true); }
    else { setApprovalsLoaded(false); setError("Unable to load run approval status. Refresh before requesting another decision."); }
  }
  useEffect(() => { void refreshRuns(); }, []);
  useEffect(() => {
    setReport(null);
    setMetrics([]);
    setError("");
    void refreshReport(selected);
    if (selected) { setApprovalsLoaded(false); void refreshApprovals(); }
    else { setApprovals([]); }
  }, [selected]);
  useEffect(() => {
    if (!selected || !selectedRun || ["COMPLETED", "FAILED", "REJECTED_INTAKE", "REJECTED_BY_USER"].includes(selectedRun.status)) return;
    const timer = window.setInterval(() => { void refreshRuns(); void refreshReport(selected); if (selectedRun.status === "NEEDS_REVIEW") void refreshApprovals(); }, 5000);
    return () => window.clearInterval(timer);
  }, [selected, selectedRun?.status, selectedRun?.current_step]);

  async function evaluate() {
    if (!selected) return;
    const response = await fetch(`/api/v1/runs/${selected}/evaluate-tolerances`, { method: "POST", headers: headers() });
    if (!response.ok) setError(await response.text()); else { setError(""); await Promise.all([refreshReport(selected), refreshRuns()]); }
  }
  async function submitDecision(decision: "APPROVE" | "REJECT") {
    if (!selected || !reviewComment.trim()) { setError("A decision comment is required."); return; }
    if (!approvalsLoaded || pendingApproval || submittingDecision) return;
    setSubmittingDecision(true);
    try {
      const response = await fetch(`/api/v1/runs/${selected}/decision`, { method: "POST", headers: { ...headers(), "Content-Type": "application/json" }, body: JSON.stringify({ decision, comment: reviewComment.trim() }) });
      if (!response.ok) { const body = await response.json().catch(() => null); throw new Error(body?.detail || "Unable to submit decision request."); }
      const request = await response.json();
      setApprovals((current) => [{ id: request.approval_id, run_id: selected, status: "PENDING", payload: { requested_decision: decision }, comment: null }, ...current]);
      setError(""); setReviewComment("");
      await refreshRuns();
      await refreshApprovals();
    } catch (cause) { setError(cause instanceof Error ? cause.message : "Unable to submit decision request."); }
    finally { setSubmittingDecision(false); }
  }
  async function downloadOutput(kind: "mail" | "rejects") {
    if (!selected) return;
    const response = await fetch(`/api/v1/runs/${selected}/downloads/${kind}`, { headers: headers() });
    if (!response.ok) { setError(await response.text()); return; }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${selected}_${kind}.csv`;
    link.click();
    URL.revokeObjectURL(url);
  }

  return <section style={panelStyle}>
    <div style={headerStyle}><div><h2 style={headingStyle}>Pipeline Run Metrics</h2><p style={descriptionStyle}>Review pipeline progress, station counts, and record-level outcomes.</p></div><button type="button" onClick={() => void refreshRuns()} style={iconButton}><RefreshCw size={15} /></button></div>
    <div style={runFiltersStyle}>
      <label style={labelStyle}>Partner<select value={activePartnerId} onChange={(event) => { setPartnerFilter(event.target.value); setProductFilter(""); setSelected(""); }} style={inputStyle}>{partnerOptions.map((partner) => <option key={partner.id} value={partner.id}>{partner.name} ({partner.code || partner.id})</option>)}</select></label>
      <label style={labelStyle}>Product<select value={activeProduct} onChange={(event) => { setProductFilter(event.target.value); setSelected(""); }} style={inputStyle}>{productOptions.map((product) => <option key={product} value={product}>{product}</option>)}</select></label>
      <label style={labelStyle}>Run<select value={visibleRuns.some((run) => run.run_id === selected) ? selected : ""} onChange={(event) => setSelected(event.target.value)} style={inputStyle}><option value="">Select a run</option>{visibleRuns.map((run) => <option key={run.run_id} value={run.run_id}>#{String(run.run_number).padStart(4, "0")} · {run.status} · {run.raw_file_name}</option>)}</select></label>
    </div>
    {selectedRun && <div style={runIdentityStyle}>Run #{String(selectedRun.run_number).padStart(4, "0")} · {selectedRun.campaign_name || `Campaign ${selectedRun.campaign_id}`} · created {selectedRun.created_at ? new Date(selectedRun.created_at).toLocaleString() : selectedRun.received_date} · ID <code>{selectedRun.run_id}</code> ? Pipeline {selectedRun.pipeline_version_id ? 'v' + selectedRun.pipeline_version_id : 'Standard'}</div>}
    {selectedRun && report?.run_id === selectedRun.run_id && <PipelineWaterfall run={selectedRun} stages={report.stages} />}
    {selectedRun && report?.run_id === selectedRun.run_id && report.status === selectedRun.status && report.delivery &&
      <PartnerReport key={selectedRun.run_id} run={selectedRun} delivery={report.delivery} />}
    {error && <div style={errorStyle}>{error}</div>}
    {selected && <>
      {selectedRun?.status === "NEEDS_REVIEW" && <div style={reviewBox}><strong>Stop threshold breached</strong><p style={descriptionStyle}>{stopMetric && stopMetric.stop_threshold_pct !== null ? `${stopMetric.step_name} ${stopMetric.metric_name.replace("_", " ")}: ${stopMetric.rejected_count} of ${stopMetric.in_count} (${stopMetric.rate_pct}%) exceeded the ${stopMetric.stop_threshold_pct}% stop limit. ` : ""}A different Admin or Operations user must approve the decision.</p>{!approvalsLoaded ? <p style={descriptionStyle}>Checking approval status…</p> : pendingApproval ? <p role="status" style={descriptionStyle}>Request #{pendingApproval.id} to {pendingApproval.payload.requested_decision === "APPROVE" ? "continue" : "reject"} this run is awaiting review. Check Run Approvals for the checker decision.</p> : <>{lastDecidedApproval?.status === "REJECTED" && <p role="status" style={descriptionStyle}>Request #{lastDecidedApproval.id} was declined by the checker. {lastDecidedApproval.comment || "You may submit a new request."}</p>}<textarea value={reviewComment} onChange={(event) => setReviewComment(event.target.value)} placeholder="Explain the review decision" style={textareaStyle} /><div style={{ display: "flex", gap: 8, marginTop: 8 }}><button type="button" disabled={submittingDecision} onClick={() => void submitDecision("APPROVE")} style={primaryButton}>Request continuation</button><button type="button" disabled={submittingDecision} onClick={() => void submitDecision("REJECT")} style={rejectButton}>Request rejection</button></div></>}</div>}
      {selectedRun?.status === "COMPLETED" && stopMetric && <div style={reviewBox}><strong>Completed run exceeded a stop threshold</strong><p style={descriptionStyle}>{stopMetric.step_name} rejected {stopMetric.rejected_count} of {stopMetric.in_count} records ({stopMetric.rate_pct}%), above the {stopMetric.stop_threshold_pct}% stop limit. Check this run's layout and review history before using its output. Re-upload the original file to process it with the corrected gate.</p></div>}
      {report && <div style={reportStyle}><strong>{report.output_ready ? "Run reconciliation" : outputUnavailable ? "Run stopped before output" : "Run progress (output pending)"}</strong><div style={reportGrid}><span>Raw input <b>{report.raw_in}</b></span><span>Rejected so far <b>{report.reject_count}</b></span><span>Awaiting outcome <b>{report.pending_count}</b></span><span>Final mail <b>{report.output_ready ? report.final_mail_count : outputUnavailable ? "Unavailable" : "Pending"}</b></span><span style={{ color: report.reconciliation.reconciled === null ? "#92400E" : report.reconciliation.reconciled ? "#166534" : "#991B1B" }}>{report.reconciliation.reconciled === null ? outputUnavailable ? "Reconciliation unavailable" : "Reconciliation pending" : report.reconciliation.reconciled ? "Reconciled" : "Needs investigation"}</span></div></div>}
      <div style={{ display: "flex", justifyContent: "space-between", gap: 8, flexWrap: "wrap", marginTop: 12 }}><button type="button" onClick={() => void evaluate()} style={primaryButton}>Evaluate tolerances</button>{selectedRun?.status === "COMPLETED" && <div style={{ display: "flex", gap: 8 }}><button type="button" onClick={() => void downloadOutput("mail")} style={downloadButton}><Download size={13} /> Final mail file</button><button type="button" onClick={() => void downloadOutput("rejects")} style={downloadButton}><Download size={13} /> Reject file</button></div>}</div>
      <div style={{ overflowX: "auto", marginTop: 14 }}><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Step</th><th style={thStyle}>In</th><th style={thStyle}>Passed</th><th style={thStyle}>Changed</th><th style={thStyle}>Rejected</th><th style={thStyle}>Tolerance</th><th style={thStyle}>Reasons</th></tr></thead><tbody>{metrics.map((metric) => <MetricRow key={`${selected}-${metric.step_name}-${metric.metric_name}`} metric={metric} runId={selected} />)}{metrics.length === 0 && <tr><td colSpan={7} style={emptyCell}>{selected ? "Loading run metrics..." : "Select a run to view its metrics."}</td></tr>}</tbody></table></div>
    </>}
  </section>;
}

function MetricRow({ metric, runId }: { metric: Metric; runId: string }) {
  const [expanded, setExpanded] = useState(false);
  const [records, setRecords] = useState<RecordResult[]>([]);
  const [loadingRecords, setLoadingRecords] = useState(false);
  const [loaded, setLoaded] = useState(false);
  async function toggleExpanded() {
    const next = !expanded;
    setExpanded(next);
    if (!next || loaded || loadingRecords) return;
    setLoadingRecords(true);
    try {
      const params = new URLSearchParams({ step: metric.step_name, limit: "200" });
      const response = await fetch(`/api/v1/runs/${runId}/records?${params}`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` } });
      if (response.ok) setRecords((await response.json()).records || []);
    } catch {
      setRecords([]);
    } finally {
      setLoaded(true);
      setLoadingRecords(false);
    }
  }
  return <>
    <tr style={{ ...bodyRow, cursor: "pointer" }} onClick={() => void toggleExpanded()} aria-expanded={expanded}>
      <td style={tdStyle}><span style={expandIcon}>{expanded ? "▾" : "▸"}</span>{metric.step_name}</td><td style={tdStyle}>{metric.in_count}</td><td style={tdStyle}>{metric.passed_count}</td><td style={tdStyle}>{metric.changed_count}</td><td style={tdStyle}>{metric.rejected_count}</td><td style={tdStyle}><span title={metric.tolerance_status === "NOT_CONFIGURED" ? "This stage ran, but no warning or stop threshold is configured for it." : undefined} style={statusStyle(metric.tolerance_status)}>{metric.tolerance_status === "NOT_CONFIGURED" ? "No threshold" : metric.tolerance_status}</span>{metric.stop_threshold_pct !== null && <div style={toleranceDetail}>{metric.rate_pct}% / stop &gt; {metric.stop_threshold_pct}%</div>}</td><td style={tdStyle}>{Object.entries(metric.reason_breakdown).map(([reason, count]) => `${reason}: ${count}`).join(", ") || (metric.rejected_count ? `${metric.rejected_count} affected record${metric.rejected_count === 1 ? "" : "s"}` : "—")}</td>
    </tr>
    {expanded && <tr><td colSpan={7} style={expandedCell}>{loadingRecords ? <span style={noRecords}>Loading record details...</span> : records.length === 0 ? <span style={noRecords}>No record-level outcomes are associated with this stage.</span> : <div style={recordTableWrap}><table style={recordTable}><thead><tr><th style={detailTh}>Input row</th><th style={detailTh}>Status</th><th style={detailTh}>Record data</th><th style={detailTh}>Reason</th></tr></thead><tbody>{records.map((record) => <tr key={record.record_id}><td style={detailTd}>{record.input_row}</td><td style={detailTd}>{record.status}</td><td style={detailTd}>{Object.entries(record.values || {}).filter(([, value]) => value).map(([key, value]) => `${key}: ${value}`).join(" · ") || "—"}</td><td style={detailTd}>{record.reason_details?.join(" ") || record.reason_code || record.reason_codes?.join(", ") || "No rejection reason"}</td></tr>)}</tbody></table></div>}</td></tr>}
  </>;
}

function PipelineWaterfall({ run, stages }: { run: Run; stages: RunReport["stages"] }) {
  const [records, setRecords] = useState<RecordResult[]>([]);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [loadingRecords, setLoadingRecords] = useState(false);
  const currentIndex = Math.max(0, stages.findIndex(stage=>stage.operations.includes(run.current_step)));
  const terminal = run.status === "COMPLETED";
  const selectedStage=stages.find(stage=>stage.operations.join("+")===expanded);
  const selectedRecords=selectedStage?records.filter(record=>selectedStage.operations.includes(record.final_step)):[];
  const progress = terminal ? 100 : Math.round((currentIndex / (Math.max(1, stages.length - 1))) * 100);
  useEffect(() => { setRecords([]); setExpanded(null); }, [run.run_id]);
  async function toggleStage(stage: RunReport["stages"][number]) {
    const stageKey = stage.operations.join("+");
    if (expanded === stageKey) { setExpanded(null); return; }
    setExpanded(stageKey);
    setLoadingRecords(true);
    try {
      const authToken = sessionStorage.getItem("mf_token") || "";
      const responses = await Promise.all(stage.operations.map(async (step) => {
        const params = new URLSearchParams({ step, limit: "200" });
        const response = await fetch(`/api/v1/runs/${run.run_id}/records?${params}`, { headers: { Authorization: `Bearer ${authToken}` } });
        return response.ok ? (await response.json()).records as RecordResult[] : [];
      }));
      setRecords(responses.flat());
    } catch {
      setRecords([]);
    } finally {
      setLoadingRecords(false);
    }
  }
  return <div style={waterfallStyle} aria-label="Pipeline progress">
    <div style={waterfallHeader}><strong>Pipeline progress — click a stage for record details</strong><span style={statusStyle(run.status === "NEEDS_REVIEW" || run.status === "FAILED" ? "STOP" : "OK")}>{run.status}</span></div>
    <div style={progressTrack}><div style={{ ...progressFill, width: `${progress}%`, background: run.status === "FAILED" || run.status === "NEEDS_REVIEW" ? "#D97706" : "#236B55" }} /></div>
    <div style={stageGrid}>{stages.map((stage, index) => {
      const done = terminal || index < currentIndex || Boolean(stage.skipped);
      const current = !terminal && !stage.skipped && index === currentIndex;
      const failed = run.status === "FAILED" && current;
      const stageKey=stage.operations.join("+");
      const isExpanded = expanded === stageKey;
      return <div key={stageKey} style={stageItem}>
        <button type="button" aria-expanded={isExpanded} title={`Show ${stage.name} details`} onClick={() => void toggleStage(stage)} style={stageButton}><div style={stageDot(done, current, failed)}>{stage.skipped ? "–" : done ? "✓" : index + 1}</div><span style={{ ...stageLabel, fontWeight: current ? 700 : 500 }}>{stage.name}{stage.skipped ? " · skipped" : ""}</span><small style={stageCount}>{isExpanded?"Hide details":"View details"}</small></button>
      </div>;
    })}</div>
    {selectedStage&&<div style={stageDetails}><strong>{selectedStage.name} details</strong>{loadingRecords?<span style={noRecords}>Loading record details...</span>:selectedRecords.length?selectedRecords.slice(0,100).map(record=><div key={record.record_id} style={recordRow}><strong>Row {record.input_row}</strong><span>{record.status}</span><span>{record.reason_code||"No rejection reason"}</span></div>):<span style={noRecords}>No records stopped at this stage.</span>}</div>}
    <div style={waterfallCaption}>{terminal ? "All pipeline stations completed. Expand a stage to inspect affected records." : `Currently processing: ${run.current_step.replace("_", " ")}.`}</div>
  </div>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headerStyle: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 14px", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, minWidth: 0, color: "#334155", fontSize: 12, fontWeight: 600 };
const runFiltersStyle: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12, marginTop: 14 };
const runIdentityStyle: React.CSSProperties = { marginTop: 10, color: "#475569", fontSize: 12, overflowWrap: "anywhere" };
const inputStyle: React.CSSProperties = { width: "100%", minWidth: 0, boxSizing: "border-box", padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12.5 };
const iconButton: React.CSSProperties = { display: "inline-flex", padding: 8, border: "1px solid #CBD5E1", borderRadius: 5, background: "#FFFFFF", cursor: "pointer" };
const primaryButton: React.CSSProperties = { padding: "8px 11px", border: "1px solid #162623", borderRadius: 5, background: "#162623", color: "#F6F4E8", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600 };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B", verticalAlign: "top" };
const toleranceDetail: React.CSSProperties = { marginTop: 4, color: "#64748B", fontSize: 11, whiteSpace: "nowrap" };
const expandIcon: React.CSSProperties = { display: "inline-block", width: 16, color: "#236B55", fontWeight: 700 };
const expandedCell: React.CSSProperties = { padding: 0, background: "#F8FBF7", borderTop: "1px solid #D5DDD6" };
const recordTableWrap: React.CSSProperties = { padding: "10px 14px 12px 32px", overflowX: "auto" };
const recordTable: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 11.5 };
const detailTh: React.CSSProperties = { padding: "7px 8px", textAlign: "left", background: "#E5EEE4", color: "#334155", whiteSpace: "nowrap" };
const detailTd: React.CSSProperties = { padding: "7px 8px", borderTop: "1px solid #E2E8F0", color: "#334155", verticalAlign: "top" };
const emptyCell: React.CSSProperties = { padding: 20, textAlign: "center", color: "#64748B" };
const errorStyle: React.CSSProperties = { padding: 10, marginTop: 12, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", borderRadius: 5, fontSize: 12.5 };
const reportStyle: React.CSSProperties = { marginTop: 14, padding: 12, border: "1px solid #D5DDD6", borderRadius: 6, background: "#F8FBF7", color: "#334155", fontSize: 12 };
const reportGrid: React.CSSProperties = { display: "flex", gap: 18, flexWrap: "wrap", marginTop: 8 };
const reviewBox: React.CSSProperties = { marginTop: 14, padding: 14, border: "1px solid #F4C36A", background: "#FFFBEB", borderRadius: 6 };
const textareaStyle: React.CSSProperties = { width: "100%", minHeight: 64, padding: 8, border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12.5, resize: "vertical", boxSizing: "border-box" };
const rejectButton: React.CSSProperties = { padding: "8px 11px", border: "1px solid #DC9B9B", borderRadius: 5, background: "#FDECEC", color: "#8B2C2C", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const downloadButton: React.CSSProperties = { display: "inline-flex", alignItems: "center", gap: 5, padding: "8px 11px", border: "1px solid #C0E1D2", borderRadius: 5, background: "#E5EEE4", color: "#162623", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const waterfallStyle: React.CSSProperties = { marginTop: 16, padding: 14, border: "1px solid #D5DDD6", borderRadius: 6, background: "#F8FBF7" };
const waterfallHeader: React.CSSProperties = { display: "flex", justifyContent: "space-between", alignItems: "center", color: "#0F172A", fontSize: 13 };
const progressTrack: React.CSSProperties = { height: 7, background: "#DDE7DF", borderRadius: 8, margin: "12px 0 14px", overflow: "hidden" };
const progressFill: React.CSSProperties = { height: "100%", borderRadius: 8, transition: "width 300ms ease" };
const stageGrid: React.CSSProperties = { display: "grid", gridAutoFlow: "column", gridAutoColumns: "150px", gap: 8, width: "100%", maxWidth: "100%", overflowX: "auto", paddingBottom: 6 };
const stageItem: React.CSSProperties = { display: "grid", justifyItems: "center", alignContent: "start", gap: 5, minWidth: 0 };
const stageButton: React.CSSProperties = { display: "grid", justifyItems: "center", alignContent: "start", gap: 5, width: "100%", border: 0, background: "transparent", cursor: "pointer", padding: 2 };
const stageLabel: React.CSSProperties = { width: "100%", minHeight: 26, fontSize: 10.5, lineHeight: 1.25, color: "#475569", textAlign: "center", whiteSpace: "normal", overflowWrap: "anywhere" };
const stageCount: React.CSSProperties = { fontSize: 9, color: "#64748B", minHeight: 11 };
const stageDetails: React.CSSProperties = { gridColumn: "1 / -1", width: "min(520px, 90vw)", maxHeight: 180, overflowY: "auto", padding: 8, border: "1px solid #D5DDD6", borderRadius: 5, background: "#FFFFFF", textAlign: "left" };
const recordRow: React.CSSProperties = { display: "grid", gridTemplateColumns: "60px 1fr 2fr", gap: 8, padding: "5px 0", borderBottom: "1px solid #F1F5F9", fontSize: 10.5, color: "#334155" };
const noRecords: React.CSSProperties = { display: "block", padding: 6, color: "#64748B", fontSize: 10.5 };
const waterfallCaption: React.CSSProperties = { marginTop: 12, color: "#64748B", fontSize: 11.5 };
function statusStyle(status: string): React.CSSProperties { const stop = status === "STOP"; const warn = status === "WARN" || status === "NOT_CONFIGURED"; const neutral = status === "N/A"; return { display: "inline-block", borderRadius: 10, padding: "3px 7px", fontSize: 10.5, fontWeight: 700, color: stop ? "#991B1B" : warn ? "#92400E" : neutral ? "#475569" : "#166534", background: stop ? "#FEE2E2" : warn ? "#FEF3C7" : neutral ? "#E2E8F0" : "#DCFCE7" }; }
function stageDot(done: boolean, current: boolean, failed: boolean): React.CSSProperties { return { display: "grid", placeItems: "center", width: 24, height: 24, borderRadius: "50%", background: failed ? "#FEE2E2" : done ? "#DCFCE7" : current ? "#FEF3C7" : "#E2E8F0", color: failed ? "#991B1B" : done ? "#166534" : current ? "#92400E" : "#64748B", border: current ? "2px solid #D97706" : "1px solid transparent", fontSize: 10, fontWeight: 700 }; }
