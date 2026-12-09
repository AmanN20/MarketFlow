import { FormEvent, useEffect, useState } from "react";

type Campaign = { id: number; name: string; product_code: string };
type Partner = { id: number; code: string; name: string; campaigns: Campaign[] };

export default function PartnerFileUploadPanel() {
  const [partners, setPartners] = useState<Partner[]>([]);
  const [partnerId, setPartnerId] = useState("");
  const [campaignId, setCampaignId] = useState("");
  const [receivedDate, setReceivedDate] = useState(new Date().toISOString().slice(0, 10));
  const [file, setFile] = useState<File | null>(null);
  const [run, setRun] = useState<any>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const token = localStorage.getItem("mf_token") || "";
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

  const selectedPartner = partners.find((partner) => String(partner.id) === partnerId);

  function selectPartner(value: string) {
    setPartnerId(value);
    const partner = partners.find((item) => String(item.id) === value);
    setCampaignId(partner?.campaigns[0] ? String(partner.campaigns[0].id) : "");
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError(""); setRun(null);
    if (!file || !partnerId || !campaignId) {
      setError("Select a partner, campaign, and file before uploading.");
      return;
    }
    setBusy(true);
    const form = new FormData();
    form.append("file", file);
    form.append("partner_id", partnerId);
    form.append("campaign_id", campaignId);
    form.append("received_date", receivedDate);
    try {
      const response = await fetch("/api/v1/runs/upload", { method: "POST", headers: { Authorization: `Bearer ${localStorage.getItem("mf_token") || ""}` }, body: form });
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
      <h2 style={headingStyle}>Upload Partner File</h2>
      <p style={subStyle}>Archive the original CSV/XLSX file and create a queued pipeline run.</p>
      <form onSubmit={submit} style={formStyle}>
        <label style={labelStyle}>Partner<select value={partnerId} onChange={(event) => selectPartner(event.target.value)} style={inputStyle} required><option value="">Select partner</option>{partners.map((partner) => <option key={partner.id} value={partner.id}>{partner.name} ({partner.code})</option>)}</select></label>
        <label style={labelStyle}>Campaign<select value={campaignId} onChange={(event) => setCampaignId(event.target.value)} style={inputStyle} required><option value="">Select campaign</option>{selectedPartner?.campaigns.map((campaign) => <option key={campaign.id} value={campaign.id}>{campaign.name}</option>)}</select></label>
        <label style={labelStyle}>Received date<input type="date" value={receivedDate} onChange={(event) => setReceivedDate(event.target.value)} style={inputStyle} required /></label>
        <label style={labelStyle}>CSV or XLSX file<input id="partner-file-input" type="file" accept=".csv,.xlsx" onChange={(event) => setFile(event.target.files?.[0] || null)} style={inputStyle} required /></label>
        <button type="submit" disabled={busy} style={buttonStyle}>{busy ? "Uploading…" : "Upload and create run"}</button>
      </form>
      {error && <p style={errorStyle}>{error}</p>}
      {run && <div style={successStyle}><strong>File accepted.</strong><br />Run ID: <code>{run.run_id}</code><br />Status: {run.status}<br />SHA-256: <code>{run.raw_checksum_sha256}</code></div>}
    </section>
  );
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const headingStyle: React.CSSProperties = { margin: "0 0 6px", fontSize: 16, color: "#0F172A" };
const subStyle: React.CSSProperties = { margin: "0 0 16px", fontSize: 13, color: "#475569" };
const formStyle: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14, alignItems: "end" };
const labelStyle: React.CSSProperties = { display: "grid", gap: 6, fontSize: 12, color: "#334155", fontWeight: 600 };
const inputStyle: React.CSSProperties = { width: "100%", boxSizing: "border-box", padding: "9px 10px", border: "1px solid #A8B7AE", borderRadius: 5, background: "#FFFFFF", fontSize: 13 };
const buttonStyle: React.CSSProperties = { padding: "10px 14px", border: 0, borderRadius: 5, background: "#162623", color: "#F6F4E8", fontWeight: 700, cursor: "pointer" };
const errorStyle: React.CSSProperties = { margin: "14px 0 0", color: "#A33A3A", background: "#FFF1F1", padding: 10, borderRadius: 5, fontSize: 13 };
const successStyle: React.CSSProperties = { marginTop: 14, color: "#137333", background: "#E5F7E9", padding: 10, borderRadius: 5, fontSize: 13, lineHeight: 1.6 };
