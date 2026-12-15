import { FormEvent, useEffect, useRef, useState } from "react";
import { Upload } from "lucide-react";

type Campaign = { id: number; name: string; product_code: string };
type Partner = { id: number; code: string; name: string; campaigns: Campaign[] };
type MatchingLayout = { display_name:string; id: number; partner_id: number; version: number; file_format: string; column_map: Record<string, string> };
type LayoutPreview = { partner_id: number | null; file_name: string; row_count: number; suggested_mapping: Record<string, string>; unmapped_columns: string[]; active_layout_matches: boolean; active_layout_version: number | null; selected_layout_id: number | null; matching_layouts: MatchingLayout[] };
type SuppressionList = { id: number; ref_type: string; dataset_name: string | null; product_code: string | null; version_number: number; record_count: number; status: string; is_active: boolean };
const SUPPRESSION_TYPES = new Set(["DECEASED", "DO_NOT_MAIL", "POLICYHOLDERS", "PRIOR_RESPONDERS"]);
const GLOBAL_TYPES = new Set(["DECEASED", "DO_NOT_MAIL"]);

function partnerFilenameToken(name: string): string {
  return name.toUpperCase().replace(/[^A-Z0-9]+/g, "_").replace(/^_+|_+$/g, "");
}

function expectedProspectFilename(partner: Partner | undefined, receivedDate: string): string {
  const token = partner ? partnerFilenameToken(partner.name) : "PARTNERNAME";
  const dateToken = receivedDate ? receivedDate.replace(/-/g, "") : "YYYYMMDD";
  return `${token}_PROSPECTS_${dateToken}.{csv,xlsx}`;
}

function prospectFilenameError(filename: string, partner: Partner | undefined, receivedDate: string): string | null {
  if (!partner || !receivedDate) return null;
  const token = partnerFilenameToken(partner.name);
  const match = new RegExp(`^${token}_PROSPECTS_(\\d{8})\\.(csv|xlsx)$`, "i").exec(filename);
  const expected = expectedProspectFilename(partner, receivedDate);
  if (!match) return `Filename must match ${expected}. The date in the filename must be the received date.`;
  const filenameDate = `${match[1].slice(0, 4)}-${match[1].slice(4, 6)}-${match[1].slice(6, 8)}`;
  if (filenameDate !== receivedDate) return `The filename date must match the received date (${receivedDate.replace(/-/g, "")}). Expected ${expected}.`;
  return null;
}

export default function PartnerFileUploadPanel({ allowSuppressionSelection = false, onRunCreated, fixedPartnerId, allowedCampaignIds, onConfigureLayout, compact = false, layoutId, canRun = true, pipelineVersionId }: { layoutId?:number; canRun?:boolean; compact?: boolean; onConfigureLayout?:()=>void; fixedPartnerId?: number; allowedCampaignIds?:number[]; allowSuppressionSelection?: boolean; onRunCreated?: (runId: string) => void; pipelineVersionId?: number }) {
  const [partners, setPartners] = useState<Partner[]>([]);
  const [partnerId, setPartnerId] = useState("");
  const [campaignId, setCampaignId] = useState("");
  const [selectedProduct, setSelectedProduct] = useState("");
  const [receivedDate, setReceivedDate] = useState(() => {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
  });
  const [file, setFile] = useState<File | null>(null);
  const [run, setRun] = useState<any>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [layoutPreview, setLayoutPreview] = useState<LayoutPreview | null>(null);
  const [selectedLayoutId, setSelectedLayoutId] = useState("");
  const previewRequest = useRef(0);
  const [suppressionLists, setSuppressionLists] = useState<SuppressionList[]>([]);
  const [selectedListIds, setSelectedListIds] = useState<Set<number>>(new Set());
  const [listsReady, setListsReady] = useState(!allowSuppressionSelection);
  const [s3Files, setS3Files] = useState<{key:string;name:string}[]>([]);
  const [s3Key, setS3Key] = useState("");

  function allowedCampaigns(campaigns: Campaign[]) {
    return allowedCampaignIds === undefined ? campaigns : campaigns.filter(campaign => allowedCampaignIds.includes(campaign.id));
  }

  useEffect(() => {
    const token = sessionStorage.getItem("mf_token") || "";
    fetch("/api/v1/partners", { headers: { Authorization: `Bearer ${token}` } })
      .then((response) => response.ok ? response.json() : Promise.reject(new Error("Unable to load partners")))
      .then((data: Partner[]) => {
        if (fixedPartnerId) data = data.filter(p => p.id === fixedPartnerId);
        setPartners(data);
        if (data.length) {
          const campaigns = allowedCampaigns(data[0].campaigns);
          setPartnerId(String(data[0].id));
          setCampaignId(campaigns[0] ? String(campaigns[0].id) : "");
          setSelectedProduct(campaigns[0]?.product_code || "");
        }
      })
      .catch((reason) => setError(reason.message));
  }, [fixedPartnerId, allowedCampaignIds]);

  useEffect(() => {
    if (!partnerId) return;
    fetch(`/api/v1/runs/s3-sources?partner_id=${partnerId}`, {headers:{Authorization:`Bearer ${sessionStorage.getItem("mf_token")||""}`}})
      .then(async response => {const body=await response.json(); if(!response.ok) throw new Error(body.detail||"Could not list S3 files."); setS3Files(body);})
      .catch(()=>setS3Files([]));
  }, [partnerId]);

  useEffect(() => {
    if (!allowSuppressionSelection) return;
    const token = sessionStorage.getItem("mf_token") || "";
    fetch("/api/v1/reference-data", { headers: { Authorization: `Bearer ${token}` } })
      .then((response) => response.ok ? response.json() : Promise.reject(new Error("Unable to load approved suppression lists.")))
      .then((versions: SuppressionList[]) => { setSuppressionLists(versions.filter((version) => version.status === "PUBLISHED" && version.is_active && SUPPRESSION_TYPES.has(version.ref_type))); setListsReady(true); })
      .catch((reason) => { setError(reason.message); setListsReady(false); });
  }, [allowSuppressionSelection]);

  useEffect(() => {
    if (compact) return;
    const handlePreview = (event: Event) => {
      const detail = (event as CustomEvent<LayoutPreview>).detail;
      setLayoutPreview(detail);
      setSelectedLayoutId(detail.selected_layout_id ? String(detail.selected_layout_id) : "");
    };
    const handleActivated = (event: Event) => {
      const detail = (event as CustomEvent<{ partnerId: string }>).detail;
      if (detail.partnerId === partnerId && file) void previewLayout(file, partnerId);
    };
    window.addEventListener("marketflow:layout-preview", handlePreview);
    window.addEventListener("marketflow:layout-activated", handleActivated);
    return () => { window.removeEventListener("marketflow:layout-preview", handlePreview); window.removeEventListener("marketflow:layout-activated", handleActivated); };
  }, [compact, partnerId, file]);

  useEffect(() => {
    if (!compact) return;
    void previewLayout(file, partnerId);
    return () => { previewRequest.current += 1; };
  }, [compact, file, partnerId, layoutId]);

  const selectedPartner = partners.find((partner) => String(partner.id) === partnerId);
  const selectableCampaigns = allowedCampaigns(selectedPartner?.campaigns || []);
  const selectedCampaign = selectableCampaigns.find(campaign => String(campaign.id) === campaignId);
  const requiredFilenamePattern = expectedProspectFilename(selectedPartner, receivedDate);
  const products = selectedCampaign ? [selectedCampaign.product_code.trim().toUpperCase()] : [];
  const productCode = selectedProduct.trim().toUpperCase();
  const applicableLists = suppressionLists.filter((item) => item.product_code === null || item.product_code === productCode);
  const globalLists = applicableLists.filter((item) => item.product_code === null && GLOBAL_TYPES.has(item.ref_type));
  const optionalLists = applicableLists.filter((item) => !GLOBAL_TYPES.has(item.ref_type));
  useEffect(() => {
    setSelectedListIds(new Set());
  }, [productCode, suppressionLists]);
  const today = new Date();
  const todayIso = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, "0")}-${String(today.getDate()).padStart(2, "0")}`;

  function selectPartner(value: string) {
    setPartnerId(value);
    const partner = partners.find((item) => String(item.id) === value);
    const campaigns = allowedCampaigns(partner?.campaigns || []);
    setCampaignId(campaigns[0] ? String(campaigns[0].id) : "");
    setSelectedProduct(campaigns[0]?.product_code || "");
    if (file) void previewLayout(file, value);
  }

  async function previewLayout(nextFile: File | null, targetPartnerId = partnerId, targetReceivedDate = receivedDate) {
    const requestId = ++previewRequest.current;
    setError("");
    if (nextFile) setRun(null);
    setFile(nextFile);
    setLayoutPreview(null);
    setSelectedLayoutId("");
    if (nextFile) {
      const filenameError = prospectFilenameError(nextFile.name, partners.find((partner) => String(partner.id) === targetPartnerId), targetReceivedDate);
      if (filenameError) { setError(filenameError); return; }
    }
    if (!nextFile || !targetPartnerId || (compact && !layoutId)) return;
    const form = new FormData();
    form.append("file", nextFile);
    form.append("partner_id", targetPartnerId);
    form.append("received_date", targetReceivedDate);
    if (compact && layoutId) form.append("layout_id", String(layoutId));
    if (pipelineVersionId) form.append("pipeline_version_id", String(pipelineVersionId));
    try {
      const response = await fetch("/api/v1/runs/inspect-layout", { method: "POST", headers: { Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` }, body: form });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Unable to inspect file layout");
      if (requestId !== previewRequest.current) return;
      if (compact) {
        setLayoutPreview(data);
        setSelectedLayoutId(data.selected_layout_id ? String(data.selected_layout_id) : "");
      } else {
        window.dispatchEvent(new CustomEvent("marketflow:layout-preview", { detail: data }));
      }
    } catch (reason) {
      if (requestId === previewRequest.current) setError(reason instanceof Error ? reason.message : "Unable to inspect file layout");
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(""); setRun(null);
    if (!file || !partnerId || !campaignId || !productCode) {
      setError("Select a partner, campaign, product, and file before uploading.");
      return;
    }
    const filenameError = prospectFilenameError(file.name, selectedPartner, receivedDate);
    if (filenameError) { setError(filenameError); return; }
    if (compact && (!layoutId || !canRun)) {
      setError("Publish the selected layout in the pipeline before uploading.");
      return;
    }
    if (!layoutPreview || layoutPreview.partner_id !== Number(partnerId) || !selectedLayoutId) {
      setError("Select a file with a matching approved layout. If none matches, review its mapping in Layout Management first.");
      return;
    }
    if (allowSuppressionSelection && !listsReady) {
      setError("Approved suppression lists have not loaded. Refresh this tab before creating a run.");
      return;
    }
    setBusy(true);
    const form = new FormData();
    form.append("file", file);
    form.append("partner_id", partnerId);
    form.append("campaign_id", campaignId);
    form.append("product_code", productCode);
    form.append("received_date", receivedDate);
    form.append("layout_id", selectedLayoutId);
    if (pipelineVersionId) form.append("pipeline_version_id", String(pipelineVersionId));
    if (allowSuppressionSelection) form.append("suppression_list_ids", JSON.stringify(optionalLists.filter((item) => selectedListIds.has(item.id)).map((item) => item.id)));
    try {
      const response = await fetch("/api/v1/runs/upload", { method: "POST", headers: { Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` }, body: form });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Upload failed");
      setRun(data);
      previewRequest.current += 1; setFile(null); setLayoutPreview(null); setSelectedLayoutId("");
      (document.getElementById("partner-file-input") as HTMLInputElement | null)?.form?.reset();
      if (data.run_id) onRunCreated?.(data.run_id);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Upload failed");
    } finally { setBusy(false); }
  }

  async function chooseS3File() {
    if (!s3Key || !partnerId) return;
    setBusy(true); setError("");
    try {
      const response = await fetch(`/api/v1/runs/s3-source?partner_id=${partnerId}&key=${encodeURIComponent(s3Key)}`, {headers:{Authorization:`Bearer ${sessionStorage.getItem("mf_token")||""}`}});
      if (!response.ok) {const body=await response.json(); throw new Error(body.detail||"Could not retrieve S3 file.");}
      const blob=await response.blob();
      const remoteFile=new File([blob], s3Key.split("/").pop()||"input.csv", {type:blob.type});
      await previewLayout(remoteFile, partnerId);
    } catch (reason) {setError(reason instanceof Error?reason.message:"Could not retrieve S3 file.");}
    finally {setBusy(false);}
  }

  return (
    <section style={compact ? compactPanelStyle : panelStyle}>
      <div style={sectionHeader}>
        <div>
          <h2 style={headingStyle}>{compact ? "Upload file and run" : "Upload Partner File"}</h2>
          {!compact && <p style={subStyle}>Archive the original CSV/XLSX file and create a queued pipeline run.</p>}
        </div>
        {!compact && <Upload size={20} color="#162623" />}
      </div>
      {compact && !canRun && <p role="status" style={fieldHint}>Publish the pipeline to use the selected layout for a run.</p>}
      <form onSubmit={submit} style={formStyle}>
        <fieldset style={fieldsetStyle}>
          <legend>File intake details</legend>
          <div style={formGrid}>
            {!compact && <label style={labelStyle}>Partner<select disabled={Boolean(fixedPartnerId)} value={partnerId} onChange={(event) => selectPartner(event.target.value)} style={inputStyle} required><option value="">Select partner</option>{partners.map((partner) => <option key={partner.id} value={partner.id}>{partner.name} ({partner.code})</option>)}</select></label>}
            <label style={labelStyle}>Campaign<select value={campaignId} onChange={(event) => { const value=event.target.value; const selected=selectableCampaigns.find(campaign=>String(campaign.id)===value); setCampaignId(value); setSelectedProduct(selected?.product_code||""); }} style={inputStyle} required><option value="">Select campaign</option>{selectableCampaigns.map((campaign) => <option key={campaign.id} value={campaign.id}>{campaign.name}</option>)}</select></label>
            <label style={labelStyle}>Product<select value={productCode} onChange={(event) => setSelectedProduct(event.target.value)} style={inputStyle} required><option value="">Select product</option>{products.map((product) => <option key={product} value={product}>{product}</option>)}</select></label>
            <label style={labelStyle}>Received date<input type="date" max={todayIso} value={receivedDate} onChange={(event) => { const value = event.target.value; setReceivedDate(value); if (file) void previewLayout(file, partnerId, value); }} style={inputStyle} required /><span style={fieldHint}>The date the partner file was received. This date must appear in the filename.</span></label>
            <label style={labelStyle}>Partner file<span style={fieldHint}>Required filename: <strong>{requiredFilenamePattern}</strong></span><input id="partner-file-input" type="file" disabled={busy} accept=".csv,.xlsx" onChange={(event) => { const chosen = event.target.files?.[0] || null; if (compact) setFile(chosen); else void previewLayout(chosen); }} style={fileInputStyle} />{file ? <span style={fileNameStyle}>{file.name} — {layoutPreview ? "headers inspected" : error ? "file rejected" : compact && !layoutId ? "choose a layout to check headers" : "inspecting headers..."}</span> : <span style={fieldHint}>CSV or XLSX. Filename date must equal the received date.</span>}</label>
            {!compact && <label style={labelStyle}>Or choose a file from S3<select value={s3Key} onChange={event=>setS3Key(event.target.value)} style={inputStyle}><option value="">Select an S3 landing file</option>{s3Files.map(item=><option key={item.key} value={item.key}>{item.name}</option>)}</select><button type="button" disabled={!s3Key||busy} onClick={()=>void chooseS3File()} style={secondaryButtonStyle}>Load selected S3 file</button>{s3Files.length===0&&<span style={fieldHint}>No CSV/XLSX files found in this partner's configured S3 landing folder.</span>}</label>}
          </div>
        </fieldset>
        {file && layoutPreview && <fieldset style={fieldsetStyle}>
          <legend>File layout</legend>
          {layoutPreview.matching_layouts.length > 0 ? <>
            {!compact && <label style={labelStyle}>Approved layout for this file
              <select value={selectedLayoutId} onChange={(event) => setSelectedLayoutId(event.target.value)} style={inputStyle}>
                {layoutPreview.matching_layouts.map((item) => <option key={item.id} value={item.id}>{partners.find((partner) => partner.id === item.partner_id)?.name || "Partner"} — {item.display_name} ({item.file_format})</option>)}
              </select>
            </label>}
            <span style={fieldHint}>Selected automatically from the file headers. This exact layout version will be used for the run.</span>
            <pre style={mappingPreviewStyle}>{JSON.stringify(layoutPreview.matching_layouts.find((item) => String(item.id) === selectedLayoutId)?.column_map || {}, null, 2)}</pre>
          </> : <><span style={fieldHint}>No approved layout matches these headers. Review the suggested mapping in Layout Management, then activate a layout before uploading.</span>{onConfigureLayout && <button type="button" style={secondaryButtonStyle} onClick={onConfigureLayout}>Open file layout configuration</button>}</>}
        </fieldset>}
        {allowSuppressionSelection && <fieldset style={fieldsetStyle}>
          <legend>Suppression lists for this run</legend>
          <p style={fieldHint}>Global deceased and do-not-mail datasets apply automatically. Choose any additional approved lists for {productCode || "this product"}.</p>
          {!listsReady && <p style={errorStyle}>Unable to load approved lists.</p>}
          {listsReady && <div style={layoutReviewStyle}><strong>Always applied to every run</strong><span>Deceased: {globalLists.find((item) => item.ref_type === "DECEASED") ? `v${globalLists.find((item) => item.ref_type === "DECEASED")?.version_number}` : "Unavailable"} · Do-not-mail: {globalLists.find((item) => item.ref_type === "DO_NOT_MAIL") ? `v${globalLists.find((item) => item.ref_type === "DO_NOT_MAIL")?.version_number}` : "Unavailable"}</span></div>}
          {listsReady && optionalLists.length === 0 && <p style={fieldHint}>No optional lists are available for this product.</p>}
          <div style={suppressionGrid}>{optionalLists.map((item) => {
            return <label key={item.id} style={suppressionItem}>
              <input type="checkbox" checked={selectedListIds.has(item.id)} onChange={(event) => setSelectedListIds((current) => { const next = new Set(current); if (event.target.checked) next.add(item.id); else next.delete(item.id); return next; })} />
              <span><strong>{item.dataset_name || "Legacy list"}</strong><br /><span style={fieldHint}>{item.ref_type} · {item.product_code || "All products"} · v{item.version_number} · {item.record_count} rows</span></span>
            </label>;
          })}</div>
        </fieldset>}
        <div><button type="submit" disabled={busy||!selectedLayoutId||!canRun} style={primaryButtonStyle}><Upload size={14} /> {busy ? "Uploading..." : "Upload and run pipeline"}</button></div>
      </form>
      {layoutPreview && !selectedLayoutId && <div style={layoutReviewStyle}><strong>Layout review required</strong><span>Review and activate a compatible layout in Layout Management before uploading.</span><pre style={mappingPreviewStyle}>{JSON.stringify(layoutPreview.suggested_mapping, null, 2)}</pre>{layoutPreview.unmapped_columns.length > 0 && <span>Additional columns: {layoutPreview.unmapped_columns.join(", ")}</span>}</div>}
      {error && <p style={errorStyle}>{error}</p>}
      {run && run.status === "REJECTED_INTAKE" && <div style={rejectedStyle}><strong>File rejected at intake.</strong><br />Reason: {run.intake_rejection_reason}<br />Run ID: <code>{run.run_id}</code></div>}
      {run && run.status !== "REJECTED_INTAKE" && <div style={successStyle}><strong>File accepted.</strong><br />Run ID: <code>{run.run_id}</code><br />Status: {run.status}<br />SHA-256: <code>{run.raw_checksum_sha256}</code></div>}
    </section>
  );
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const compactPanelStyle: React.CSSProperties = { background: "#F8FBF8", border: "1px solid #C8D8CB", borderRadius: 8, padding: 12 };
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
const suppressionGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))", gap: 9, marginTop: 10 };
const suppressionItem: React.CSSProperties = { display: "flex", alignItems: "flex-start", gap: 9, padding: 10, border: "1px solid #D5DDD6", borderRadius: 5, fontSize: 12, color: "#0F172A", cursor: "pointer" };
const layoutReviewStyle: React.CSSProperties = { display: "grid", gap: 6, marginTop: 14, padding: 12, borderRadius: 6, border: "1px solid #C0E1D2", background: "#F1F8F3", color: "#28543B", fontSize: 12.5 };
const mappingPreviewStyle: React.CSSProperties = { margin: 0, padding: 9, maxHeight: 130, overflow: "auto", background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 4, fontSize: 11 };
const buttonBase = { display: "inline-flex", alignItems: "center", gap: 6, borderRadius: 5, padding: "7px 11px", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const primaryButtonStyle: React.CSSProperties = { ...buttonBase, border: "1px solid #162623", background: "#162623", color: "#F6F4E8" };
const secondaryButtonStyle: React.CSSProperties = { ...buttonBase, width: "fit-content", border: "1px solid #B8C9C0", background: "#FFFFFF", color: "#162623" };
const errorStyle: React.CSSProperties = { margin: "14px 0 0", color: "#A33A3A", background: "#FFF1F1", padding: 10, borderRadius: 5, fontSize: 13 };
const rejectedStyle: React.CSSProperties = { marginTop: 14, color: "#8B2C2C", background: "#FDECEC", border: "1px solid #DC9B9B", padding: 10, borderRadius: 5, fontSize: 13, lineHeight: 1.6 };
const successStyle: React.CSSProperties = { marginTop: 14, color: "#137333", background: "#E5F7E9", padding: 10, borderRadius: 5, fontSize: 13, lineHeight: 1.6 };
