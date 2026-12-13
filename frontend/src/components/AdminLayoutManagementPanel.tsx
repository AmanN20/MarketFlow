import { FormEvent, useEffect, useState } from "react";
import { CheckCircle2, FileCog } from "lucide-react";
import { useSearchParams } from "react-router-dom";

type Checks = {filename_pattern:string; delimiter:string; encoding:string; expected_columns:number; max_size_mb:number};
type Layout = {id:number;display_name:string;partner_id:number;partner_name:string;version:number;file_format:string;column_map:Record<string,string>;intake?:Checks};
type Partner = {id:number;name:string};
const defaults:Checks={filename_pattern:"*.csv",delimiter:",",encoding:"utf-8-sig",expected_columns:1,max_size_mb:25};

export default function AdminLayoutManagementPanel() {
  const [params,setParams]=useSearchParams();
  const [partners,setPartners]=useState<Partner[]>([]);
  const [layouts,setLayouts]=useState<Layout[]>([]);
  const [format,setFormat]=useState("CSV");
  const [checks,setChecks]=useState<Checks>(defaults);
  const [mapping,setMapping]=useState<[string,string][]>([]);
  const [error,setError]=useState("");
  const [message,setMessage]=useState("");
  const [busy,setBusy]=useState(false);
  const partner=partners.find(p=>p.id===Number(params.get("partner"))) || partners[0];
  const current=layouts.find(l=>l.partner_id===partner?.id);
  const headers=()=>({Authorization:"Bearer "+sessionStorage.getItem("mf_token")});
  async function refresh(){
    const [p,l]=await Promise.all([fetch("/api/v1/partners",{headers:headers()}),fetch("/api/v1/partners/layouts",{headers:headers()})]);
    if(!p.ok||!l.ok) throw Error("Could not load partner layouts.");
    setPartners(await p.json());setLayouts(await l.json());
  }
  function load(layout?:Layout){
    const fmt=layout?.file_format||"CSV";
    setFormat(fmt);setMapping(Object.entries(layout?.column_map||{}));
    setChecks(layout?.intake||{...defaults,filename_pattern:"*."+fmt.toLowerCase(),expected_columns:Math.max(1,Object.keys(layout?.column_map||{}).length)});
  }
  useEffect(()=>{refresh().catch(e=>setError(e.message));},[]);
  useEffect(()=>{load(current);setError("");},[current,partner?.id]);
  async function publish(e:FormEvent){
    e.preventDefault();if(!partner)return;
    setError("");setMessage("");setBusy(true);
    try{
      const fields=mapping.map(([source,target])=>[source.trim(),target.trim()]);
      if(new Set(fields.map(([source])=>source.toLowerCase())).size!==fields.length)throw Error("Each source column must have a unique name.");
      const columnMap=Object.fromEntries(fields);
      const r=await fetch("/api/v1/partners/"+partner.id+"/layout",{method:"PUT",headers:{...headers(),"Content-Type":"application/json"},
        body:JSON.stringify({file_format:format,column_map_json:columnMap,intake:{...checks,expected_columns:Math.max(checks.expected_columns,fields.length)}})});
      const data=await r.json();if(!r.ok)throw Error(typeof data.detail==="string"?data.detail:"Check the column mapping.");
      await refresh();setMessage("Published "+data.display_name+".");
    }catch(err){setError(err instanceof Error?err.message:"Could not publish layout.");}finally{setBusy(false);}
  }
  return <section style={panelStyle}><div style={sectionHeader}><div><h2 style={h2Style}>Widget 1 - File upload</h2>
    <p style={descriptionStyle}>Map the partner file headers and publish the layout. Upload the mailing file and start its run in Pipeline Designer.</p></div><FileCog/></div>
    <form onSubmit={publish}><fieldset disabled={busy} style={{border:0,padding:0}}><div style={formGrid}>
      <label style={labelStyle}>Partner<select style={inputStyle} value={partner?.id||""} onChange={e=>{setMessage("");setParams(prev=>{const next=new URLSearchParams(prev);next.set("partner",e.target.value);return next;});}}>{partners.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      <label style={labelStyle}>Copy settings from a published layout<select style={inputStyle} value="" onChange={e=>load(layouts.find(l=>String(l.id)===e.target.value))}><option value="">Choose layout</option>{layouts.map(l=><option key={l.id} value={l.id}>{l.partner_name} / {l.display_name}</option>)}</select></label>
    </div><p>{current?"Current published layout: "+current.display_name:"No published layout for this partner."}</p>
    <h3>Column mapping</h3><p style={descriptionStyle}>Enter the header exactly as it appears in the partner file and choose the field it supplies.</p>
    {mapping.map(([source,target],i)=><div key={i} style={{...formGrid,marginBottom:8}}>
      <label style={labelStyle}>File header<input required style={inputStyle} value={source} onChange={e=>setMapping(mapping.map((pair,j)=>j===i?[e.target.value,target]:pair))}/></label>
      <label style={labelStyle}>Standard field<input required list="layout-standard-fields" style={inputStyle} value={target} onChange={e=>setMapping(mapping.map((pair,j)=>j===i?[source,e.target.value]:pair))}/></label>
      <button type="button" onClick={()=>setMapping(mapping.filter((_,j)=>j!==i))}>Remove mapping</button></div>)}
    <datalist id="layout-standard-fields">{["first_name","last_name","address_1","address_2","city","state","zip","dob","partner_customer_id","last_mailed_date"].map(v=><option key={v} value={v}/>)}</datalist>
    <p><button type="button" onClick={()=>setMapping([...mapping,["",""]])}>Add column mapping</button></p>
    <button type="submit" disabled={!partner} style={primaryButtonStyle}><CheckCircle2 size={14}/> Publish file layout</button>
    </fieldset></form>{error&&<p role="alert" style={errorStyle}>{error}</p>}{message&&<p role="status" style={messageStyle}>{message}</p>}</section>;
}

const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const sectionHeader: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start" };
const h2Style: React.CSSProperties = { margin: 0, fontSize: 17, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: "5px 0 0", color: "#475569", fontSize: 13, lineHeight: 1.45 };
const formGrid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12 };
const labelStyle: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const inputStyle: React.CSSProperties = { width: "100%", boxSizing: "border-box", padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, background: "#FFFFFF", color: "#0F172A", fontSize: 13 };
const buttonBase = { display: "inline-flex", alignItems: "center", gap: 6, borderRadius: 5, padding: "7px 11px", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const primaryButtonStyle: React.CSSProperties = { ...buttonBase, border: "1px solid #162623", background: "#162623", color: "#F6F4E8" };
const errorStyle: React.CSSProperties = { padding: 10, borderRadius: 5, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", fontSize: 12.5 };
const messageStyle: React.CSSProperties = { padding: 10, background: "#DCFCE7", border: "1px solid #86EFAC", color: "#166534", borderRadius: 5, fontSize: 12.5 };
