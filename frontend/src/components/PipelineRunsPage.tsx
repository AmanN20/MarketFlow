import { useEffect, useState } from "react";
import PartnerFileUploadPanel from "./PartnerFileUploadPanel";
import "./PipelineRunsPage.css";

type Partner = {id:number; code:string; name:string};
type PipelineVersion = {id:number; version_number:number; name:string; status:string; steps:string[];stage_settings?:Record<string,Record<string,unknown>>};

export default function PipelineRunsPage({partners,onRunCreated}:{partners:Partner[];onRunCreated:(id:string)=>void}) {
  const [partnerId,setPartnerId]=useState(0);
  const [versions,setVersions]=useState<PipelineVersion[]>([]);
  const [history,setHistory]=useState<PipelineVersion[]>([]);
  const [versionId,setVersionId]=useState(0);
  const [error,setError]=useState("");
  const [loading,setLoading]=useState(false);
  const partner=partners.find(item=>item.id===partnerId);
  useEffect(()=>{if(!partnerId&&partners.length)setPartnerId(partners[0].id);},[partners,partnerId]);
  useEffect(()=>{
    if(!partnerId)return;
    setVersionId(0);setVersions([]);setHistory([]);setLoading(true);
    const headers={Authorization:`Bearer ${sessionStorage.getItem("mf_token")||""}`};
    fetch(`/api/v1/pipelines/${partnerId}/versions`,{headers}).then(async response=>{
      const body=await response.json();if(!response.ok)throw new Error(body.detail||"Could not load pipeline versions.");
      const all=body as PipelineVersion[];const published=all.filter(version=>version.status==="PUBLISHED");
      setHistory(all);setVersions(published);setError("");
    }).catch(reason=>{setVersions([]);setVersionId(0);setError(reason instanceof Error?reason.message:"Could not load pipeline versions.");}).finally(()=>setLoading(false));
  },[partnerId]);
  const selected=versions.find(version=>version.id===versionId);
  const campaignId=selected?.stage_settings?.MEDIA_LINK?.campaign_id ?? selected?.stage_settings?.STATE_FILTER?.campaign_id;
  const campaignIds=typeof campaignId==="number"?[campaignId]:undefined;
  return <section className="pr-page">
    <header className="pr-header"><h2>Pipeline versions & runs</h2><p>Select a published pipeline version, then upload a partner file or choose one from the configured S3 landing folder.</p></header>
    <div className="pr-selectors">
      <label className="pr-field">Partner<select value={partnerId||""} onChange={event=>setPartnerId(Number(event.target.value))}><option value="">Select partner</option>{partners.map(item=><option key={item.id} value={item.id}>{item.name} ({item.code})</option>)}</select></label>
      <label className="pr-field">Published pipeline version<select value={versionId||""} onChange={event=>setVersionId(Number(event.target.value))} disabled={!partnerId||loading||versions.length===0}><option value="">{loading?"Loading published versions…":"Select a published version"}</option>{versions.map(version=><option key={version.id} value={version.id}>{version.name}</option>)}</select></label>
    </div>
    {partner&&<>
      {selected&&<div className="pr-version-summary"><strong>Selected: {selected.name}</strong><div>Stages: {selected.steps.join(" → ")}</div></div>}
      {history.length>0&&<details className="pr-history"><summary>Pipeline version history ({history.length})</summary><ul>{history.slice().reverse().map(version=><li key={version.id}>{version.name} · {version.status}</li>)}</ul></details>}
      {loading&&<p role="status">Loading published pipeline versions…</p>}
      {error&&<p role="alert">{error}</p>}
      {!loading&&versions.length===0&&!error&&<p>No published pipeline versions are available for this partner. Publish a version in Pipeline Designer first.</p>}
      {!loading&&versions.length>0&&!selected&&<p className="pr-hint">Select a published pipeline version to load the run form.</p>}
      {selected&&<PartnerFileUploadPanel key={`${partner.id}-${selected.id}`} fixedPartnerId={partner.id} allowedCampaignIds={campaignIds} pipelineVersionId={selected.id} onRunCreated={onRunCreated}/>}
    </>}
  </section>;
}
