import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

type Source = { id: number; filename: string; rows: number; status: string };
export default function MemberPopulationPanel({partners,media=false,seeds=false}: {media?:boolean;seeds?:boolean;partners: {id:number;name:string;campaigns?:{id:number;name:string}[]}[]}) {
  const [params,setParams] = useSearchParams();
  const partner = partners.find(p=>p.id===Number(params.get("partner"))) || partners[0];
  const [sources,setSources] = useState<Source[]>([]);
  const [file,setFile] = useState<File|null>(null);
  const [message,setMessage] = useState("");
  const [busy,setBusy] = useState(false);
  const url = "/api/v1/config-files/"+(media?"media-links":seeds?"seed-addresses":"member-populations")+"/"+partner?.id;
  const columns = media?"campaign_id,media_code,package_code,offer_code":seeds?"first_name,last_name,address_1,city,state,zip":"member_id,product_code,first_name,last_name,address_1,city,state,zip";
  const headers = {Authorization:"Bearer "+sessionStorage.getItem("mf_token")};
  useEffect(()=>{
    const controller=new AbortController();
    setSources([]); setMessage(""); setFile(null);
    if(partner) fetch(url,{headers,signal:controller.signal}).then(async r=>{
      if(!r.ok) throw Error("Could not load member files.");
      setSources(await r.json());
    }).catch(e=>{if(e.name!=="AbortError") setMessage(e.message);});
    return ()=>controller.abort();
  },[url]);
  async function save(id?:number) {
    const body=new FormData();
    if(!id && !file) return;
    if(file) body.append("file",file);
    setBusy(true); setMessage("");
    try {
      const r=await fetch(id?url+"/"+id+"/publish":url,{method:"POST",headers,body:id?undefined:body});
      const result=await r.json();
      if(!r.ok) throw Error(typeof result.detail==="string"?result.detail:"Unable to save member file.");
      setSources(prev=>[result,...prev.filter(s=>s.id!==result.id)]);
      setMessage(id?"Published. This version is available in the pipeline designer.":"Draft uploaded. Review its filename and row count before publishing.");
    } catch(e){setMessage((e as Error).message);} finally{setBusy(false);}
  }
  return <section className="pd"><h2>{media?"Campaign media links":seeds?"SD file records":"Member populations"}</h2><p>{media?"Choose campaigns created in the Campaign portal. Include one row per campaign with its media code, mailing package and offer.":seeds?"Upload controlled SD mailing addresses for this partner. Published SD records are added at run intake, evaluated by each pipeline filter, and included in the final mail file only if they pass. In Widget 14, select the SD file, set the maximum records, and choose how often to place a passing SD record in the output.":"Upload customer product holdings with one row per member and product. A member can have multiple rows for multiple products. In Universe assembly, matching owners of the campaign product are excluded; other-product owners can be added under the configured limit."}</p>
    <label>Partner <select disabled={busy} value={partner?.id||""} onChange={e=>setParams(prev=>{const next=new URLSearchParams(prev);next.set("partner",e.target.value);return next;})}>{partners.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
    <p>Required CSV headers</p><code>{columns}</code><p><a href={"data:text/csv;charset=utf-8,"+encodeURIComponent(columns+"\r\n")} download={(media?"campaign-media":seeds?"sd-file-records":"members")+"-template.csv"}>Download blank CSV template</a></p>
    {media?<p>Campaign IDs for this partner: {partner?.campaigns?.map(c=>c.id+" / "+c.name).join(", ")||"No campaigns configured"}</p>:<p>Include dob and last_mailed_date when required by the partner rules.</p>}
    <input key={url} aria-label={media?"Campaign media CSV":seeds?"SD file records CSV":"Member population CSV"} type="file" accept=".csv" onChange={e=>setFile(e.target.files?.[0]||null)}/>
    <button disabled={busy||!file||!partner} onClick={()=>save()}>Upload draft</button>
    <p role="status">{message}</p>
    {sources.length ? <table><thead><tr>{["Filename","Version","Rows","Status",""].map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>{sources.map(s=><tr key={s.id}><td>{s.filename}</td><td>{s.id}</td><td>{s.rows}</td><td>{s.status}</td><td>{s.status==="DRAFT"&&<button disabled={busy} onClick={()=>save(s.id)}>Publish</button>}</td></tr>)}</tbody></table> : <p>No files for this partner.</p>}
  </section>;
}
