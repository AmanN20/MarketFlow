import { useEffect, useState } from "react";
import RulesetFields from "./RulesetFields";

type RuleSection = Record<string, unknown>;
type DraftRules = { validation: RuleSection; hygiene: RuleSection; matchKey: RuleSection; scoring: RuleSection };
type Tolerance = { step_name: string; metric_name: string; warn_threshold_pct: number | ""; stop_threshold_pct: number | "" };
const toleranceSteps = ["VALIDATION", "CASS", "DEDUPLICATION", "SUPPRESSION"];

type SandboxRun = {
  run_id: string;
  partner_id: number;
  campaign_id: number;
  status: string;
  created_at: string;
  raw_file_name: string;
  raw_input_available: boolean;
};

type Counts = Record<string, number>;

const emptyCounts: Counts = {
  total_records: 0,
  valid_records: 0,
  rejected_records: 0,
  duplicate_records: 0,
  suppressed_records: 0,
  selected_records: 0,
};

const labels: Record<string, string> = {
  total_records: "Total records",
  valid_records: "Valid records",
  rejected_records: "Rejected records",
  duplicate_records: "Duplicate records",
  suppressed_records: "Suppressed records",
  selected_records: "Selected records",
};

function token() {
  return sessionStorage.getItem("mf_token") || "";
}

function requestHeaders() {
  const accessToken = token();
  return accessToken
    ? { Authorization: `Bearer ${accessToken}`, "Content-Type": "application/json" }
    : null;
}

export default function RulesSandboxPanel() {
  const [runs, setRuns] = useState<SandboxRun[]>([]);
  const [runId, setRunId] = useState("");
  const [details, setDetails] = useState<any>(null);
  const [draft, setDraft] = useState<DraftRules>({ validation: {}, hygiene: {}, matchKey: {}, scoring: {} });
  const [tolerances, setTolerances] = useState<Tolerance[]>([]);
  const [newStep, setNewStep] = useState("VALIDATION");
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [loadingDetails, setLoadingDetails] = useState(false);

  useEffect(() => {
    const headers = requestHeaders();
    if (!headers) {
      setError("Your sign-in session is missing. Sign out and sign in again to load historical runs.");
      return;
    }
    fetch("/api/v1/sandbox/runs", { headers })
      .then(async (response) => {
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.detail || `Unable to load historical runs (HTTP ${response.status}).`);
        return data;
      })
      .then(setRuns)
      .catch((reason) => setError(reason instanceof Error ? reason.message : "Unable to load historical runs."));
  }, []);

  async function selectRun(value: string) {
    setRunId(value);
    setResult(null);
    setDetails(null);
    setError("");
    if (!value) return;
    const headers = requestHeaders();
    if (!headers) {
      setError("Your sign-in session is missing. Sign out and sign in again, then reselect the run.");
      return;
    }
    setLoadingDetails(true);
    try {
      const response = await fetch(`/api/v1/sandbox/runs/${encodeURIComponent(value)}`, { headers });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(data.detail || `Unable to load the historical run (HTTP ${response.status}).`);
      }
      if (!data || data.run_id !== value) {
        throw new Error("The server returned details for a different run. Refresh the run list and try again.");
      }
      setDetails(data);
      const rules = data.ruleset || {};
      setDraft({ validation: structuredClone(rules.validation_rules || {}), hygiene: structuredClone(rules.hygiene_rules || {}), matchKey: structuredClone(rules.match_key_config || {}), scoring: structuredClone(rules.scoring_config || {}) });
      setTolerances(data.tolerances || []);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to load the selected run.");
    } finally {
      setLoadingDetails(false);
    }
  }

  function editTolerance(index: number, key: string, value: string) {
    setTolerances((current) => current.map((row, rowIndex) => rowIndex === index ? { ...row, [key]: value === "" ? "" : Number(value) } : row));
  }

  function addTolerance() {
    if (tolerances.some((row) => row.step_name === newStep && row.metric_name === "REJECT_RATE")) return;
    setTolerances((current) => [...current, { step_name: newStep, metric_name: "REJECT_RATE", warn_threshold_pct: "", stop_threshold_pct: "" }]);
  }

  async function simulate() {
    if (!runId) return;
    setBusy(true); setError(""); setResult(null);
    try {
      const headers = requestHeaders();
      if (!headers) throw new Error("Your sign-in session is missing. Sign out and sign in again before running the sandbox.");
      if (tolerances.some((row) => row.warn_threshold_pct === "" || row.stop_threshold_pct === "")) throw new Error("Enter warning and stop percentages for every draft threshold.");
      if (tolerances.some((row) => Number(row.stop_threshold_pct) < Number(row.warn_threshold_pct))) throw new Error("Each stop threshold must be at least its warning threshold.");
      const response = await fetch("/api/v1/sandbox/simulate", { method: "POST", headers, body: JSON.stringify({ run_id: runId, validation_rules: draft.validation, hygiene_rules: draft.hygiene, match_key_config: draft.matchKey, scoring_config: draft.scoring, tolerances }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Sandbox simulation failed");
      setResult(data);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Sandbox simulation failed.");
    } finally { setBusy(false); }
  }

  return (
    <section style={panelStyle}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" }}>
        <div>
          <h2 style={headingStyle}>Rules Sandbox</h2>
          <p style={subStyle}>Test draft rules and tolerances against an immutable historical run before approval.</p>
        </div>
        <span style={safeStyle}>Production data unchanged</span>
      </div>

      <label style={labelStyle}>Historical pipeline run</label>
      <select value={runId} onChange={(event) => selectRun(event.target.value)} style={inputStyle}>
        <option value="">Select a run ID</option>
        {runs.map((run) => <option key={run.run_id} value={run.run_id}>{run.run_id} — {run.raw_file_name} ({run.status})</option>)}
      </select>
      {runs.length === 0 && <p style={subStyle}>No historical runs with stored inputs are available yet.</p>}
      {loadingDetails && <p role="status" style={subStyle}>Loading rules and run details…</p>}
      {error && <p role="alert" style={errorStyle}>{error}</p>}
      {details && <div style={runSummaryStyle}>
        <strong>Selected run:</strong> {details.raw_file_name} · {details.status}<br />
        {details.original?.total_records ?? 0} records · {details.original?.valid_records ?? 0} valid · {details.original?.rejected_records ?? 0} rejected · {details.original?.selected_records ?? 0} selected
      </div>}
      {details && <p style={subStyle}>Pinned production context: ruleset v{details.ruleset?.version_number ?? "—"}; reference versions {details.reference_versions?.map((item: any) => `${item.type} v${item.version}`).join(", ") || "none recorded"}.</p>}

      {details && <>
        <h3 style={sectionHeading}>Draft business rules</h3>
        <p style={subStyle}>Change the controls below to test a proposal. Changes here never publish a ruleset.</p>
        <RulesetFields form={draft} onChange={(change) => setDraft((current) => ({ ...current, ...change }))} />
        <h3 style={sectionHeading}>Draft tolerance thresholds</h3>
        {tolerances.length === 0 && <p style={subStyle}>This historical run has no applicable tolerance thresholds. Add thresholds below to test a proposal; the original run had no configured tolerance gate.</p>}
        <div style={{ overflowX: "auto" }}><table style={tableStyle}><thead><tr><th style={cellStyle}>Step</th><th style={cellStyle}>Metric</th><th style={cellStyle}>Warn %</th><th style={cellStyle}>Stop %</th></tr></thead><tbody>
          {tolerances.map((row, index) => <tr key={`${row.step_name}-${row.metric_name}`}><td style={cellStyle}>{row.step_name}</td><td style={cellStyle}>{row.metric_name}</td><td style={cellStyle}><input aria-label={`${row.step_name} warning threshold`} type="number" min="0" max="100" value={row.warn_threshold_pct} onChange={(event) => editTolerance(index, "warn_threshold_pct", event.target.value)} style={smallInputStyle} /></td><td style={cellStyle}><input aria-label={`${row.step_name} stop threshold`} type="number" min="0" max="100" value={row.stop_threshold_pct} onChange={(event) => editTolerance(index, "stop_threshold_pct", event.target.value)} style={smallInputStyle} /></td><td style={cellStyle}><button type="button" onClick={() => setTolerances((current) => current.filter((_, i) => i !== index))} style={secondaryButton}>Remove</button></td></tr>)}
        </tbody></table></div>
        <div style={addRowStyle}><label style={labelStyle}>Pipeline step<select value={newStep} onChange={(event) => setNewStep(event.target.value)} style={inputStyle}>{toleranceSteps.map((step) => <option key={step} value={step}>{step}</option>)}</select></label><button type="button" onClick={addTolerance} style={secondaryButton}>Add threshold</button></div>
        <button type="button" onClick={simulate} disabled={busy} style={buttonStyle}>{busy ? "Simulating…" : "Run sandbox simulation"}</button>
      </>}
      {result && <Comparison result={result} />}
    </section>
  );
}

function Comparison({ result }: { result: any }) {
  return <div style={{ marginTop: 22 }}><h3 style={sectionHeading}>Original vs simulated results</h3><div style={{ overflowX: "auto" }}><table style={tableStyle}><thead><tr><th style={cellStyle}>Metric</th><th style={cellStyle}>Original</th><th style={cellStyle}>Simulated</th><th style={cellStyle}>Difference</th></tr></thead><tbody>{Object.keys(emptyCounts).map((key) => <tr key={key}><td style={cellStyle}>{labels[key]}</td><td style={cellStyle}>{result.original[key]}</td><td style={cellStyle}>{result.simulated[key]}</td><td style={cellStyle}>{result.differences[key] > 0 ? "+" : ""}{result.differences[key]}</td></tr>)}</tbody></table></div>
    {result.tolerance_results?.length > 0 && <><h3 style={sectionHeading}>Draft tolerance results</h3><div style={{ overflowX: "auto" }}><table style={tableStyle}><thead><tr><th style={cellStyle}>Step</th><th style={cellStyle}>Rejected %</th><th style={cellStyle}>Warn %</th><th style={cellStyle}>Stop %</th><th style={cellStyle}>Result</th></tr></thead><tbody>{result.tolerance_results.map((item: any) => <tr key={`${item.step_name}-${item.metric_name}`}><td style={cellStyle}>{item.step_name}</td><td style={cellStyle}>{item.observed_pct}%</td><td style={cellStyle}>{item.warn_threshold_pct}%</td><td style={cellStyle}>{item.stop_threshold_pct}%</td><td style={cellStyle}>{item.status}</td></tr>)}</tbody></table></div></>}
    <p style={subStyle}>Simulation #{result.simulation_id} was saved separately from the production run. It does not publish or activate any configuration.</p></div>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const sectionHeading: React.CSSProperties = { margin: "20px 0 10px", fontSize: 14, color: "#0F172A" };
const subStyle: React.CSSProperties = { margin: "6px 0 14px", fontSize: 13, color: "#475569", lineHeight: 1.5 };
const labelStyle: React.CSSProperties = { display: "grid", gap: 6, fontSize: 12, color: "#334155", fontWeight: 600 };
const inputStyle: React.CSSProperties = { width: "100%", boxSizing: "border-box", margin: "6px 0 14px", padding: "9px 10px", border: "1px solid #A8B7AE", borderRadius: 5, background: "#FFFFFF" };
const addRowStyle: React.CSSProperties = { display: "flex", gap: 10, alignItems: "end", marginTop: 12, flexWrap: "wrap" };
const secondaryButton: React.CSSProperties = { padding: "7px 10px", border: "1px solid #C0E1D2", background: "#E5EEE4", color: "#162623", borderRadius: 5, cursor: "pointer" };
const buttonStyle: React.CSSProperties = { marginTop: 16, padding: "10px 14px", border: 0, borderRadius: 5, background: "#162623", color: "#F6F4E8", fontWeight: 700, cursor: "pointer" };
const safeStyle: React.CSSProperties = { alignSelf: "flex-start", padding: "7px 10px", borderRadius: 5, background: "#E5F7E9", color: "#137333", fontSize: 12, fontWeight: 700 };
const errorStyle: React.CSSProperties = { color: "#A33A3A", background: "#FFF1F1", padding: 10, borderRadius: 5, fontSize: 13 };
const runSummaryStyle: React.CSSProperties = { margin: "2px 0 12px", padding: 10, border: "1px solid #C0E1D2", borderRadius: 5, background: "#F2F8F2", color: "#334155", fontSize: 12.5, lineHeight: 1.6 };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const cellStyle: React.CSSProperties = { padding: "9px 8px", textAlign: "left", borderBottom: "1px solid #D5DDD6" };
const smallInputStyle: React.CSSProperties = { width: 80, padding: 6, border: "1px solid #A8B7AE", borderRadius: 4 };
