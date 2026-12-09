import { useEffect, useMemo, useState } from "react";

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

function pretty(value: unknown) {
  return JSON.stringify(value || {}, null, 2);
}

export default function RulesSandboxPanel() {
  const [runs, setRuns] = useState<SandboxRun[]>([]);
  const [runId, setRunId] = useState("");
  const [details, setDetails] = useState<any>(null);
  const [draft, setDraft] = useState({ validation_rules: "{}", hygiene_rules: "{}", match_key_config: "{}", scoring_config: "{}" });
  const [tolerances, setTolerances] = useState<any[]>([]);
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const headers = useMemo(() => ({ Authorization: `Bearer ${token()}`, "Content-Type": "application/json" }), []);

  useEffect(() => {
    fetch("/api/v1/sandbox/runs", { headers })
      .then((response) => response.ok ? response.json() : Promise.reject(new Error("Unable to load historical runs")))
      .then(setRuns)
      .catch((reason) => setError(reason.message));
  }, [headers]);

  async function selectRun(value: string) {
    setRunId(value);
    setResult(null);
    if (!value) return;
    setError("");
    const response = await fetch(`/api/v1/sandbox/runs/${value}`, { headers });
    const data = await response.json();
    if (!response.ok) { setError(data.detail || "Unable to load the historical run"); return; }
    setDetails(data);
    const rules = data.ruleset || {};
    setDraft({ validation_rules: pretty(rules.validation_rules), hygiene_rules: pretty(rules.hygiene_rules), match_key_config: pretty(rules.match_key_config), scoring_config: pretty(rules.scoring_config) });
    setTolerances(data.tolerances || []);
  }

  function editDraft(key: keyof typeof draft, value: string) {
    setDraft((current) => ({ ...current, [key]: value }));
  }

  function editTolerance(index: number, key: string, value: string) {
    setTolerances((current) => current.map((row, rowIndex) => rowIndex === index ? { ...row, [key]: Number(value) } : row));
  }

  async function simulate() {
    if (!runId) return;
    setBusy(true); setError(""); setResult(null);
    try {
      const configuration = Object.fromEntries(Object.entries(draft).map(([key, value]) => [key, JSON.parse(value)]));
      const response = await fetch("/api/v1/sandbox/simulate", { method: "POST", headers, body: JSON.stringify({ run_id: runId, ...configuration, tolerances }) });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Sandbox simulation failed");
      setResult(data);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Draft configuration must contain valid JSON");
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
      {details && <p style={subStyle}>Pinned production context: ruleset v{details.ruleset?.version_number ?? "—"}; reference versions {details.reference_versions?.map((item: any) => `${item.type} v${item.version}`).join(", ") || "none recorded"}.</p>}

      {details && <>
        <div style={gridStyle}>
          {(["validation_rules", "hygiene_rules", "match_key_config", "scoring_config"] as const).map((key) => (
            <label key={key} style={labelStyle}>{key.replace(/_/g, " ")}
              <textarea value={draft[key]} onChange={(event) => editDraft(key, event.target.value)} style={textAreaStyle} />
            </label>
          ))}
        </div>
        <h3 style={sectionHeading}>Draft tolerance values</h3>
        <div style={{ overflowX: "auto" }}><table style={tableStyle}><thead><tr><th style={cellStyle}>Step</th><th style={cellStyle}>Metric</th><th style={cellStyle}>Warn %</th><th style={cellStyle}>Stop %</th></tr></thead><tbody>
          {tolerances.map((row, index) => <tr key={`${row.step_name}-${row.metric_name}`}><td style={cellStyle}>{row.step_name}</td><td style={cellStyle}>{row.metric_name}</td><td style={cellStyle}><input type="number" min="0" max="100" value={row.warn_threshold_pct} onChange={(event) => editTolerance(index, "warn_threshold_pct", event.target.value)} style={smallInputStyle} /></td><td style={cellStyle}><input type="number" min="0" max="100" value={row.stop_threshold_pct} onChange={(event) => editTolerance(index, "stop_threshold_pct", event.target.value)} style={smallInputStyle} /></td></tr>)}
        </tbody></table></div>
        <button type="button" onClick={simulate} disabled={busy} style={buttonStyle}>{busy ? "Simulating…" : "Run sandbox simulation"}</button>
      </>}
      {error && <p style={errorStyle}>{error}</p>}
      {result && <Comparison result={result} />}
    </section>
  );
}

function Comparison({ result }: { result: any }) {
  return <div style={{ marginTop: 22 }}><h3 style={sectionHeading}>Original vs simulated results</h3><div style={{ overflowX: "auto" }}><table style={tableStyle}><thead><tr><th style={cellStyle}>Metric</th><th style={cellStyle}>Original</th><th style={cellStyle}>Simulated</th><th style={cellStyle}>Difference</th></tr></thead><tbody>{Object.keys(emptyCounts).map((key) => <tr key={key}><td style={cellStyle}>{labels[key]}</td><td style={cellStyle}>{result.original[key]}</td><td style={cellStyle}>{result.simulated[key]}</td><td style={cellStyle}>{result.differences[key] > 0 ? "+" : ""}{result.differences[key]}</td></tr>)}</tbody></table></div><p style={subStyle}>Simulation #{result.simulation_id} was saved separately from the production run. It does not publish or activate any configuration.</p></div>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 16, color: "#0F172A" };
const sectionHeading: React.CSSProperties = { margin: "20px 0 10px", fontSize: 14, color: "#0F172A" };
const subStyle: React.CSSProperties = { margin: "6px 0 14px", fontSize: 13, color: "#475569", lineHeight: 1.5 };
const labelStyle: React.CSSProperties = { display: "grid", gap: 6, fontSize: 12, color: "#334155", fontWeight: 600 };
const inputStyle: React.CSSProperties = { width: "100%", boxSizing: "border-box", margin: "6px 0 14px", padding: "9px 10px", border: "1px solid #A8B7AE", borderRadius: 5, background: "#FFFFFF" };
const textAreaStyle: React.CSSProperties = { minHeight: 150, resize: "vertical", padding: 9, border: "1px solid #A8B7AE", borderRadius: 5, fontFamily: "monospace", fontSize: 12, fontWeight: 400 };
const gridStyle: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 14 };
const buttonStyle: React.CSSProperties = { marginTop: 16, padding: "10px 14px", border: 0, borderRadius: 5, background: "#162623", color: "#F6F4E8", fontWeight: 700, cursor: "pointer" };
const safeStyle: React.CSSProperties = { alignSelf: "flex-start", padding: "7px 10px", borderRadius: 5, background: "#E5F7E9", color: "#137333", fontSize: 12, fontWeight: 700 };
const errorStyle: React.CSSProperties = { color: "#A33A3A", background: "#FFF1F1", padding: 10, borderRadius: 5, fontSize: 13 };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const cellStyle: React.CSSProperties = { padding: "9px 8px", textAlign: "left", borderBottom: "1px solid #D5DDD6" };
const smallInputStyle: React.CSSProperties = { width: 80, padding: 6, border: "1px solid #A8B7AE", borderRadius: 4 };
