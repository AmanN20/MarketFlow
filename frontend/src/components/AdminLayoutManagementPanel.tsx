import { FormEvent, useEffect, useState } from "react";
import { CheckCircle2, FileCog, RefreshCw } from "lucide-react";
import PartnerFileUploadPanel from "./PartnerFileUploadPanel";

type Partner = { id: number; code: string; name: string; layout?: { version: number; file_format: string; column_map: Record<string, string> } | null };
type Layout = { id: number; partner_id: number; partner_code: string; partner_name: string; version: number; file_format: string; column_map: Record<string, string> };
type LayoutPreview = { partner_id: number | null; file_name: string; file_format: string; row_count: number; suggested_mapping: Record<string, string>; unmapped_columns: string[] };

export default function AdminLayoutManagementPanel({ onRunCreated }: { onRunCreated?: (runId: string) => void }) {
  const [partners, setPartners] = useState<Partner[]>([]);
  const [layouts, setLayouts] = useState<Layout[]>([]);
  const [partnerId, setPartnerId] = useState("");
  const [sourceLayoutId, setSourceLayoutId] = useState("");
  const [fileFormat, setFileFormat] = useState("CSV");
  const [mapping, setMapping] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [preview, setPreview] = useState<LayoutPreview | null>(null);

  const headers = () => ({ Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` });

  async function refresh() {
    setLoading(true);
    try {
      const [partnerResponse, layoutResponse] = await Promise.all([
        fetch("/api/v1/partners", { headers: headers() }),
        fetch("/api/v1/partners/layouts", { headers: headers() }),
      ]);
      if (!partnerResponse.ok || !layoutResponse.ok) throw new Error("Unable to load partner layouts.");
      const partnerData: Partner[] = await partnerResponse.json();
      setPartners(partnerData);
      setLayouts(await layoutResponse.json());
      if (!partnerId && partnerData.length) setPartnerId(String(partnerData[0].id));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to load partner layouts.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
    const handlePreview = (event: Event) => {
      const detail = (event as CustomEvent<LayoutPreview>).detail;
      setPreview(detail);
      setSourceLayoutId("");
      setFileFormat(detail.file_format);
      setMapping(JSON.stringify(detail.suggested_mapping, null, 2));
      if (detail.partner_id) setPartnerId(String(detail.partner_id));
    };
    window.addEventListener("marketflow:layout-preview", handlePreview);
    return () => window.removeEventListener("marketflow:layout-preview", handlePreview);
  }, []);

  function selectSource(value: string) {
    setSourceLayoutId(value);
    const source = layouts.find((layout) => String(layout.id) === value);
    if (source) setFileFormat(source.file_format);
  }

  async function save(event: FormEvent) {
    event.preventDefault();
    setError("");
    setMessage("");
    if (!partnerId) return setError("Select a partner first.");
    try {
      const customMap = sourceLayoutId ? {} : JSON.parse(mapping);
      const response = await fetch(`/api/v1/partners/${partnerId}/layout`, {
        method: "PUT",
        headers: { ...headers(), "Content-Type": "application/json" },
        body: JSON.stringify({ file_format: fileFormat, source_layout_id: sourceLayoutId ? Number(sourceLayoutId) : null, column_map_json: customMap }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Unable to save layout.");
      setMessage(`Layout v${data.version} is active for ${partners.find((partner) => String(partner.id) === partnerId)?.name || "this partner"}.`);
      setSourceLayoutId("");
      setMapping("");
      window.dispatchEvent(new CustomEvent("marketflow:layout-activated", { detail: { partnerId } }));
      await refresh();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Mapping must contain valid JSON.");
    }
  }

  const selectedPartner = partners.find((partner) => String(partner.id) === partnerId);

  return <div style={{ display: "grid", gap: 16 }}>
    <PartnerFileUploadPanel allowSuppressionSelection onRunCreated={onRunCreated} />
    <section id="layout-management" style={panelStyle}>
      <div style={sectionHeader}>
        <div><h2 style={h2Style}>Layout Management</h2><p style={descriptionStyle}>Create or reuse a partner file layout. Admin changes are activated immediately; Data Operations submissions still follow Admin approval.</p></div>
        <button type="button" onClick={() => void refresh()} style={iconButtonStyle} title="Refresh layouts"><RefreshCw size={16} /></button>
      </div>
      <form onSubmit={save} style={{ display: "grid", gap: 14, marginTop: 16 }}>
        {preview && <div style={previewStyle}><strong>Suggested layout from {preview.file_name}</strong><span>{preview.row_count.toLocaleString()} data rows detected. Review the mapping before activation.</span>{preview.unmapped_columns.length > 0 && <span>Additional unmapped columns: {preview.unmapped_columns.join(", ")}</span>}</div>}
        <div style={formGrid}>
          <label style={labelStyle}>Target partner<select value={partnerId} onChange={(event) => setPartnerId(event.target.value)} style={inputStyle} required><option value="">Select partner</option>{partners.map((partner) => <option key={partner.id} value={partner.id}>{partner.name} ({partner.code})</option>)}</select></label>
          <label style={labelStyle}>Reuse approved active layout<select value={sourceLayoutId} onChange={(event) => selectSource(event.target.value)} style={inputStyle}><option value="">Create from custom mapping</option>{layouts.map((layout) => <option key={layout.id} value={layout.id}>{layout.partner_code} — v{layout.version} ({layout.file_format})</option>)}</select></label>
          <label style={labelStyle}>File format<select value={fileFormat} onChange={(event) => setFileFormat(event.target.value)} disabled={Boolean(sourceLayoutId)} style={inputStyle}><option>CSV</option><option>XLSX</option><option>FIXED</option></select></label>
        </div>
        <label style={labelStyle}>Suggested source-to-standard mapping (JSON)<textarea value={mapping} onChange={(event) => setMapping(event.target.value)} disabled={Boolean(sourceLayoutId)} placeholder={'{\n  "SOURCE_COLUMN": "standard_field"\n}'} style={jsonInputStyle} /><span style={fieldHint}>This is a draft suggestion. It is not active until an Admin saves and activates it.</span></label>
        <div><button type="submit" style={primaryButtonStyle} disabled={loading}><CheckCircle2 size={14} /> Save and activate layout</button></div>
      </form>
      {selectedPartner?.layout && <div style={currentStyle}>Current active layout: v{selectedPartner.layout.version} ({selectedPartner.layout.file_format})</div>}
      {error && <div style={errorStyle}>{error}</div>}{message && <div style={messageStyle}>{message}</div>}
      {!partners.length && !loading && <div style={emptyStyle}>Create a partner first, then its layout can be configured here.</div>}
    </section>
    <section style={panelStyle}><h3 style={h3Style}>Approved layouts available for reuse</h3><table style={tableStyle}><thead><tr style={headerRow}><th style={thStyle}>Partner</th><th style={thStyle}>Version</th><th style={thStyle}>Format</th><th style={thStyle}>Mapping fields</th></tr></thead><tbody>{layouts.map((layout) => <tr key={layout.id} style={bodyRow}><td style={tdStyle}>{layout.partner_name} ({layout.partner_code})</td><td style={tdStyle}>v{layout.version}</td><td style={tdStyle}>{layout.file_format}</td><td style={tdStyle}>{Object.keys(layout.column_map || {}).length}</td></tr>)}{!layouts.length && <tr><td colSpan={4} style={emptyCell}>No approved active layouts yet.</td></tr>}</tbody></table></section>
  </div>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const sectionHeader: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const h2Style: React.CSSProperties = { margin: 0, fontSize: 17, color: "#0F172A" };
const h3Style: React.CSSProperties = { margin: 0, fontSize: 15, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 0", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const formGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { width: "100%", boxSizing: "border-box", padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, background: "#FFFFFF", color: "#0F172A", fontSize: 13 };
const jsonInputStyle: React.CSSProperties = { minHeight: 120, padding: 8, border: "1px solid #CBD5E1", borderRadius: 4, fontFamily: "monospace", fontSize: 11.5, resize: "vertical" };
const buttonBase = { display: "inline-flex", alignItems: "center", gap: 6, borderRadius: 5, padding: "7px 11px", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const primaryButtonStyle: React.CSSProperties = { ...buttonBase, border: "1px solid #162623", background: "#162623", color: "#F6F4E8" };
const iconButtonStyle: React.CSSProperties = { ...buttonBase, padding: 8, border: "1px solid #CBD5E1", background: "#FFFFFF", color: "#162623" };
const currentStyle: React.CSSProperties = { marginTop: 12, padding: 10, borderRadius: 5, background: "#E5EEE4", color: "#166534", fontSize: 12.5 };
const previewStyle: React.CSSProperties = { display: "grid", gap: 4, padding: 11, borderRadius: 5, background: "#EEF6F1", border: "1px solid #B9D9C5", color: "#28543B", fontSize: 12 };
const fieldHint: React.CSSProperties = { color: "#64748B", fontSize: 11, fontWeight: 400 };
const tableStyle: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const headerRow: React.CSSProperties = { background: "#E5EEE4", textAlign: "left" };
const bodyRow: React.CSSProperties = { borderTop: "1px solid #E2E8F0" };
const thStyle: React.CSSProperties = { padding: "9px 10px", color: "#334155", fontWeight: 600, whiteSpace: "nowrap" };
const tdStyle: React.CSSProperties = { padding: "9px 10px", color: "#1E293B", verticalAlign: "top" };
const emptyCell: React.CSSProperties = { padding: 20, textAlign: "center", color: "#64748B" };
const emptyStyle: React.CSSProperties = { padding: 12, color: "#64748B", background: "#F8FAFC", fontSize: 12.5 };
const errorStyle: React.CSSProperties = { padding: 10, borderRadius: 5, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", fontSize: 12.5 };
const messageStyle: React.CSSProperties = { padding: 10, background: "#DCFCE7", border: "1px solid #86EFAC", color: "#166534", borderRadius: 5, fontSize: 12.5 };
