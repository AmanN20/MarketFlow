import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";

type Flags = {state_mode?:string; states?:string[]; ncoa_months?:number|null};
type Version = {id:number|null;published_id:number|null;status:string;flags:Flags};

export default function ClientInstructionsPanel({partners}:{partners:{id:number;name:string}[]}) {
  const [params,setParams]=useSearchParams();
  const partner=partners.find(p=>p.id===Number(params.get("partner")))||partners[0];
  return <section className="pd"><h2>Client special instructions</h2>
    <label>Partner <select value={partner?.id||""} onChange={e=>setParams(prev=>{const next=new URLSearchParams(prev);next.set("partner",e.target.value);return next;})}>{partners.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
    {partner && <Editor key={partner.id} partner={partner.id}/>}</section>;
}
function Editor({partner}:{partner:number}) {
  const [version,setVersion]=useState<Version|null>(null);
  const [stateCodes,setCodes]=useState("");
  const [message,setMessage]=useState("");
  const [busy,setBusy]=useState(false);
  const url="/api/v1/client-instructions/"+partner;
  const headers={Authorization:"Bearer "+sessionStorage.getItem("mf_token"),"Content-Type":"application/json"};
  useEffect(()=>{const abort=new AbortController();fetch(url,{headers,signal:abort.signal}).then(async r=>{
    if(!r.ok) throw Error("Could not load instructions.");const v=await r.json();setVersion(v);setCodes((v.flags.states||[]).join(", "));
  }).catch(e=>{if(e.name!=="AbortError")setMessage(e.message);});return ()=>abort.abort();},[url]);
  function update(flags:Flags){if(version)setVersion({...version,flags:{...version.flags,...flags}});}
  async function save(action:string) {
    if(!version)return;setBusy(true);
    try {
      const r=await fetch(url+"/"+action,{method:"POST",headers,body:JSON.stringify({...version.flags,base_id:version.id,states:stateCodes.toUpperCase().split(/[\s,]+/).filter(Boolean)})});
      const v=await r.json();if(!r.ok)throw Error(typeof v.detail==="string"?v.detail:"Check the state codes and move window.");setVersion(v);setMessage(action==="draft"?"Draft saved.":"Instructions published for new runs.");
    }catch(e){setMessage((e as Error).message);}finally{setBusy(false);}
  }
  return <div className="pd-inspector">{version && <><p>Published version: {version.published_id||"None"}. New runs use the latest published instructions.</p>
    <label>State Filter stage<select value={version.flags.state_mode||"pipeline"} onChange={e=>update({state_mode:e.target.value})}><option value="pipeline">Use pipeline settings</option><option value="disabled">Skip this state filter</option><option value="include">Keep listed states</option><option value="exclude">Exclude listed states</option></select></label>
    {["include","exclude"].includes(version.flags.state_mode||"") && <label>State codes, separated by commas<input value={stateCodes} onChange={e=>setCodes(e.target.value)}/></label>}
    <label>Move-update history in months<input type="number" min="1" max="120" placeholder="Use all published moves" value={version.flags.ncoa_months??""} onChange={e=>update({ncoa_months:e.target.value?Number(e.target.value):null})}/></label>
    <p>These instructions apply when the corresponding stages are on the canvas. Campaign target-state filters and selected suppression lists remain in effect.</p>
    <div className="pd-actions"><button disabled={busy} onClick={()=>save("draft")}>Save draft</button><button className="pd-primary" disabled={busy} onClick={()=>save("publish")}>Publish instructions</button></div></>}
    <p role="status">{message}</p></div>;
}
