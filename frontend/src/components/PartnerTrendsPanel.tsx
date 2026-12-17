import { useEffect, useMemo, useState } from "react";

type Metric = { error_rate_pct: number; tolerance_status: string; in_count: number; rejected_count: number; changed_count: number };
type Point = { run_id: string; received_date: string; created_at: string | null; status: string; overall_error_rate_pct: number; tolerance_breaches: string[]; metrics: Record<string, Metric> };
type PartnerTrend = { partner_id: number; partner_code: string; partner_name: string; points: Point[] };
type TrendResponse = { steps: string[]; partners: PartnerTrend[] };

export default function PartnerTrendsPanel() {
  const [data, setData] = useState<TrendResponse>({ steps: [], partners: [] });
  const [partnerId, setPartnerId] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [error, setError] = useState("");

  async function refresh() {
    if (dateFrom && dateTo && dateTo < dateFrom) {
      setError("To date cannot be earlier than From date.");
      return;
    }
    const params = new URLSearchParams();
    if (partnerId) params.set("partner_id", partnerId);
    if (dateFrom) params.set("date_from", dateFrom);
    if (dateTo) params.set("date_to", dateTo);
    const response = await fetch(`/api/v1/analytics/partner-trends?${params}`, { headers: { Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` } });
    if (!response.ok) { setError(await response.text()); return; }
    setError(""); setData(await response.json());
  }

  useEffect(() => {
    void refresh();
    const onFocus = () => { void refresh(); };
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  }, [partnerId, dateFrom, dateTo]);
  const partnerOptions = useMemo(() => data.partners.map((partner) => ({ id: partner.partner_id, label: `${partner.partner_name} (${partner.partner_code})` })), [data.partners]);

  return <section style={panelStyle}>
    <div style={headerStyle}><div><h2 style={headingStyle}>Partner Error-Rate Trends</h2><p style={descriptionStyle}>Compare configured pipeline quality metrics across historical runs. Partner isolation is enforced by the API.</p></div><button type="button" onClick={() => void refresh()} style={buttonStyle}>Refresh</button></div>
    <div style={filtersStyle}>
      <label style={labelStyle}>Partner<select value={partnerId} onChange={(event) => setPartnerId(event.target.value)} style={inputStyle}><option value="">All authorised partners</option>{partnerOptions.map((partner) => <option key={partner.id} value={partner.id}>{partner.label}</option>)}</select></label>
      <label style={labelStyle}>From<input type="date" value={dateFrom} onChange={(event) => {
        const nextFrom = event.target.value;
        setError("");
        setDateFrom(nextFrom);
        setDateTo((currentTo) => currentTo && nextFrom && currentTo < nextFrom ? nextFrom : currentTo);
      }} style={inputStyle} /></label>
      <label style={labelStyle}>To<input type="date" value={dateTo} min={dateFrom || undefined} onChange={(event) => {
        const nextTo = event.target.value;
        if (nextTo && dateFrom && nextTo < dateFrom) {
          setError("To date cannot be earlier than From date.");
          return;
        }
        setError("");
        setDateTo(nextTo);
      }} style={inputStyle} /></label>
    </div>
    {error && <div style={errorStyle}>{error}</div>}
    {data.partners.length === 0 && !error && <div style={emptyStyle}>No historical run metrics are available for the selected filters.</div>}
    <div style={{ display: "grid", gap: 16, marginTop: 16 }}>{data.partners.map((partner) => <PartnerTrendCard key={partner.partner_id} partner={partner} steps={data.steps} />)}</div>
  </section>;
}

function PartnerTrendCard({ partner, steps }: { partner: PartnerTrend; steps: string[] }) {
  const [selectedRun, setSelectedRun] = useState("");
  const selected = partner.points.find(point => point.run_id === selectedRun);
  return <div style={cardStyle}><div style={cardHeader}><div><strong>{partner.partner_name}</strong><code style={{ marginLeft: 8 }}>{partner.partner_code}</code></div><span style={mutedStyle}>{partner.points.length} run{partner.points.length === 1 ? "" : "s"}</span></div>
    <label style={{ ...labelStyle, maxWidth: 520, marginTop: 12 }}>Run<select value={selected?.run_id || ""} onChange={event => setSelectedRun(event.target.value)} style={inputStyle}><option value="">Select a run</option>{[...partner.points].sort((a, b) => (b.created_at || "").localeCompare(a.created_at || "") || b.run_id.localeCompare(a.run_id)).map(point => <option key={point.run_id} value={point.run_id}>{point.created_at ? `Created ${new Date(point.created_at).toLocaleString()} · ` : ""}Received {point.received_date} · {point.run_id.slice(0, 8)} · {point.status}</option>)}</select></label>
    <p style={{ ...descriptionStyle, marginTop: 10 }}>{selected ? "The highlighted point and percentage represent the selected run. A 0.00% marked ‘Not reached’ means the stage has no recorded result; gaps show missing results in earlier runs." : "Select a run to see its percentages on the graph."}</p>
    {selected && <div style={chartStyle} aria-label="Historical stage trends"><div style={chartHeading}><strong>Stage trends</strong><span>Selected: {selected.received_date} · {selected.run_id.slice(0, 8)}</span></div>{steps.map((step) => <TrendLine key={step} label={step} points={partner.points} selectedRun={selected.run_id} />)}</div>}
    <div style={{ overflowX: "auto", marginTop: 12 }}><table style={tableStyle}><thead><tr><th style={thStyle}>Date</th><th style={thStyle}>Run</th><th style={thStyle}>Overall max error</th><th style={thStyle}>Tolerance</th><th style={thStyle}>Status</th></tr></thead><tbody>{partner.points.map((point) => <tr key={point.run_id}><td style={tdStyle}>{point.received_date}</td><td style={tdStyle}><code>{point.run_id.slice(0, 8)}</code></td><td style={tdStyle}>{point.overall_error_rate_pct.toFixed(2)}%</td><td style={tdStyle}>{point.tolerance_breaches.length ? point.tolerance_breaches.join(", ") : "OK"}</td><td style={tdStyle}>{point.status}</td></tr>)}</tbody></table></div>
  </div>;
}

function TrendLine({ label, points, selectedRun }: { label: string; points: Point[]; selectedRun: string }) {
  const width = 600; const height = 64; const padding = 10;
  const max = Math.max(10, ...points.map(point => point.metrics[label]?.error_rate_pct ?? 0));
  const coords = points.map((point, index) => {
    const metric = point.metrics[label];
    if (!metric) return null;
    const x = points.length === 1 ? width / 2 : padding + index * (width - 2 * padding) / (points.length - 1);
    const y = height - padding - (metric.error_rate_pct / max) * (height - 2 * padding);
    return { x, y, metric, point };
  });
  const metric = points.find(point => point.run_id === selectedRun)?.metrics[label];
  return <div style={trendRow}><div style={trendLabel}>{label.replace(/_/g, " ")}</div><div style={graphTrack} role="img" aria-label={`${label} historical error rates`}><svg viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="none" style={svgStyle} aria-hidden="true">{coords.map((coord, index) => {
    if (!coord) return null;
    const previous = coords[index - 1];
    return previous ? <line key={coord.point.run_id} x1={previous.x} y1={previous.y} x2={coord.x} y2={coord.y} stroke="#236B55" strokeWidth="2" vectorEffect="non-scaling-stroke" /> : null;
  })}</svg>{coords.map(coord => coord && <span key={coord.point.run_id} title={`${coord.point.received_date} · ${coord.metric.error_rate_pct.toFixed(2)}% · ${coord.point.run_id}`} style={{ position: "absolute", left: `${coord.x / width * 100}%`, top: `${coord.y / height * 100}%`, transform: "translate(-50%, -50%)", width: coord.point.run_id === selectedRun ? 9 : 5, height: coord.point.run_id === selectedRun ? 9 : 5, borderRadius: "50%", background: coord.metric.tolerance_status === "STOP" ? "#B42318" : "#236B55", border: coord.point.run_id === selectedRun ? "1px solid #102A22" : "none", boxSizing: "border-box" }} />)}</div><span style={rateLabel}>{metric ? `${metric.error_rate_pct.toFixed(2)}%` : <>0.00%<small style={{ display: "block", color: "#64748B", fontSize: 10, fontWeight: 400 }}>Not reached</small></>}</span></div>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const cardStyle: React.CSSProperties = { border: "1px solid #D5DDD6", borderRadius: 7, padding: 14, background: "#FBFCF8" };
const headerStyle: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const cardHeader: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center", marginBottom: 8 };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 17, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 0", color: "#475569", fontSize: 13 };
const filtersStyle: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 10, marginTop: 16 };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { border: "1px solid #B8C6BD", borderRadius: 5, padding: "8px 9px", color: "#0F172A", background: "#FFFFFF" };
const buttonStyle: React.CSSProperties = { border: "1px solid #162623", background: "#162623", color: "#F6F4E8", borderRadius: 5, padding: "7px 11px", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const chartStyle: React.CSSProperties = { marginTop: 12, padding: "10px 14px", border: "1px solid #D5DDD6", borderRadius: 8, background: "#FFFFFF" };
const chartHeading: React.CSSProperties = { display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, marginBottom: 12, color: "#475569", fontSize: 12 };
const trendRow: React.CSSProperties = { display: "grid", gridTemplateColumns: "minmax(90px, 140px) minmax(0, 1fr) 76px", alignItems: "center", gap: 12, padding: "5px 0" };
const trendLabel: React.CSSProperties = { fontSize: 11, color: "#334155", fontWeight: 700, overflowWrap: "anywhere" };
const graphTrack: React.CSSProperties = { position: "relative", minWidth: 0, height: 52, background: "#F1F6F0", borderRadius: 5 };
const svgStyle: React.CSSProperties = { display: "block", width: "100%", height: "100%" };
const rateLabel: React.CSSProperties = { textAlign: "right", color: "#14543F", fontSize: 14, fontWeight: 700, whiteSpace: "nowrap" };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12 };
const thStyle: React.CSSProperties = { padding: "8px 10px", textAlign: "left", background: "#E5EEE4", color: "#334155" };
const tdStyle: React.CSSProperties = { padding: "8px 10px", borderTop: "1px solid #E2E8F0", color: "#1E293B" };
const mutedStyle: React.CSSProperties = { color: "#64748B", fontSize: 12 };
const emptyStyle: React.CSSProperties = { marginTop: 16, padding: 16, color: "#64748B", background: "#F8FAFC", borderRadius: 5 };
const errorStyle: React.CSSProperties = { marginTop: 12, color: "#991B1B", background: "#FEE2E2", padding: 10, borderRadius: 5, fontSize: 12 };
