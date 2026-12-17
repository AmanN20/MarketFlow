import { Fragment, useEffect, useState } from "react";

interface RunOption { run_id: string; run_number: number; partner_id: number; partner_name: string | null; partner_code: string | null; raw_file_name: string; received_date: string; status: string; }

interface LineageEvent {
  id: number;
  step: string;
  status: string;
  reason_code: string | null;
  reason_codes: string[];
  match_key: string | null;
  suppression_rule_id: number | null;
  before: Record<string, unknown>;
  after: Record<string, unknown>;
  created_at: string | null;
}

interface LineageRecord {
  record_id: string;
  input_row: number;
  status: string;
  final_step: string;
  reason_code: string | null;
  reason_codes: string[];
  values: Record<string, string | null>;
  run: { run_id: string; partner_id: number; partner_name: string | null; raw_file_name: string; received_date: string; status: string; ruleset_version_id: number; reference_version_ids: Record<string, number>; raw_checksum_sha256: string };
  lineage: LineageEvent[];
}

export default function LineageInspectorPanel() {
  const [runId, setRunId] = useState("");
  const [partnerId, setPartnerId] = useState("");
  const [runs, setRuns] = useState<RunOption[]>([]);
  const [records, setRecords] = useState<LineageRecord[]>([]);
  const [selected, setSelected] = useState<LineageRecord | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    const headers = { Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` };
    fetch("/api/v1/runs?limit=500", { headers, signal: controller.signal })
      .then(async response => { if (!response.ok) throw new Error("Unable to load partners and runs."); return response.json(); })
      .then(setRuns)
      .catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Unable to load runs."); });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    setRecords([]); setSelected(null); setError("");
    if (!partnerId || !runId) { setLoading(false); return; }
    const controller = new AbortController();
    const params = new URLSearchParams({ partner_id: partnerId, run_id: runId });
    setLoading(true);
    fetch(`/api/v1/lineage?${params}`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` }, signal: controller.signal })
      .then(async response => { const body = await response.json(); if (!response.ok) throw new Error(body.detail || "Unable to load lineage."); return body; })
      .then(body => { setRecords(body.records || []); if (!body.records?.length) setError("No records found for this run."); })
      .catch(reason => { if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Unable to load lineage."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [partnerId, runId]);

  const partners = Array.from(new Map(runs.map(run => [run.partner_id, run])).values()).sort((a, b) => (a.partner_name || "").localeCompare(b.partner_name || ""));
  const partnerRuns = runs.filter(run => String(run.partner_id) === partnerId);

  return <section style={panelStyle}>
    <div style={headerStyle}><div><h2 style={headingStyle}>Lineage Inspector</h2><p style={descriptionStyle}>Trace a record from raw input to its final mailed, rejected, suppressed, or selected outcome.</p></div><span style={badgeStyle}>Read-only</span></div>
    <div style={searchGrid}>
      <label style={labelStyle}>Partner<select style={inputStyle} value={partnerId} onChange={event => { setPartnerId(event.target.value); setRunId(""); }}><option value="">Select a partner</option>{partners.map(partner => <option key={partner.partner_id} value={partner.partner_id}>{partner.partner_name || `Partner #${partner.partner_id}`}{partner.partner_code ? ` (${partner.partner_code})` : ""}</option>)}</select></label>
      <label style={labelStyle}>Run<select style={inputStyle} value={runId} disabled={!partnerId} onChange={event => setRunId(event.target.value)}><option value="">Select a run</option>{partnerRuns.map(run => <option key={run.run_id} value={run.run_id}>#{String(run.run_number).padStart(4, "0")} · {run.raw_file_name} · {run.received_date} · {run.status}</option>)}</select></label>
    </div>
    {loading && <p role="status" style={descriptionStyle}>Loading record lineage...</p>}
    {runId && records.length === 100 && <p style={descriptionStyle}>Showing the first 100 records in this run.</p>}
    {error && <div style={errorStyle}>{error}</div>}
    {records.length > 0 && <div style={{ overflowX: "auto", marginTop: 16 }}><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Record</th><th style={thStyle}>Run / file</th><th style={thStyle}>Final status</th><th style={thStyle}>Reason</th><th style={thStyle}>Action</th></tr></thead><tbody>{records.map((item) => {
      const expanded = selected?.record_id === item.record_id;
      return <Fragment key={item.record_id}>
        <tr style={bodyRow}><td style={tdStyle}><code>{item.record_id}</code><div style={mutedStyle}>Input row {item.input_row}</div></td><td style={tdStyle}><code>{item.run.run_id.slice(0, 8)}</code><div style={mutedStyle}>{item.run.raw_file_name}</div></td><td style={tdStyle}>{item.status}<div style={mutedStyle}>{item.final_step}</div></td><td style={tdStyle}>{item.reason_code || item.reason_codes.join(", ") || "—"}</td><td style={tdStyle}><button type="button" aria-expanded={expanded} onClick={() => setSelected(expanded ? null : item)} style={smallButton}>{expanded ? "Hide details" : "Inspect"}</button></td></tr>
        {expanded && <tr><td colSpan={5} style={expandedCell}><LineageDetail item={item} /></td></tr>}
      </Fragment>;
    })}</tbody></table></div>}
  </section>;
}

function LineageDetail({ item }: { item: LineageRecord }) {
  const cassUnmatched = item.lineage.some((event) => event.step === "CASS" && (event.reason_code === "CASS_UNVERIFIED" || event.reason_code === "CASS_UNDELIVERABLE"));
  const cassReferenceId = item.run.reference_version_ids.CASS;
  const masked = item.values.address_1 === "[MASKED]";

  return <div style={detailStyle}>
    <div style={runSummary}>
      <div><strong>Run {item.run.run_id}</strong><div style={mutedStyle}>{item.run.partner_name || `Partner #${item.run.partner_id}`} · {item.run.raw_file_name} · received {item.run.received_date}</div></div>
      <div style={mutedStyle}>Ruleset v{item.run.ruleset_version_id} · {item.run.status}</div>
    </div>
    {cassUnmatched && <div style={diagnosisStyle}>
      <strong>Address needs verification</strong>
      <div>Postal reference {cassReferenceId ?? "unknown"} could not confirm this address. Review the original address and the reference coverage before mailing.</div>
      {masked && <div>Personal fields are masked for this role. Data Operations or Admin can inspect the unmasked record and compare it with the reference used by this run.</div>}
    </div>}
    <div style={valueGrid}>{Object.entries(item.values).map(([key, value]) => <div key={key}><span style={mutedStyle}>{key}</span><div>{value || "—"}</div></div>)}</div>
    <h3 style={subheadingStyle}>Processing history</h3>
    <div style={{ display: "grid", gap: 8 }}>{item.lineage.map((event) => <details key={event.id} open><summary style={summaryStyle}><strong>{event.step}</strong><span>{event.status}</span><span>{event.reason_code || "No reason code"}</span><span style={mutedStyle}>{event.created_at ? new Date(event.created_at).toLocaleString() : ""}</span></summary><div style={snapshotGrid}><Snapshot title="Before" value={event.before} /><Snapshot title="After" value={event.after} /></div></details>)}</div>
  </div>;
}
function Snapshot({ title, value }: { title: string; value: Record<string, unknown> }) { return <div><strong>{title}</strong><pre style={snapshotStyle}>{JSON.stringify(value, null, 2)}</pre></div>; }

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headerStyle: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 14px", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const badgeStyle: React.CSSProperties = { padding: "5px 9px", borderRadius: 12, background: "#E5EEE4", color: "#166534", fontSize: 11, fontWeight: 700 };
const searchGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10, alignItems: "end" };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12.5 };
const errorStyle: React.CSSProperties = { padding: 10, marginTop: 12, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", borderRadius: 5, fontSize: 12.5 };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600 };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B", verticalAlign: "top" };
const expandedCell: React.CSSProperties = { padding: "0 10px 14px", borderBottom: "1px solid #E2E8F0" };
const smallButton: React.CSSProperties = { padding: "5px 9px", border: "1px solid #C0E1D2", borderRadius: 4, background: "#E5EEE4", color: "#162623", fontSize: 11.5, fontWeight: 600, cursor: "pointer" };
const mutedStyle: React.CSSProperties = { marginTop: 3, color: "#64748B", fontSize: 11 };
const detailStyle: React.CSSProperties = { marginTop: 16, padding: 14, background: "#F8FBF7", border: "1px solid #D5DDD6", borderRadius: 6 };
const runSummary: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap", color: "#0F172A", fontSize: 12.5 };
const diagnosisStyle: React.CSSProperties = { display: "grid", gap: 6, marginTop: 14, padding: 12, background: "#FFF8E6", border: "1px solid #E7D7A8", borderRadius: 5, color: "#594716", fontSize: 12.5, lineHeight: 1.5 };
const valueGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(130px, 1fr))", gap: 10, marginTop: 14, padding: 10, background: "#FFFFFF", borderRadius: 5 };
const subheadingStyle: React.CSSProperties = { margin: "16px 0 8px", fontSize: 13, color: "#0F172A" };
const summaryStyle: React.CSSProperties = { display: "grid", gridTemplateColumns: "1.1fr 1fr 1.4fr 1.5fr", gap: 8, padding: "9px 10px", background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 5, cursor: "pointer", fontSize: 11.5, color: "#334155" };
const snapshotGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 10, padding: "8px 10px 10px" };
const snapshotStyle: React.CSSProperties = { margin: "5px 0 0", padding: 9, minHeight: 36, maxHeight: 180, overflow: "auto", background: "#FFFFFF", border: "1px solid #E2E8F0", borderRadius: 4, fontSize: 11, whiteSpace: "pre-wrap" };
