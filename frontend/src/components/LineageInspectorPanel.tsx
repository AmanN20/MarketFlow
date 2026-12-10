import { FormEvent, Fragment, useState } from "react";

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
  const [recordId, setRecordId] = useState("");
  const [runId, setRunId] = useState("");
  const [fileName, setFileName] = useState("");
  const [partnerId, setPartnerId] = useState("");
  const [records, setRecords] = useState<LineageRecord[]>([]);
  const [selected, setSelected] = useState<LineageRecord | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function search(event: FormEvent) {
    event.preventDefault();
    const params = new URLSearchParams();
    if (recordId.trim()) params.set("record_id", recordId.trim());
    if (runId.trim()) params.set("run_id", runId.trim());
    if (fileName.trim()) params.set("file_name", fileName.trim());
    if (partnerId.trim()) params.set("partner_id", partnerId.trim());
    if (!params.toString()) { setError("Enter at least one search value."); return; }
    setLoading(true); setError(""); setSelected(null);
    try {
      const token = sessionStorage.getItem("mf_token") || "";
      const response = await fetch(`/api/v1/lineage?${params.toString()}`, { headers: { Authorization: `Bearer ${token}` } });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || "Unable to search lineage");
      setRecords(body.records || []);
      if (!body.records?.length) setError("No records matched the search.");
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Unable to search lineage"); }
    finally { setLoading(false); }
  }

  return <section style={panelStyle}>
    <div style={headerStyle}><div><h2 style={headingStyle}>Lineage Inspector</h2><p style={descriptionStyle}>Trace a record from raw input to its final mailed, rejected, suppressed, or selected outcome.</p></div><span style={badgeStyle}>Read-only</span></div>
    <form onSubmit={search} style={searchGrid}>
      <Field label="Record ID" value={recordId} onChange={setRecordId} placeholder="Exact record UUID" />
      <Field label="Run ID" value={runId} onChange={setRunId} placeholder="Historical pipeline run" />
      <Field label="File name" value={fileName} onChange={setFileName} placeholder="e.g. partner-file.csv" />
      <Field label="Partner ID" value={partnerId} onChange={setPartnerId} placeholder="e.g. 12" />
      <button type="submit" style={primaryButton} disabled={loading}>{loading ? "Searching..." : "Search lineage"}</button>
    </form>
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

function Field({ label, value, onChange, placeholder }: { label: string; value: string; onChange: (value: string) => void; placeholder: string }) {
  return <label style={labelStyle}>{label}<input value={value} onChange={(event) => onChange(event.target.value)} placeholder={placeholder} style={inputStyle} /></label>;
}

function LineageDetail({ item }: { item: LineageRecord }) {
  const cassUnmatched = item.lineage.some((event) => event.step === "CASS" && event.reason_code === "CASS_UNDELIVERABLE");
  const cassReferenceId = item.run.reference_version_ids.CASS;
  const masked = item.values.address_1 === "[MASKED]";

  return <div style={detailStyle}>
    <div style={runSummary}>
      <div><strong>Run {item.run.run_id}</strong><div style={mutedStyle}>{item.run.partner_name || `Partner #${item.run.partner_id}`} · {item.run.raw_file_name} · received {item.run.received_date}</div></div>
      <div style={mutedStyle}>Ruleset v{item.run.ruleset_version_id} · {item.run.status}</div>
    </div>
    {cassUnmatched && <div style={diagnosisStyle}>
      <strong>Why CASS failed</strong>
      <div>The normalized street, city, state, and five-digit ZIP had no exact match in simulated CASS reference ID {cassReferenceId ?? "unknown"}. This may be a gap in the reference data or a difference in the input address; this result cannot identify which field differs or establish that the address is invalid.</div>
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
const primaryButton: React.CSSProperties = { padding: "8px 11px", border: "1px solid #162623", borderRadius: 5, background: "#162623", color: "#F6F4E8", fontSize: 12, fontWeight: 600, cursor: "pointer" };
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
