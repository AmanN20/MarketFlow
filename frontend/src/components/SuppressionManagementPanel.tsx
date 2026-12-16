import { ChangeEvent, useEffect, useState } from "react";
import { FileUp } from "lucide-react";

type SuppressionType = "POLICYHOLDERS" | "DECEASED" | "DO_NOT_MAIL" | "PRIOR_RESPONDERS" | "CLIENT_SUPPRESSION";
type RequestItem = {
  id: number;
  status: string;
  maker_id: number;
  payload: { ref_type?: string; partner_id?: number | null; product_code?: string | null; dataset_name?: string | null; version?: number };
  created_at: string;
};
type ActiveList = { id: number; ref_type: string; partner_id?: number | null; product_code: string | null; dataset_name: string | null; version_number: number; record_count: number; status: string; is_active: boolean };
type S3Source = { key: string; filename: string };
type PartnerOption = { id: number; name: string };
const TYPES: { value: SuppressionType; label: string; description: string }[] = [
  { value: "POLICYHOLDERS", label: "Existing policyholders", description: "People who already hold policies." },
  { value: "DECEASED", label: "Deceased individuals", description: "People who must not receive mail." },
  { value: "DO_NOT_MAIL", label: "Do-not-mail records", description: "People who opted out of postal contact." },
  { value: "PRIOR_RESPONDERS", label: "Prior responders", description: "People who already responded to an earlier campaign." },
  { value: "CLIENT_SUPPRESSION", label: "Client opt-outs and just-in-time", description: "Partner-owned do-not-mail, opt-out, or recent suppression files. CSV columns: first_name, last_name, address_std, zip5; added_date is optional." },
];

export default function SuppressionManagementPanel({ currentUserId, currentRole = "DATA_OPS" }: { currentUserId?: number; currentRole?: "ADMIN" | "DATA_OPS" }) {
  const [type, setType] = useState<SuppressionType>("DECEASED");
  const [productCode, setProductCode] = useState("");
  const [listName, setListName] = useState("");
  const [sourceMode, setSourceMode] = useState<"upload" | "database" | "s3">("database");
  const [sourceId, setSourceId] = useState("");
  const [s3Sources, setS3Sources] = useState<S3Source[]>([]);
  const [s3SourceKey, setS3SourceKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [products, setProducts] = useState<string[]>([]);
  const [partners, setPartners] = useState<PartnerOption[]>([]);
  const [partnerId, setPartnerId] = useState("");
  const [activeLists, setActiveLists] = useState<ActiveList[]>([]);
  const [requests, setRequests] = useState<RequestItem[]>([]);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const headers = () => ({ Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` });

  async function refresh() {
    try {
      const [requestResponse, productResponse, referenceResponse, partnerResponse] = await Promise.all([
        fetch("/api/v1/suppression-requests", { headers: headers() }),
        fetch("/api/v1/suppression-products", { headers: headers() }),
        fetch("/api/v1/reference-data", { headers: headers() }),
        fetch("/api/v1/partners", { headers: headers() }),
      ]);
      if (!requestResponse.ok || !productResponse.ok || !referenceResponse.ok || !partnerResponse.ok) throw new Error("Could not load suppression options.");
      const items: RequestItem[] = await requestResponse.json();
      setRequests(currentUserId == null ? items : items.filter((item) => item.maker_id === currentUserId));
      setProducts(await productResponse.json());
      setPartners(await partnerResponse.json());
      const versions: ActiveList[] = await referenceResponse.json();
      setActiveLists(versions.filter((version) => version.status === "PUBLISHED" && version.is_active && TYPES.some((item) => item.value === version.ref_type)));
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not load suppression options."); }
  }

  useEffect(() => {
    void refresh();
    const handleDecision = () => { void refresh(); };
    window.addEventListener("marketflow:suppression-request-decided", handleDecision);
    return () => window.removeEventListener("marketflow:suppression-request-decided", handleDecision);
  }, [currentUserId]);

  useEffect(() => {
    setS3Sources([]); setS3SourceKey(""); setSourceId("");
    const query = partnerId ? `?partner_id=${encodeURIComponent(partnerId)}` : "";
    fetch(`/api/v1/reference-data/${type}/s3-sources${query}`, { headers: headers() })
      .then(async response => {
        if (!response.ok) throw new Error("Could not list S3 suppression files.");
        setS3Sources(await response.json());
      })
      .catch(() => setS3Sources([]));
  }, [type, partnerId]);

  const sourceOptions = activeLists.filter((item) => item.ref_type === type && (item.product_code === null || item.product_code === productCode)
    && (!(["POLICYHOLDERS", "PRIOR_RESPONDERS"].includes(type)) || item.partner_id == null || String(item.partner_id) === partnerId));
  const globalDataset = type === "DECEASED" || type === "DO_NOT_MAIL";
  const clientDataset = type === "CLIENT_SUPPRESSION";
  const partnerScopedDataset = clientDataset || type === "POLICYHOLDERS" || type === "PRIOR_RESPONDERS";

  async function upload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    if (!file) return;
    setError(""); setMessage("");
    try {
      const body = new FormData();
      body.append("file", file);
      if (partnerScopedDataset) {
        if (!partnerId) throw new Error("Select the partner that owns this list.");
        body.append("partner_id", partnerId);
      }
      if (!globalDataset && productCode) body.append("product_code", productCode);
      if (!globalDataset && listName.trim()) body.append("dataset_name", listName.trim());
      const response = await fetch(`/api/v1/reference-data/${type}/upload`, { method: "POST", headers: headers(), body });
      if (!response.ok) throw new Error(await response.text());
      const result = await response.json();
      const scope = partnerScopedDataset ? partners.find((item) => String(item.id) === partnerId)?.name || "selected partner" : productCode || "all products";
      setMessage(`${result.dataset_name} v${result.version_number} for ${scope} submitted for ${currentRole === "ADMIN" ? "Operations" : "Admin"} approval.`);
      window.dispatchEvent(new Event("marketflow:suppression-request-submitted"));
      await refresh();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Upload failed."); }
    event.target.value = "";
  }

  async function createFromDatabase() {
    setError(""); setMessage("");
    if (sourceId.startsWith("s3:")) return createFromS3(sourceId.slice(3));
    if (!sourceId.startsWith("db:")) return setError("Choose an approved database list or S3 file.");
    if (partnerScopedDataset && !partnerId) return setError("Choose the partner that owns this optional suppression list.");
    if (!globalDataset && !listName.trim()) return setError("Enter a name for the new list.");
    setBusy(true);
    try {
      const response = await fetch("/api/v1/suppression-lists/from-database", {
        method: "POST", headers: { ...headers(), "Content-Type": "application/json" },
        body: JSON.stringify({ source_reference_version_id: Number(sourceId.slice(3)), dataset_name: globalDataset ? "GLOBAL" : listName.trim(), product_code: globalDataset ? null : productCode || null, partner_id: partnerScopedDataset ? Number(partnerId) : null }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || "Could not save the database list.");
      setMessage(`${result.dataset_name} v${result.version_number} was copied from the database and submitted for ${currentRole === "ADMIN" ? "Operations" : "Admin"} approval.`);
      setSourceId("");
      window.dispatchEvent(new Event("marketflow:suppression-request-submitted"));
      await refresh();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not save the database list."); }
    finally { setBusy(false); }
  }

  async function createFromS3(key = s3SourceKey) {
    setError(""); setMessage("");
    if (!key) return setError("Choose an S3 file.");
    if (partnerScopedDataset && !partnerId) return setError("Choose the partner that owns this suppression list.");
    if (!globalDataset && !listName.trim()) return setError("Enter a name for the new list.");
    setBusy(true);
    try {
      const response = await fetch(`/api/v1/reference-data/${type}/from-s3`, {
        method: "POST", headers: { ...headers(), "Content-Type": "application/json" },
        body: JSON.stringify({ key, dataset_name: globalDataset ? "GLOBAL" : listName.trim(), product_code: globalDataset ? null : productCode || null, partner_id: partnerScopedDataset ? Number(partnerId) : null }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.detail || "Could not submit the S3 suppression file.");
      setMessage(`${result.dataset_name} v${result.version_number} was copied from S3 and submitted for ${currentRole === "ADMIN" ? "Operations" : "Admin"} approval.`);
      setS3SourceKey("");
      window.dispatchEvent(new Event("marketflow:suppression-request-submitted"));
      await refresh();
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Could not submit the S3 file."); }
    finally { setBusy(false); }
  }

  return <section style={panel}>
    <div style={{ display: "flex", justifyContent: "space-between" }}>
      <div><h2 style={{ margin: 0, fontSize: 16 }}>Suppression List Submission</h2>
        <p style={hint}>Update global safeguards or create optional lists from an approved database source, an S3 CSV, or an uploaded file. {currentRole === "ADMIN" ? "Operations" : "Admin"} must approve each update before new runs use it.</p></div>
      <FileUp size={20} color="#162623" />
    </div>
    <div style={modeBar}>{!clientDataset && <button type="button" onClick={() => setSourceMode("database")} style={modeButton(sourceMode === "database")}>Use existing database list</button>}<button type="button" onClick={() => setSourceMode("s3")} style={modeButton(sourceMode === "s3")}>Choose an S3 file</button><button type="button" onClick={() => setSourceMode("upload")} style={modeButton(sourceMode === "upload")}>Upload a file</button></div>
    <div style={grid}>
      <label style={label}>Dataset<select value={type} onChange={(event) => { setType(event.target.value as SuppressionType); setSourceId(""); if (["DECEASED", "DO_NOT_MAIL", "CLIENT_SUPPRESSION"].includes(event.target.value)) setProductCode(""); if (event.target.value === "CLIENT_SUPPRESSION") setSourceMode("s3"); }} style={input}>
        {TYPES.map((item) => <option key={item.value} value={item.value}>{item.label}</option>)}
      </select></label>
      {partnerScopedDataset && <label style={label}>Partner<select value={partnerId} onChange={(event) => setPartnerId(event.target.value)} style={input}><option value="">Select partner</option>{partners.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>}
      {!globalDataset && <label style={label}>List name<input value={listName} onChange={(event) => setListName(event.target.value)} maxLength={120} placeholder={sourceMode === "database" ? "Name this database list" : "Defaults to file name"} style={input} /></label>}
      {!globalDataset && !clientDataset && <label style={label}>Product scope<select value={productCode} onChange={(event) => { setProductCode(event.target.value); setSourceId(""); }} style={input}>
        <option value="">All products</option>{products.map((code) => <option key={code} value={code}>{code}</option>)}
      </select></label>}
      {sourceMode === "upload" && <label style={uploadButton}>Upload file<input type="file" accept=".csv,.parquet,.xlsx" disabled={partnerScopedDataset && !partnerId} onChange={(event) => void upload(event)} style={{ display: "none" }} /></label>}
    </div>
    {sourceMode === "database" && !clientDataset && <div style={{ display: "grid", gap: 10, marginTop: 12 }}><label style={label}>Approved database or S3 source<select value={sourceId} onChange={(event) => { setSourceId(event.target.value); if (event.target.value.startsWith("s3:")) setS3SourceKey(event.target.value.slice(3)); }} style={input}><option value="">Select a source list</option>{sourceOptions.length > 0 && <optgroup label="Approved database lists">{sourceOptions.map((item) => <option key={item.id} value={`db:${item.id}`}>{item.dataset_name || "Legacy list"} · v{item.version_number} · {item.record_count} rows · {item.product_code || "All products"}</option>)}</optgroup>}{s3Sources.length > 0 && <optgroup label="S3 CSV files">{s3Sources.map((item) => <option key={item.key} value={`s3:${item.key}`}>{item.key}</option>)}</optgroup>}</select>{sourceOptions.length === 0 && s3Sources.length === 0 && <span style={hint}>No approved database list or S3 CSV is available for this dataset{partnerScopedDataset ? " and partner" : ""}.</span>}</label><button type="button" disabled={busy || !sourceId} onClick={() => void createFromDatabase()} style={{ ...actionButton, justifySelf: "start" }}>{busy ? "Saving..." : sourceId.startsWith("s3:") ? "Submit S3 file for approval" : "Save database list"}</button></div>}
    {sourceMode === "s3" && <div style={{ display: "grid", gap: 10, marginTop: 12 }}><label style={label}>S3 CSV source<select value={s3SourceKey} onChange={(event) => setS3SourceKey(event.target.value)} style={input}><option value="">Select an S3 file</option>{s3Sources.map((item) => <option key={item.key} value={item.key}>{item.key}</option>)}</select>{s3Sources.length === 0 && <span style={hint}>No CSV files found in the configured S3 folder for this dataset{partnerScopedDataset ? " and partner" : ""}.</span>}</label><button type="button" disabled={busy || !s3SourceKey} onClick={() => void createFromS3()} style={{ ...actionButton, justifySelf: "start" }}>{busy ? "Submitting..." : "Submit S3 file for approval"}</button></div>}
    <p style={hint}>{TYPES.find((item) => item.value === type)?.description} {globalDataset ? "This global dataset applies to every new run. Submit a complete replacement from S3, upload a file, or copy the approved database source; the previous version remains available for historical runs." : "Use the same list name for a new version, or a different name for another optional list."}</p>
    {error && <p role="alert" style={errorStyle}>{error}</p>}{message && <p role="status" style={successStyle}>{message}</p>}
    <h3 style={{ fontSize: 14, marginTop: 18 }}>My submissions</h3>
    <div style={{ overflowX: "auto" }}><table style={table}><thead><tr style={{ background: "#E5EEE4" }}>
      <th style={cell}>Request</th><th style={cell}>Dataset</th><th style={cell}>Partner</th><th style={cell}>List</th><th style={cell}>Product</th><th style={cell}>Version</th><th style={cell}>Status</th><th style={cell}>Submitted</th>
    </tr></thead><tbody>{requests.map((item) => <tr key={item.id} style={{ borderTop: "1px solid #E2E8F0" }}>
      <td style={cell}>#{item.id}</td><td style={cell}>{item.payload.ref_type || "—"}</td><td style={cell}>{partners.find((partner) => partner.id === item.payload.partner_id)?.name || (item.payload.partner_id ? `Partner ${item.payload.partner_id}` : "All partners")}</td><td style={cell}>{item.payload.dataset_name || "Legacy list"}</td><td style={cell}>{item.payload.product_code || "All products"}</td>
      <td style={cell}>{item.payload.version ? `v${item.payload.version}` : "—"}</td><td style={cell}>{item.status}</td><td style={cell}>{new Date(item.created_at).toLocaleString()}</td>
    </tr>)}{requests.length === 0 && <tr><td colSpan={8} style={cell}>No suppression submissions yet.</td></tr>}</tbody></table></div>
    <h3 style={{ fontSize: 14, marginTop: 18 }}>Approved lists available for runs</h3>
    <div style={{ overflowX: "auto" }}><table style={table}><thead><tr style={{ background: "#E5EEE4" }}>
      <th style={cell}>Dataset</th><th style={cell}>Partner</th><th style={cell}>List</th><th style={cell}>Product</th><th style={cell}>Version</th><th style={cell}>Rows</th>
    </tr></thead><tbody>{activeLists.map((item) => <tr key={item.id} style={{ borderTop: "1px solid #E2E8F0" }}>
      <td style={cell}>{item.ref_type}</td><td style={cell}>{partners.find((partner) => partner.id === item.partner_id)?.name || (item.partner_id ? `Partner ${item.partner_id}` : "All partners")}</td><td style={cell}>{item.dataset_name || "Legacy list"}</td><td style={cell}>{item.product_code || "All products"}</td><td style={cell}>v{item.version_number}</td><td style={cell}>{item.record_count}</td>
    </tr>)}{activeLists.length === 0 && <tr><td colSpan={6} style={cell}>No approved suppression lists yet.</td></tr>}</tbody></table></div>
  </section>;
}

const panel: React.CSSProperties = { background: "#fff", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20 };
const hint: React.CSSProperties = { color: "#475569", fontSize: 12.5, lineHeight: 1.45 };
const grid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 12, alignItems: "end", marginTop: 14 };
const label: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const input: React.CSSProperties = { padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12.5 };
const uploadButton: React.CSSProperties = { display: "inline-flex", padding: "8px 12px", borderRadius: 5, background: "#162623", color: "#F6F4E8", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const actionButton: React.CSSProperties = { ...uploadButton, border: 0, justifyContent: "center" };
const modeBar: React.CSSProperties = { display: "flex", gap: 8, marginTop: 16 };
const modeButton = (selected: boolean): React.CSSProperties => ({ padding: "8px 11px", borderRadius: 5, border: "1px solid #B7C8BD", background: selected ? "#DCEDE2" : "#fff", color: "#162623", fontWeight: 600, cursor: "pointer" });
const table: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const cell: React.CSSProperties = { padding: "9px 10px", textAlign: "left" };
const errorStyle: React.CSSProperties = { color: "#991B1B", background: "#FEE2E2", padding: 10, borderRadius: 5 };
const successStyle: React.CSSProperties = { color: "#166534", background: "#DCFCE7", padding: 10, borderRadius: 5 };
