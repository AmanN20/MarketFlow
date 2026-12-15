import { useEffect, useMemo, useState } from "react";
import { Code2, Database, FileJson2, Plus, Send, ShieldCheck } from "lucide-react";
import "./WidgetRegistryPanel.css";

type Partner = { id: number; name: string; code?: string };
type Widget = { id:number; step:string; widget_key:string; name:string; category:string; stage_key:string; execution_mode:"PYTHON"|"SQL"|"JSON"; source_code:string; description:string; input_description:string; output_description:string; data_owner:string; settings_schema:Array<Record<string,unknown>>; settings:Record<string,unknown>; version:number; status:string; partner_id:number|null; partner_name:string };
type Draft = {widget_key:string;name:string;partner_id:number|null;stage_key:string;execution_mode:"PYTHON"|"SQL"|"JSON";source_code:string;description:string;input_description:string;output_description:string;data_owner:string;settings_schema:Array<Record<string,unknown>>;default_settings:Record<string,unknown>};
const STAGES = ["File standardisation","Validation","Address hygiene","NCOA move update","Media link","Universe assembly","Member matching","Prospect/member split","Global drops","State filter","Deduplication","Client suppression","SD file build","Selection","Spoken key","Fulfilment QC"];
const defaultSchema = '[\n  {"key":"threshold","label":"Threshold","field_type":"number"}\n]';
const defaultSettings = '{\n  "threshold": 10\n}';
const readyTemplates = [
  {id:"python_address_case",label:"Python · Normalize city and state",widget_key:"normalize_city_state",name:"Normalize City and State",stage_key:"Address hygiene",execution_mode:"PYTHON" as const,description:"Standardizes city and state casing before postal verification.",input_description:"Canonical candidate records",output_description:"Records with normalized city and state",data_owner:"MarketFlow",settings_schema:[],default_settings:{},source_code:'def transform(record, settings):\n    return {"city": upper(get(record, "city", "")), "state": upper(get(record, "state", ""))}'},
  {id:"python_zip_guard",label:"Python · Reject records missing ZIP",widget_key:"require_zip_code",name:"Required ZIP Check",stage_key:"Validation",execution_mode:"PYTHON" as const,description:"Rejects candidate records that do not contain a ZIP value.",input_description:"Canonical candidate records",output_description:"Records with ZIP values; missing ZIP records rejected",data_owner:"MarketFlow",settings_schema:[],default_settings:{},source_code:'def transform(record, settings):\n    return {"status": "REJECTED" if not get(record, "zip", "") else "PASSED", "reason_code": "MISSING_ZIP" if not get(record, "zip", "") else "CUSTOM_WIDGET_RULE"}'},
  {id:"sql_address_case",label:"MySQL-style SQL · Normalize city and state",widget_key:"sql_normalize_city_state",name:"SQL City and State Normalizer",stage_key:"Address hygiene",execution_mode:"SQL" as const,description:"Returns records with city and state values normalized to uppercase using a portable, read-only SELECT.",input_description:"Current candidate records in the records table",output_description:"Records with uppercase city and state",data_owner:"MarketFlow",settings_schema:[],default_settings:{},source_code:"SELECT record_id, UPPER(city) AS city, UPPER(state) AS state FROM records"},
  {id:"sql_zip_guard",label:"MySQL-style SQL · Keep five-character ZIPs",widget_key:"sql_require_zip5",name:"SQL ZIP Length Check",stage_key:"Validation",execution_mode:"SQL" as const,description:"Keeps records whose ZIP value contains five characters after trimming whitespace; omitted rows are rejected.",input_description:"Current candidate records in the records table",output_description:"Records with five-character ZIP values",data_owner:"MarketFlow",settings_schema:[],default_settings:{},source_code:"SELECT record_id FROM records WHERE zip IS NOT NULL AND LENGTH(TRIM(zip)) = 5"},
  {id:"json_zip_guard",label:"JSON · Reject records missing ZIP",widget_key:"json_require_zip_code",name:"JSON Required ZIP Check",stage_key:"Validation",execution_mode:"JSON" as const,description:"Uses a configurable JSON rule to reject records with a missing ZIP value.",input_description:"Canonical candidate records",output_description:"Records with ZIP values; missing ZIP records rejected",data_owner:"MarketFlow",settings_schema:[],default_settings:{},source_code:'[\n  {"action":"reject_if","field":"zip","operator":"blank","reason_code":"MISSING_ZIP"}\n]'},
  {id:"json_city_case",label:"JSON · Uppercase city and state",widget_key:"json_normalize_city_state",name:"JSON City and State Normalizer",stage_key:"Address hygiene",execution_mode:"JSON" as const,description:"Standardizes city and state casing before postal verification.",input_description:"Canonical candidate records",output_description:"Records with normalized city and state",data_owner:"MarketFlow",settings_schema:[],default_settings:{},source_code:'[\n  {"action":"uppercase","field":"city"},\n  {"action":"uppercase","field":"state"}\n]'},
];

export default function WidgetRegistryPanel({partners,isAdmin}:{partners:Partner[];isAdmin:boolean}) {
  const [widgets,setWidgets]=useState<Widget[]>([]);
  const [partnerId,setPartnerId]=useState<number|null>(null);
  const [filter,setFilter]=useState("ALL");
  const [search,setSearch]=useState("");
  const [editing,setEditing]=useState(false);
  const [mode,setMode]=useState<Draft["execution_mode"]>("JSON");
  const [selectedTemplate,setSelectedTemplate]=useState("");
  const [scope,setScope]=useState("global");
  const [widgetKey,setWidgetKey]=useState("");
  const [name,setName]=useState("");
  const [stage,setStage]=useState("Global drops");
  const [description,setDescription]=useState("");
  const [inputs,setInputs]=useState("Candidate records");
  const [outputs,setOutputs]=useState("Updated records");
  const [owner,setOwner]=useState("MarketFlow");
  const [schema,setSchema]=useState(defaultSchema);
  const [defaults,setDefaults]=useState(defaultSettings);
  const [source,setSource]=useState("[]");
  const [busy,setBusy]=useState(false);
  const [notice,setNotice]=useState("");
  const [error,setError]=useState("");
  const headers={Authorization:`Bearer ${sessionStorage.getItem("mf_token")||""}`,"Content-Type":"application/json"};

  async function refresh() {
    const response=await fetch("/api/v1/widget-registry",{headers});
    const body=await response.json();
    if(!response.ok) throw new Error(body.detail||"Could not load custom widgets.");
    setWidgets(body);
  }
  useEffect(()=>{void refresh().catch(reason=>setError(reason.message));},[]);
  useEffect(()=>{if(!partnerId&&partners.length)setPartnerId(partners[0].id);},[partners,partnerId]);

  const filtered=useMemo(()=>widgets.filter(widget=>
    (filter==="ALL"||widget.execution_mode===filter)&&
    (!search||`${widget.name} ${widget.widget_key} ${widget.description}`.toLowerCase().includes(search.toLowerCase()))&&
    (isAdmin||widget.partner_id===null||widget.partner_id===partnerId)
  ),[widgets,filter,search,isAdmin,partnerId]);
  const counts={total:widgets.length,published:widgets.filter(widget=>widget.status==="PUBLISHED").length,drafts:widgets.filter(widget=>widget.status==="DRAFT").length};

  function reset() {
    setEditing(true);setWidgetKey("");setName("");setStage("Global drops");setDescription("");setInputs("Candidate records");setOutputs("Updated records");setOwner("MarketFlow");setSchema(defaultSchema);setDefaults(defaultSettings);setMode("JSON");setSource("[]");setSelectedTemplate("");setScope(isAdmin?"global":String(partnerId||""));setError("");setNotice("");
  }
  function loadDraft(widget:Widget) {
    setEditing(true);setWidgetKey(widget.widget_key);setName(widget.name);setStage(widget.stage_key);setDescription(widget.description);setInputs(widget.input_description);setOutputs(widget.output_description);setOwner(widget.data_owner);setSchema(JSON.stringify(widget.settings_schema,null,2));setDefaults(JSON.stringify(widget.settings,null,2));setMode(widget.execution_mode);setSource(widget.source_code);setSelectedTemplate("");setScope(widget.partner_id===null?"global":String(widget.partner_id));setPartnerId(widget.partner_id||partnerId);setError("");setNotice("");
  }
  function applyTemplate(id:string) {
    setSelectedTemplate(id);
    const template=readyTemplates.find(item=>item.id===id);
    if(!template)return;
    setWidgetKey(template.widget_key);setName(template.name);setStage(template.stage_key);setMode(template.execution_mode);
    setDescription(template.description);setInputs(template.input_description);setOutputs(template.output_description);setOwner(template.data_owner);
    setSchema(JSON.stringify(template.settings_schema,null,2));setDefaults(JSON.stringify(template.default_settings,null,2));setSource(template.source_code);
    setError("");setNotice(`${template.label} template loaded. Review it, then validate and save the draft.`);
  }
  function updateMode(next:Draft["execution_mode"]) {setMode(next);setSelectedTemplate("");setSource(next==="JSON"?"[]":next==="SQL"?"SELECT record_id FROM records":"def transform(record, settings):\n    return {}")}
  function parseJson(value:string,label:string) {try{return JSON.parse(value);}catch{throw new Error(`${label} must contain valid JSON.`);}}
  function payload():Draft {
    const target=scope==="global"?null:Number(scope);
    if(!isAdmin&&(!partnerId||!Number.isInteger(partnerId)))throw new Error("Select a partner first.");
    return {widget_key:widgetKey.trim(),name:name.trim(),partner_id:isAdmin?target:partnerId,stage_key:stage,execution_mode:mode,source_code:source,description,input_description:inputs,output_description:outputs,data_owner:owner,settings_schema:parseJson(schema,"Settings schema"),default_settings:parseJson(defaults,"Default settings")};
  }
  async function validate() {
    setBusy(true);setError("");setNotice("");
    try{const data=payload();const response=await fetch("/api/v1/widget-registry/validate",{method:"POST",headers,body:JSON.stringify({execution_mode:data.execution_mode,source_code:data.source_code,settings_schema:data.settings_schema,default_settings:data.default_settings})});const body=await response.json();if(!response.ok)throw new Error(body.detail||"Widget validation failed.");setNotice(body.message);}
    catch(reason){setError(reason instanceof Error?reason.message:"Widget validation failed.");}finally{setBusy(false);}
  }
  async function saveDraft() {
    setBusy(true);setError("");setNotice("");
    try{const response=await fetch("/api/v1/widget-registry",{method:"POST",headers,body:JSON.stringify(payload())});const body=await response.json();if(!response.ok)throw new Error(body.detail||"Could not save widget draft.");await refresh();setNotice(`${body.name} v${body.version} saved as draft.`);setEditing(false);}
    catch(reason){setError(reason instanceof Error?reason.message:"Could not save widget draft.");}finally{setBusy(false);}
  }
  async function publish(widget:Widget) {
    setBusy(true);setError("");setNotice("");
    try{const response=await fetch(`/api/v1/widget-registry/${widget.id}/publish`,{method:"POST",headers});const body=await response.json();if(!response.ok)throw new Error(body.detail||"Could not publish widget.");await refresh();setNotice(`${body.name} v${body.version} published and available in Pipeline Designer.`);}
    catch(reason){setError(reason instanceof Error?reason.message:"Could not publish widget.");}finally{setBusy(false);}
  }
  const Icon=mode==="PYTHON"?Code2:mode==="SQL"?Database:FileJson2;

  return <main className="wr-page">
    <header className="wr-heading"><div><h2>Widget Registry</h2><p>Create reusable partner-specific pipeline stages using safe Python expressions, read-only SQL, or JSON rules.</p></div><button className="pd-primary" onClick={reset}><Plus size={15}/> Create custom widget</button></header>
    <section className="wr-summary"><div><small>Total widgets</small><strong>{counts.total}</strong></div><div><small>Published</small><strong className="wr-green">{counts.published}</strong></div><div><small>Drafts</small><strong className="wr-orange">{counts.drafts}</strong></div></section>
    {isAdmin?<label className="wr-partner">Partner scope<select value={scope} onChange={event=>setScope(event.target.value)}><option value="global">Global widget</option>{partners.map(partner=><option key={partner.id} value={partner.id}>{partner.name}{partner.code?` (${partner.code})`:""}</option>)}</select></label>:partners.length>1&&<label className="wr-partner">Partner<select value={partnerId||""} onChange={event=>setPartnerId(Number(event.target.value)||null)}>{partners.map(partner=><option key={partner.id} value={partner.id}>{partner.name}{partner.code?` (${partner.code})`:""}</option>)}</select></label>}
    {editing&&<section className="wr-panel"><div className="wr-panel-title"><div><h3>Widget Builder</h3><p>Save a draft, validate it on a sample row, then publish it for Pipeline Designer.</p></div><button onClick={()=>setEditing(false)}>Close builder</button></div>
      <label className="wr-full">Ready-made template<select value={selectedTemplate} onChange={event=>applyTemplate(event.target.value)}><option value="">Choose a Python, SQL, or JSON template</option>{readyTemplates.map(template=><option key={template.id} value={template.id}>{template.label}</option>)}</select><small>Choosing a template fills in the widget name, key, stage, description, settings, and code. You can review or edit the generated draft before saving.</small></label>
      <div className="wr-grid wr-grid-four"><label>Widget key *<input value={widgetKey} onChange={event=>setWidgetKey(event.target.value.toLowerCase().replace(/[^a-z0-9_]/g,"_"))} placeholder="partner_quality_gate"/></label><label>Display name *<input value={name} onChange={event=>setName(event.target.value)} placeholder="Partner Quality Gate"/></label><label>Pipeline stage<select value={stage} onChange={event=>setStage(event.target.value)}>{STAGES.map(value=><option key={value}>{value}</option>)}</select></label><label>Execution mode<select value={mode} onChange={event=>updateMode(event.target.value as Draft["execution_mode"])}><option value="JSON">JSON rules</option><option value="PYTHON">Safe Python</option><option value="SQL">Read-only SQL</option></select></label></div>
      <div className="wr-code-help"><strong><Icon size={16}/> {mode==="PYTHON"?"Safe Python expression":""}{mode==="SQL"?"Read-only SQL":""}{mode==="JSON"?"JSON rule builder":""}</strong><p>{mode==="PYTHON"?"Define transform(record, settings) and return a dictionary of field updates. Imports, loops, file access, and arbitrary Python execution are blocked.":mode==="SQL"?"Use one read-only SELECT query against the current records table. The runtime uses a restricted in-memory SQL sandbox; it does not connect to a MySQL server. The starter queries use syntax compatible with MySQL and the sandbox.":"Use set, uppercase, lowercase, trim, and reject_if actions. Rules are validated before they can be published."}</p>{mode==="PYTHON"&&<p>Safe helpers: get, lower, upper, trim, contains, starts_with, ends_with, coalesce, to_string, to_number, length.</p>}{mode==="SQL"&&<p>Available columns include record_id, first_name, last_name, address_1, address_2, city, state, zip, dob, last_mailed_date and key_code.</p>}</div>
      <div className="wr-grid wr-grid-three"><label>Inputs<input value={inputs} onChange={event=>setInputs(event.target.value)}/></label><label>Outputs<input value={outputs} onChange={event=>setOutputs(event.target.value)}/></label><label>Data owner<input value={owner} onChange={event=>setOwner(event.target.value)}/></label></div>
      <label className="wr-full">Description<input value={description} onChange={event=>setDescription(event.target.value)} placeholder="What this widget does…"/></label>
      <div className="wr-grid wr-grid-code"><label>Settings schema JSON<textarea spellCheck={false} value={schema} onChange={event=>setSchema(event.target.value)}/></label><label>Default settings JSON<textarea spellCheck={false} value={defaults} onChange={event=>setDefaults(event.target.value)}/></label></div>
      <label className="wr-full">{mode} code<textarea className="wr-editor" spellCheck={false} value={source} onChange={event=>setSource(event.target.value)}/></label>
      <div className="wr-actions"><button disabled={busy} onClick={()=>void validate()}><ShieldCheck size={14}/> Validate safely</button><button className="pd-primary" disabled={busy||!widgetKey||!name} onClick={()=>void saveDraft()}><Plus size={14}/> Save widget draft</button></div>
      {error&&<p className="wr-error" role="alert">{error}</p>}{notice&&<p className="wr-notice" role="status">{notice}</p>}
    </section>}
    <section className="wr-panel"><div className="wr-catalog-head"><div><h3>Custom widget catalog ({filtered.length})</h3><p>Published versions can be added to a pipeline at their configured stage.</p></div><div className="wr-filters"><input value={search} onChange={event=>setSearch(event.target.value)} placeholder="Search widgets"/><select value={filter} onChange={event=>setFilter(event.target.value)}><option value="ALL">All modes</option><option value="JSON">JSON</option><option value="PYTHON">Python</option><option value="SQL">SQL</option></select></div></div>
      {filtered.length?<div className="wr-cards">{filtered.map(widget=><article className="wr-card" key={widget.id}><div className="wr-card-top"><span>{widget.stage_key}</span><span className={widget.status==="PUBLISHED"?"wr-status-published":"wr-status-draft"}>{widget.status}</span></div><h4>{widget.name}</h4><code>{widget.widget_key} · v{widget.version}</code><p>{widget.description||"No description provided."}</p><div className="wr-card-meta"><span>{widget.execution_mode}</span><span>{widget.partner_name}</span><span>{widget.data_owner}</span></div><details><summary>View code</summary><pre>{widget.source_code}</pre></details><div className="wr-card-actions">{widget.status==="DRAFT"&&<><button onClick={()=>loadDraft(widget)}>Edit as new version</button><button disabled={busy} className="pd-primary" onClick={()=>void publish(widget)}><Send size={13}/> Publish</button></>}</div></article>)}</div>:<p className="wr-empty">No custom widgets yet. Create a draft to add a reusable custom stage.</p>}
    </section>
    {error&&!editing&&<p className="wr-error" role="alert">{error}</p>}{notice&&!editing&&<p className="wr-notice" role="status">{notice}</p>}
  </main>;
}
