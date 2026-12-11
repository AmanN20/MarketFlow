import { useEffect, useState } from "react";

type ReferenceVersion = {
  id: number;
  ref_type: string;
  product_code: string | null;
  version_number: number;
  original_file_name: string | null;
  record_count: number;
  status: string;
};

const SOURCES = [
  { type: "DECEASED", title: "Deceased records", file: "acxiom_synthetic_deceased.csv" },
  { type: "DO_NOT_MAIL", title: "Do-not-mail records", file: "acxiom_synthetic_do_not_mail.csv" },
];

export default function SyntheticSuppressionSourcePanel() {
  const [versions, setVersions] = useState<ReferenceVersion[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const headers = () => ({ Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` });

  async function refresh() {
    try {
      const response = await fetch("/api/v1/reference-data", { headers: headers() });
      if (!response.ok) throw new Error("Could not load reference sources.");
      setVersions(await response.json());
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not load reference sources."); }
  }

  useEffect(() => { void refresh(); }, []);

  async function activate(item: ReferenceVersion) {
    setBusy(true); setError(""); setMessage("");
    try {
      const response = await fetch(`/api/v1/reference-data/${item.id}/publish`, { method: "POST", headers: headers() });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || "Could not activate the synthetic dataset.");
      setMessage(`${item.ref_type === "DECEASED" ? "Deceased" : "Do-not-mail"} synthetic version ${item.version_number} is active for future runs.`);
      await refresh();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not activate the synthetic dataset."); }
    finally { setBusy(false); }
  }

  return <section style={panel}>
    <h2 style={{ margin: 0, fontSize: 16 }}>Suppression data sources</h2>
    <p style={hint}>New runs compare partner records with every applicable approved list. Synthetic Acxiom-style CSVs are versioned source files; their matchable rows are in PostgreSQL.</p>
    {error && <p role="alert" style={errorStyle}>{error}</p>}{message && <p role="status" style={successStyle}>{message}</p>}
    <div style={grid}>{SOURCES.map((source) => {
      const current = versions.filter((version) => version.ref_type === source.type && !version.product_code && version.status === "PUBLISHED");
      const synthetic = versions.filter((version) => version.ref_type === source.type && !version.product_code).find((version) => version.original_file_name === source.file);
      return <div key={source.type} style={card}>
        <strong>{source.title}</strong>
        <p style={hint}>Active global lists: {current.length} · {current.reduce((total, item) => total + item.record_count, 0)} rows</p>
        {synthetic?.status === "VALIDATED" && <button type="button" disabled={busy} onClick={() => void activate(synthetic)} style={button}>Activate synthetic data (v{synthetic.version_number})</button>}
        {synthetic?.status === "PUBLISHED" && <span style={active}>Synthetic data active</span>}
        {!synthetic && <span style={hint}>Synthetic source will be available after database initialization.</span>}
      </div>;
    })}</div>
  </section>;
}

const panel: React.CSSProperties = { background: "#fff", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20 };
const hint: React.CSSProperties = { color: "#475569", fontSize: 12.5, lineHeight: 1.45 };
const grid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 12, marginTop: 14 };
const card: React.CSSProperties = { border: "1px solid #D5DDD6", borderRadius: 6, padding: 14, background: "#FBFCFA" };
const button: React.CSSProperties = { padding: "8px 11px", border: 0, borderRadius: 5, background: "#162623", color: "#fff", cursor: "pointer" };
const active: React.CSSProperties = { color: "#166534", background: "#DCFCE7", borderRadius: 5, padding: "6px 8px", fontSize: 12 };
const errorStyle: React.CSSProperties = { color: "#991B1B", background: "#FEE2E2", padding: 10, borderRadius: 5 };
const successStyle: React.CSSProperties = { color: "#166534", background: "#DCFCE7", padding: 10, borderRadius: 5 };
