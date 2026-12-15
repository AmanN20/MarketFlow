export type ThresholdRule = { step_name: string; metric_name: string; warn_threshold_pct: number; stop_threshold_pct: number; partner_id?: number | null };

const steps = ["VALIDATION", "CASS", "DEDUPLICATION", "SUPPRESSION"];
const input: React.CSSProperties = { width: "100%", boxSizing: "border-box", padding: "7px 8px", border: "1px solid #CBD5E1", borderRadius: 4, background: "#FFFFFF" };
const button: React.CSSProperties = { border: "1px solid #C0D2C5", borderRadius: 4, padding: "6px 9px", background: "#E5EEE4", color: "#162623", cursor: "pointer", fontSize: 12 };
const label: React.CSSProperties = { display: "grid", gap: 4, color: "#334155", fontSize: 11, fontWeight: 600 };

export default function ThresholdRulesFields({ value, onChange, minAge, maxAge, onAgeChange }: { value: ThresholdRule[]; onChange: (rules: ThresholdRule[]) => void; minAge: string; maxAge: string; onAgeChange: (field: "min_age" | "max_age", value: string) => void }) {
  const add = () => {
    const nextStep = steps.find((step) => !value.some((rule) => rule.step_name === step));
    if (nextStep) onChange([...value, { step_name: nextStep, metric_name: "reject_rate", warn_threshold_pct: 5, stop_threshold_pct: 10 }]);
  };
  return <section style={{ border: "1px solid #D5DDD6", borderRadius: 6, padding: 14, marginTop: 14, background: "#FBFCFA" }}>
    <h4 style={{ margin: "0 0 5px" }}>Threshold rules</h4>
    <p style={{ color: "#64748B", fontSize: 12, margin: "6px 0 12px" }}>Set warning and stop limits for rejected records at each pipeline check. A stop limit pauses a run for review.</p>
    <div style={{ display: "grid", gridTemplateColumns: "repeat(2,minmax(120px,1fr))", gap: 8, maxWidth: 420, marginBottom: 12 }}>
      <label style={label}>Minimum age<input aria-label="Minimum age" type="number" min="0" max="130" value={minAge} onChange={event=>onAgeChange("min_age",event.target.value)} style={input}/></label>
      <label style={label}>Maximum age<input aria-label="Maximum age" type="number" min="0" max="130" value={maxAge} onChange={event=>onAgeChange("max_age",event.target.value)} style={input}/></label>
    </div>
    {value.map((rule, index) => <div key={`${rule.step_name}-${index}`} style={{ display: "grid", gridTemplateColumns: "minmax(130px,1.2fr) repeat(2,minmax(90px,.7fr)) auto", gap: 8, alignItems: "end", padding: "8px 0", borderTop: "1px solid #E2E8F0" }}>
      <label style={label}>Pipeline step<select value={rule.step_name} onChange={(event) => onChange(value.map((item, i) => i === index ? { ...item, step_name: event.target.value } : item))} style={input}>{steps.map((step) => <option key={step}>{step}</option>)}</select></label>
      <label style={label}>Warn %<input type="number" min="0" max="100" step="0.1" value={rule.warn_threshold_pct} onChange={(event) => onChange(value.map((item, i) => i === index ? { ...item, warn_threshold_pct: Number(event.target.value) } : item))} style={input} /></label>
      <label style={label}>Stop %<input type="number" min="0" max="100" step="0.1" value={rule.stop_threshold_pct} onChange={(event) => onChange(value.map((item, i) => i === index ? { ...item, stop_threshold_pct: Number(event.target.value) } : item))} style={input} /></label>
      <button type="button" style={button} onClick={() => onChange(value.filter((_, i) => i !== index))}>Remove</button>
    </div>)}
    <button type="button" style={{ ...button, marginTop: 10 }} onClick={add} disabled={!steps.some((step) => !value.some((rule) => rule.step_name === step && rule.metric_name === "reject_rate"))}>Add threshold</button>
  </section>;
}
