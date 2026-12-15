import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import "./MemberPopulationPanel.css";

type Source = { id: number; filename: string; rows: number; status: string };

export default function MemberPopulationPanel({ partners, media = false, seeds = false }: { media?: boolean; seeds?: boolean; partners: { id: number; name: string; campaigns?: { id: number; name: string }[] }[] }) {
  const [params, setParams] = useSearchParams();
  const partner = partners.find(item => item.id === Number(params.get("partner"))) || partners[0];
  const [sources, setSources] = useState<Source[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const url = "/api/v1/config-files/" + (media ? "media-links" : seeds ? "seed-addresses" : "member-populations") + "/" + partner?.id;
  const columns = media ? "campaign_id,media_code,package_code,offer_code" : seeds ? "first_name,last_name,address_1,city,state,zip" : "member_id,product_code,first_name,last_name,address_1,city,state,zip";
  const headers = { Authorization: "Bearer " + sessionStorage.getItem("mf_token") };
  const title = media ? "Campaign media links" : seeds ? "SD file records" : "Member populations";
  const description = media
    ? "Choose campaigns created in the Campaign portal. Include one row per campaign with its media code, mailing package and offer."
    : seeds
      ? "Upload controlled SD mailing addresses for this partner. Published SD records enter at run intake and pass through the pipeline filters. In Widget 14, choose the file, maximum record count, and placement interval."
      : "Upload customer product holdings with one row per member and product. A member can have multiple rows for multiple products. In Universe assembly, matching owners of the campaign product are excluded; other-product owners can be added under the configured limit.";

  useEffect(() => {
    const controller = new AbortController();
    setSources([]); setMessage(""); setFile(null);
    if (partner) fetch(url, { headers, signal: controller.signal }).then(async response => {
      if (!response.ok) throw Error("Could not load member files.");
      setSources(await response.json());
    }).catch(error => { if (error.name !== "AbortError") setMessage(error.message); });
    return () => controller.abort();
  }, [url]);

  async function save(id?: number) {
    const body = new FormData();
    if (!id && !file) return;
    if (file) body.append("file", file);
    setBusy(true); setMessage("");
    try {
      const response = await fetch(id ? url + "/" + id + "/publish" : url, { method: "POST", headers, body: id ? undefined : body });
      const result = await response.json();
      if (!response.ok) throw Error(typeof result.detail === "string" ? result.detail : "Unable to save member file.");
      setSources(previous => [result, ...previous.filter(source => source.id !== result.id)]);
      setMessage(id ? "Published. This version is available in the pipeline designer." : "Draft uploaded. Review its filename and row count before publishing.");
    } catch (error) { setMessage((error as Error).message); }
    finally { setBusy(false); }
  }

  return <section className="source-panel">
    <header className="source-header"><div><h2>{title}</h2><p>{description}</p></div></header>
    <div className="source-card">
      <div className="source-form-grid">
        <label className="source-field">Partner
          <select disabled={busy} value={partner?.id || ""} onChange={event => setParams(previous => { const next = new URLSearchParams(previous); next.set("partner", event.target.value); return next; })}>
            {partners.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>
        <div className="source-field"><span>Required CSV headers</span><code>{columns}</code><span className="source-hint">Include dob and last_mailed_date when required by the partner rules.</span></div>
        <div className="source-field"><span>CSV template</span><a href={"data:text/csv;charset=utf-8," + encodeURIComponent(columns + "\r\n")} download={(media ? "campaign-media" : seeds ? "sd-file-records" : "members") + "-template.csv"}>Download blank CSV template</a></div>
        {media && <div className="source-field"><span>Campaigns for this partner</span><span>{partner?.campaigns?.map(campaign => campaign.id + " / " + campaign.name).join(", ") || "No campaigns configured"}</span></div>}
        <label className="source-field source-file-field">Choose CSV file
          <input key={url} aria-label={media ? "Campaign media CSV" : seeds ? "SD file records CSV" : "Member population CSV"} type="file" accept=".csv" onChange={event => setFile(event.target.files?.[0] || null)} />
          {file && <span className="source-hint">Selected: {file.name}</span>}
        </label>
      </div>
      <div className="source-actions"><button type="button" disabled={busy || !file || !partner} onClick={() => void save()}>{busy ? "Uploading…" : "Upload draft"}</button></div>
      {message && <p className="source-message" role="status">{message}</p>}
    </div>
    <section className="source-list"><h3>Published and draft files</h3>
      {sources.length ? <div className="source-table-wrap"><table><thead><tr>{["Filename", "Version", "Rows", "Status", "Action"].map(heading => <th key={heading}>{heading}</th>)}</tr></thead>
        <tbody>{sources.map(source => <tr key={source.id}><td>{source.filename}</td><td>v{source.id}</td><td>{source.rows.toLocaleString()}</td><td><span className={`source-status ${source.status.toLowerCase()}`}>{source.status}</span></td><td>{source.status === "DRAFT" && <button type="button" disabled={busy} onClick={() => void save(source.id)}>Publish</button>}</td></tr>)}</tbody>
      </table></div> : <p className="source-empty">No files for this partner yet.</p>}
    </section>
  </section>;
}
