import { FormEvent, useEffect, useState } from "react";
import { Upload } from "lucide-react";

type Campaign = { id: number; name: string; product_code: string };
type Partner = { id: number; code: string; name: string; campaigns: Campaign[] };
type LayoutPreview = { partner_id: number | null; file_name: string; row_count: number; suggested_mapping: Record<string, string>; unmapped_columns: string[]; active_layout_matches: boolean; active_layout_version: number | null };

export default function PartnerFileUploadPanel() {
  const [partners, setPartners] = useState<Partner[]>([]);
  const [partnerId, setPartnerId] = useState("");
  const [campaignId, setCampaignId] = useState("");
  const [receivedDate, setReceivedDate] = useState(new Date().toISOString().slice(0, 10));
  const [file, setFile] = useState<File | null>(null);
  const [run, setRun] = useState<any>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [layoutPreview, setLayoutPreview] = useState<LayoutPreview | null>(null);
  const [layoutReady, setLayoutReady] = useState(false);

  useEffect(() => {
    const token = sessionStorage.getItem("mf_token") || "";
    fetch("/api/v1/partners", { headers: { Authorization: `Bearer ${token}` } })
      .then((response) => response.ok ? response.json() : Promise.reject(new Error("Unable to load partners")))
      .then((data: Partner[]) => {
        setPartners(data);
        if (data.length) {
          setPartnerId(String(data[0].id));
          if (data[0].campaigns.length) setCampaignId(String(data[0].campaigns[0].id));
        }
      })
      .catch((reason) => setError(reason.message));
  }, []);

  useEffect(() => {
    const handlePreview = (event: Event) => {
      const detail = (event as CustomEvent<LayoutPreview>).detail;
      setLayoutPreview(detail);
      setLayoutReady(detail.active_layout_matches);
    };
    const handleActivated = (event: Event) => {
      const detail = (event as CustomEvent<{ partnerId: string }>).detail;
      if (detail.partnerId === partnerId) setLayoutReady(true);
    };
    window.addEventListener("marketflow:layout-preview", handlePreview);
    window.addEventListener("marketflow:layout-activated", handleActivated);
    return () => { window.removeEventListener("marketflow:layout-preview", handlePreview); window.removeEventListener("marketflow:layout-activated", handleActivated); };
  }, [partnerId]);

  const selectedPartner = partners.find((partner) => String(partner.id) === partnerId);
  const selectedCampaign = selectedPartner?.campaigns.find((campaign) => String(campaign.id) === campaignId);
  const today = new Date();
  const todayIso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;

  function selectPartner(value: string) {
    setPartnerId(value);
    const partner = partners.find((item) => String(item.id) === value);
    setCampaignId(partner?.campaigns[0] ? String(partner.campaigns[0].id) : "");
  }

  async function previewLayout(nextFile: File | null) {
    setFile(nextFile);
    setLayoutPreview(null);
    setLayoutReady(false);
    if (!nextFile) return;
    const form = new FormData();
    form.append("file", nextFile);
    form.append("partner_id", partnerId);
    try {
      const response = await fetch("/api/v1/runs/inspect-layout", { method: "POST", headers: { Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` }, body: form });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Unable to inspect file layout");
      window.dispatchEvent(new CustomEvent("marketflow:layout-preview", { detail: data }));
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to inspect file layout");
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(""); setRun(null);
    if (!file || !partnerId || !campaignId) {
      setError("Select a partner, campaign, and file before uploading.");
      return;
    }
    if (layoutPreview && !layoutReady) {
      setError("This file does not match the active partner layout. Review the suggested mapping and activate it before creating the pipeline run.");
      return;
    }
    setBusy(true);
    const form = new FormData();
    form.append("file", file);
    form.append("partner_id", partnerId);
    form.append("campaign_id", campaignId);
    form.append("received_date", receivedDate);
    try {
      const response = await fetch("/api/v1/runs/upload", { method: "POST", headers: { Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` }, body: form });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Upload failed");
      setRun(data);
      setFile(null);
      (document.getElementById("partner-file-input") as HTMLInputElement | null)?.form?.reset();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Upload failed");
    } finally { setBusy(false); }
  }

  return (
    <section style={panelStyle}>
      <div style={sectionHeader}>
        <div>
          <h2 style={headingStyle}>Upload Partner File</h2>
          <p style={subStyle}>Archive the original CSV/XLSX file and create a queued pipeline run.</p>
        </div>
        <Upload size={20} color="#162623" />
      </div>
      <form onSubmit={submit} style={formStyle}>
        <fieldset style={fieldsetStyle}>
          <legend>File intake details</legend>
          <div style={formGrid}>
            <label style={labelStyle}>Partner<select value={partnerId} onChange={(event) => selectPartner(event.target.value)} style={inputStyle} required><option value="">Select partner</option>{partners.map((partner) => <option key={partner.id} value={partner.id}>{partner.name} ({partner.code})</option>)}</select></label>
            <label style={labelStyle}>Campaign / product<select value={campaignId} onChange={(event) => setCampaignId(event.target.value)} style={inputStyle} required><option value="">Select campaign</option>{selectedPartner?.campaigns.map((campaign) => <option key={campaign.id} value={campaign.id}>{campaign.name} ({campaign.product_code})</option>)}</select>{selectedCampaign && <span style={selectedProductStyle}>Product: {selectedCampaign.product_code}</span>}</label>
            <label style={labelStyle}>Received date<input type="date" max={todayIso} value={receivedDate} onChange={(event) => setReceivedDate(event.target.value)} style={inputStyle} required /><span style={fieldHint}>The date the partner file was received. Past dates are allowed.</span></label>
            <label style={labelStyle}>Partner file<input id="partner-file-input" type="file" accept=".csv,.xlsx" onChange={(event) => void previewLayout(event.target.files?.[0] || null)} style={fileInputStyle} required />{file ? <span style={fileNameStyle}>{file.name} — layout suggestion ready for Admin review</span> : <span style={fieldHint}>CSV or XLSX, unchanged original file</span>}</label>
          </div>
        </fieldset>
        <div><button type="submit" disabled={busy} style={primaryButtonStyle}><Upload size={14} /> {busy ? "Uploading..." : "Upload and create run"}</button></div>
      </form>
      {layoutPreview && <div style={layoutReviewStyle}><strong>Layout review required</strong><span>{layoutReady ? `The active layout matches this file (v${layoutPreview.active_layout_version || "new"}).` : "The active layout does not match this file. Review and activate the suggested mapping in Layout Management before uploading."}</span><pre style={mappingPreviewStyle}>{JSON.stringify(layoutPreview.suggested_mapping, null, 2)}</pre>{layoutPreview.unmapped_columns.length > 0 && <span>Additional columns: {layoutPreview.unmapped_columns.join(", ")}</span>}</div>}
      {error && <p style={errorStyle}>{error}</p>}
      {run && run.status === "REJECTED_INTAKE" && <div style={rejectedStyle}><strong>File rejected at intake.</strong><br />Reason: {run.intake_rejection_reason}<br />Run ID: <code>{run.run_id}</code></div>}
      {run && run.status !== "REJECTED_INTAKE" && <div style={successStyle}><strong>File accepted.</strong><br />Run ID: <code>{run.run_id}</code><br />Status: {run.status}<br />SHA-256: <code>{run.raw_checksum_sha256}</code></div>}
    </section>
  );
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headingStyle: React.CSSProperties = { margin: 0, fontSize: 17, color: "#0F172A" };
const subStyle: React.CSSProperties = { margin: "5px 0 14px", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const sectionHeader: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const formStyle: React.CSSProperties = { display: "grid", gap: 16, marginTop: 4 };
const formGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 };
const fieldsetStyle: React.CSSProperties = { border: "1px solid #D5DDD6", borderRadius: 6, padding: 14 };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { width: "100%", boxSizing: "border-box", padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, background: "#FFFFFF", color: "#0F172A", fontSize: 13 };
const fileInputStyle: React.CSSProperties = { ...inputStyle, padding: "6px 8px" };
const fieldHint: React.CSSProperties = { color: "#64748B", fontSize: 11, fontWeight: 400, lineHeight: 1.35 };
const fileNameStyle: React.CSSProperties = { color: "#166534", fontSize: 11.5, fontWeight: 600, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" };
const layoutReviewStyle: React.CSSProperties = { display: "grid", gap: 6, marginTop: 14, padding: 12, borderRadius: 6, border: "1px solid #C0E1D2", background: "#F1F8F3", color: "#28543B", fontSize: 12.5 };
const mappingPreviewStyle: React.CSSProperties = { margin: 0, padding: 9, maxHeight: 130, overflow: "auto", background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 4, fontSize: 11 };
const selectedProductStyle: React.CSSProperties = { color: "#475569", fontSize: 11.5, fontWeight: 500 };
const buttonBase = { display: "inline-flex", alignItems: "center", gap: 6, borderRadius: 5, padding: "7px 11px", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const primaryButtonStyle: React.CSSProperties = { ...buttonBase, border: "1px solid #162623", background: "#162623", color: "#F6F4E8" };
const errorStyle: React.CSSProperties = { margin: "14px 0 0", color: "#A33A3A", background: "#FFF1F1", padding: 10, borderRadius: 5, fontSize: 13 };
const rejectedStyle: React.CSSProperties = { marginTop: 14, color: "#8B2C2C", background: "#FDECEC", border: "1px solid #DC9B9B", padding: 10, borderRadius: 5, fontSize: 13, lineHeight: 1.6 };
const successStyle: React.CSSProperties = { marginTop: 14, color: "#137333", background: "#E5F7E9", padding: 10, borderRadius: 5, fontSize: 13, lineHeight: 1.6 };
