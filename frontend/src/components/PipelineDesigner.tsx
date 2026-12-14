import { useSearchParams } from "react-router-dom";
import { useEffect, useState, type MouseEvent } from "react";
import { Background, Controls, MarkerType, MiniMap, Position, ReactFlow, type Node, type Edge } from "@xyflow/react";
import { ArrowDown, ArrowUp, Check, ChevronDown, Database, Filter, GitBranch, Layers, ListFilter, Pause, Play, Search, Settings2, Trash2, Upload, Users } from "lucide-react";
import WidgetInspector, { Widget, Configuration, Settings } from "./WidgetInspector";
import "@xyflow/react/dist/style.css";
import PartnerFileUploadPanel from "./PartnerFileUploadPanel";
import "./PipelineDesigner.css";

const sources: Record<string, string> = {
  FILE_STANDARDISATION: "Uses the published file layout pinned at Intake to rename partner columns and emit a canonical FMG CSV before validation.",
  MEDIA_LINK: "Uses the campaign selected for this pipeline and tags every record with its generated campaign code and offer code.",
  POST_AUDIT: "After NCOA move updates, apply any after-cleaning rules from the active client rules automatically. CASS handles address deliverability checks and ZIP+4.",
  SEED_BUILD: "Add controlled SD records to verify the mail file and pipeline filters. Upload and publish your partner's SD CSV, then choose the number of records and their spacing. SD records enter before filtering; rejected records remain in the rejects output and only passing records enter the mail file.",
  SPOKEN_KEY: "Generate a unique spoken key for every record and include it in the output CSV files.",
  FULFILMENT_QC: "Checks the final mail count, required key fields, and output structure. Issues pause the run for review before output is delivered.",
  UNIVERSE: "Combines incoming prospects with the selected product-holdings file. Widget 8 uses the configured match key to remove campaign-product owners and keep other-product customers up to this stage’s record limit.",
  STATE_FILTER: "Widget 11 uses the target states from the campaign selected for the run. Records outside those states are removed automatically.",
  INTAKE: "Widget 1 checks the filename, size and file structure against the published partner layout before starting the run.",
  VALIDATION: "Widget 3 validates incoming records using the selected partner-specific Client rules version.",
  HYGIENE: "Widget 4 cleans and standardizes address text, street types, directions, units, and spacing before the postal lookup.",
  CASS: "Checks each cleaned address against the CASS reference pinned for this run. A match can correct the address and adds ZIP+4; unverified or explicitly undeliverable addresses are kept out of the mailing file.",
  NCOA: "Matches cleaned names and prior addresses against the pinned NCOA mover data. When a person is found, updates their address, city, state and ZIP+4 to the new deliverable address.",
  MEMBER_MATCH: "Uses the published matching rules configured by the admin to compare records with FMG member holdings. Campaign-product owners are removed; other-product members remain eligible.",
  PROSPECT_SPLIT: "Removes existing customers and policyholders identified by the earlier member merge and matching stages. Only prospects continue to the mailing file.",
  DEDUPLICATION: "Uses the published matching rules configured for Member Match to find duplicate records in this file, keeps the most complete copy, and removes the other copies. It also checks for records already mailed for this campaign.",
  TOLERANCE: "Uses the partner-specific threshold rules version selected here to check recorded rejection and change rates. A stop threshold sends the run for review.",
  SUPPRESSION: "Applies required deceased and do-not-mail safeguards, plus the published suppression lists selected here.",
  CLIENT_SUPPRESSION: "Removes records matching this partner's published opt-out, do-not-mail, and just-in-time suppression files.",
  SELECTION: "Applies campaign quantity, control group and published scoring settings.",
  OUTPUT: "Writes the final mailing file and the rejects file with reasons.",
};
const widgetDependencies: Record<string, string[]> = {
  CASS: ["HYGIENE"], NCOA: ["HYGIENE"], POST_AUDIT: ["NCOA"],
  UNIVERSE: ["MEMBER_MATCH", "PROSPECT_SPLIT"], PROSPECT_SPLIT: ["MEMBER_MATCH"],
  FULFILMENT_QC: ["SPOKEN_KEY"],
};
type Stage = {name: string; operations: string[]};
function mediaCampaignSelection(settings: Settings | undefined): number[] | undefined {
  if (typeof settings?.campaign_id === "number") return [settings.campaign_id];
  if (settings?.campaign_ids !== undefined) return settings.campaign_ids.length === 1 ? settings.campaign_ids : [];
  return undefined;
}
type Plan = {stages: Stage[]; required_steps: string[]; skipped_steps: string[]; library: Widget[]; widgets: Record<string,number>; stage_settings:Record<string,Settings>; configuration:Configuration; id:number|null; published_id:number|null; status:string; steps:string[]; member_action:string};
const icons:Record<string,typeof Filter> = {Intake:Upload, "Rules & hygiene":Settings2, "Address hygiene":Settings2, Matching:Users, Suppression:Filter, "Selection & build":ListFilter, Output:Database};
type Partner = {id: number; name: string; layout?: {version: number} | null};

export default function PipelineDesigner({partners, onRunCreated,onConfigure}: {onConfigure:(tab:string)=>void; partners: Partner[]; onRunCreated: (id: string) => void}) {
  const [params,setParams]=useSearchParams();
  const chosen=Number(params.get("partner"));
  function choose(id:number){setParams(previous=>{const next=new URLSearchParams(previous);next.set("partner",String(id));return next;});}
  const partner = partners.find(p => p.id === chosen) ?? partners[0];
  return <section className="pd"><div className="pd-title"><div className="pd-symbol"><GitBranch/></div><div><h2>Pipeline Designer</h2><p>Configure and publish a mailing workflow for each partner.</p></div></div><label className="pd-partner">Partner <select value={partner?.id ?? ""} onChange={e => choose(Number(e.target.value))}>
    {partners.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
  </select></label>{partner ? <Editor onConfigure={onConfigure} key={partner.id} partner={partner} onRunCreated={onRunCreated}/> : <p>Add a partner to design a pipeline.</p>}</section>;
}

function Editor({partner, onRunCreated,onConfigure}: {onConfigure:(tab:string)=>void; partner: Partner; onRunCreated: (id: string) => void}) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [selected, select] = useState("INTAKE");
  const [inspected, inspect] = useState<number | null>(null);
  const [presetName,setPresetName]=useState("");
  const [search, searchFor] = useState("");
  const [history, setHistory] = useState<Pick<Plan,"id"|"status"|"steps"|"member_action"|"stage_settings"|"skipped_steps">[]>([]);
  const [versionToView,setVersionToView]=useState("");
  const [message, report] = useState("");
  const [busy, setBusy] = useState(false);
  const [dirty, markDirty] = useState(false);
  const url = "/api/v1/pipelines/" + partner.id;
  const headers = {Authorization: "Bearer " + sessionStorage.getItem("mf_token"), "Content-Type": "application/json"};
  async function refreshPipelineConfiguration() {
    try {
      const response = await fetch(url, {headers});
      if (!response.ok) throw Error("Could not refresh partner configuration.");
      const latest: Plan = await response.json();
      setPlan(current => current ? {...current, configuration: latest.configuration} : latest);
      report("Published partner lists refreshed.");
    } catch (error) {
      report((error as Error).message);
    }
  }
  useEffect(() => {
    const controller = new AbortController();
    fetch(url, {headers, signal: controller.signal}).then(async r => {
      if (!r.ok) throw Error("Could not load pipeline.");
      const saved: Plan = await r.json();
      setPlan({...saved, skipped_steps: saved.skipped_steps || []});
    }).catch(e => {if (e.name !== "AbortError") report(e.message);});
    return () => controller.abort();
  }, [url]);
  useEffect(() => {
    const refreshOnReturn = () => { if (document.visibilityState === "visible") void refreshPipelineConfiguration(); };
    window.addEventListener("focus", refreshOnReturn);
    document.addEventListener("visibilitychange", refreshOnReturn);
    return () => {
      window.removeEventListener("focus", refreshOnReturn);
      document.removeEventListener("visibilitychange", refreshOnReturn);
    };
  }, [url]);

  async function loadHistory() {
    try {
      const r=await fetch(url+"/versions",{headers});
      if(!r.ok) throw Error("Could not load pipeline versions.");
      const versions:typeof history=await r.json();
      setHistory(versions);setVersionToView(current=>versions.some(v=>String(v.id)===current)?current:String(versions[0]?.id??""));
    } catch(e){report((e as Error).message);}
  }
  function update(values: Partial<Plan>) {
    if (!plan || busy) return;
    if (values.steps) {
      values.steps = [...new Set(values.steps)];
      if (!values.skipped_steps) values.skipped_steps = plan.skipped_steps.filter(step => values.steps!.includes(step));
    }
    setPlan({...plan, ...values}); markDirty(true); report("");
  }
  async function save(action: string) {
    if (!plan) return;
    setBusy(true); report("");
    try {
      const r = await fetch(url + "/" + action, {method: "POST", headers,
        body: JSON.stringify({base_id: plan.id, steps: plan.steps, skipped_steps:plan.skipped_steps, stage_settings:Object.fromEntries(plan.steps.map(step=>[step,plan.stage_settings[step]||{}])), member_action: plan.member_action,widgets:Object.fromEntries(Object.entries(plan.widgets).filter(([step])=>plan.steps.includes(step)))})});
      const result = await r.json();
      if (!r.ok) throw Error(typeof result.detail === "string" ? result.detail : "Unable to save pipeline.");
      if (action !== "validate") {setPlan(result); markDirty(false);}
      report(action === "validate" ? "Pipeline order is valid." : action === "publish" ? "Published for new runs." : "Draft saved.");
      return true;
    } catch (e) {report((e as Error).message);} finally {setBusy(false);}
  }
  if (!plan) return <p role="status">{message || "Loading pipeline…"}</p>;
  const library = plan.library;
  const bound = (step:string) => library.find(w=>w.id===plan.widgets[step]) ?? library.find(w=>w.step===step && w.partner_id===null)!;
  const widget = library.find(w=>w.id===inspected) ?? bound(selected);
  const index = plan.steps.indexOf(widget.step);
  const included = index !== -1 && bound(widget.step).id === widget.id;
  const stageIndex = plan.stages.findIndex(stage => stage.operations.includes(widget.step));
  const stage = plan.stages[stageIndex];
  const selectedDependents = plan.steps.filter(other => widgetDependencies[other]?.includes(widget.step) && !plan.skipped_steps.includes(other));
  const selectedLocked = plan.required_steps.includes(widget.step) || selectedDependents.length > 0;
  const historical=history.find(v=>String(v.id)===versionToView);
  function pick(w:Widget) {select(w.step); inspect(w.id);}
  function useWidget(w:Widget) {
    if(!plan || w.status!=="PUBLISHED") return;
    update({steps:plan.steps.includes(w.step)?plan.steps:[...plan.steps.filter(step=>step!=="OUTPUT"),w.step,"OUTPUT"], stage_settings:{...plan.stage_settings,[w.step]:w.settings}, widgets:{...plan.widgets,[w.step]:w.id}});
    pick(w);
  }
  function moveWidget(step:string, direction:-1|1) {
    if(!plan) return;
    if(step==="INTAKE"||step==="OUTPUT") return;
    const from=plan.steps.indexOf(step), to=from+direction;
    if(from<1 || to<1 || to>=plan.steps.length-1) return;
    const steps=[...plan.steps]; [steps[from],steps[to]]=[steps[to],steps[from]]; update({steps});
  }
  function toggleSkipped(step:string) {
    if(!plan) return;
    const skipped=plan.skipped_steps.includes(step)?plan.skipped_steps.filter(value=>value!==step):[...plan.skipped_steps,step];
    update({skipped_steps:skipped});
  }
  function removeWidget(step:string) {
    if(!plan) return;
    const widgets={...plan.widgets}; delete widgets[step];
    const stage_settings={...plan.stage_settings}; delete stage_settings[step];
    update({steps:plan.steps.filter(value=>value!==step), skipped_steps:plan.skipped_steps.filter(value=>value!==step), widgets, stage_settings});
  }
  function stageSummary(step:string) {
    const config=plan!.configuration;
    const settings=plan!.stage_settings[step]||{};
    if(step==="SEED_BUILD") return settings.seed_id?(settings.quantity||1)+" SD records":"Choose a published SD file";
    if(step==="MEDIA_LINK") return "Campaign codes from the run selection";
    if(step==="SPOKEN_KEY") return "Unique ID on every record";
    if(step==="FULFILMENT_QC") return settings.expected_quantity===undefined?"Required fields and output structure":`Expected ${settings.expected_quantity} ±${settings.count_tolerance??0} records`;
    if(step==="UNIVERSE") {
      const population=config.member_populations.find(s=>s.id===settings.population_id);
      return population?`${population.rows.toLocaleString()} holdings · up to ${(settings.max_member_records??1000).toLocaleString()} additions`:"Choose member holdings";
    }
    if(step==="INTAKE") return settings.layout_id?(config.layouts.find(l=>l.id===settings.layout_id)?.display_name||"Published layout"):config.layouts.length+" approved layouts";
    if(step==="SUPPRESSION") return (settings.list_ids?.length||0)+" selected · required global lists";
    if(step==="CLIENT_SUPPRESSION") return (settings.list_ids?.length||0)+" partner lists selected";
    if(step==="MEMBER_MATCH") return "Match FMG members using configured key";
    if(step==="PROSPECT_SPLIT") return "Keep prospects only";
    if(step==="CASS" || step==="NCOA") return config.references.filter(r=>r.type===step && (!settings.reference_id||settings.reference_id===r.id)).length+" datasets";
    if(step==="STATE_FILTER") return "Campaign target states";
    if(step==="OUTPUT") return "Mail and rejects CSV";
    if(step==="VALIDATION") {
      const validationLabel=settings.ruleset_id?config.rulesets.find(r=>r.id===settings.ruleset_id)?.display_name:undefined;
      const thresholdLabel=settings.threshold_ruleset_id?config.rulesets.find(r=>r.id===settings.threshold_ruleset_id)?.display_name:undefined;
      return [validationLabel||"Effective client rules",thresholdLabel?"Thresholds: "+thresholdLabel:""].filter(Boolean).join(" · ");
    }
    if(step==="HYGIENE") {
      const hygieneLabel=settings.ruleset_id?config.rulesets.find(r=>r.id===settings.ruleset_id)?.display_name:"Default address cleanup";
      const cassSettings=plan!.stage_settings.CASS||{};
      const cassRef=config.references.find(r=>r.type==="CASS"&&r.id===cassSettings.reference_id);
      const cassLabel=cassRef?`${cassRef.name||cassRef.file||"CASS"} v${cassRef.version}`:config.references.some(r=>r.type==="CASS")?"active CASS reference":"No published CASS reference";
      return `${hygieneLabel} · CASS: ${cassLabel}`;
    }
    const version=settings.ruleset_id?config.rulesets.find(r=>r.id===settings.ruleset_id)?.version:config.ruleset;
    const selectedRule=settings.ruleset_id?config.rulesets.find(r=>r.id===settings.ruleset_id):undefined;
    return selectedRule?.display_name || (version?"Ruleset v"+version:"No effective ruleset");
  }
  const nodes: Node[] = plan.steps.map((step, index) => {
    const row = Math.floor(index / 4), col = index % 4, backwards = row % 2 === 1;
    const currentWidget = bound(step);
    const Icon = icons[currentWidget.category] || Layers;
    const isSkipped = plan.skipped_steps.includes(step);
    const isRequired = plan.required_steps.includes(step);
    const positionLocked = step === "INTAKE" || step === "OUTPUT";
    const activeDependents = plan.steps.filter(other => widgetDependencies[other]?.includes(step) && !plan.skipped_steps.includes(other));
    const locked = isRequired || activeDependents.length > 0;
    const stop = (event: MouseEvent) => event.stopPropagation();
    return {id:step, position:{x:(backwards ? 3-col : col)*245, y:row*150},
      sourcePosition:col===3 ? Position.Bottom : backwards ? Position.Left : Position.Right,
      targetPosition:col===0 && row>0 ? Position.Top : backwards ? Position.Right : Position.Left,
      className:"pd-node pd-widget-card"+(step===selected?" pd-node-active":"")+(isSkipped?" pd-widget-skipped":""),
      data:{label:<div className="pd-stage-label"><Icon size={18}/><strong>{index+1}. {currentWidget.name}</strong><small>{isSkipped?"Skipped · will not run":stageSummary(step)}</small>
        <div className="pd-widget-actions">
          <button type="button" className="nodrag nopan" title="Move earlier" aria-label={`Move ${currentWidget.name} earlier`} disabled={busy||positionLocked||index<=1} onClick={event=>{stop(event);moveWidget(step,-1);}}><ArrowUp size={11}/><span>Up</span></button>
          <button type="button" className="nodrag nopan" title="Move later" aria-label={`Move ${currentWidget.name} later`} disabled={busy||positionLocked||index>=plan.steps.length-2} onClick={event=>{stop(event);moveWidget(step,1);}}><ArrowDown size={11}/><span>Down</span></button>
          <button type="button" className="nodrag nopan" title={locked?isRequired?"This widget is required":"Disable or remove dependent widgets first":isSkipped?"Enable widget":"Skip widget"} aria-label={`${isSkipped?"Enable":"Skip"} ${currentWidget.name}`} disabled={busy||locked} onClick={event=>{stop(event);toggleSkipped(step);}}>{isSkipped?<Play size={11}/>:<Pause size={11}/>}<span>{isSkipped?"Resume":"Skip"}</span></button>
          <button type="button" className="nodrag nopan" title={locked?isRequired?"This widget is required":"Disable or remove dependent widgets first":"Delete widget from pipeline"} aria-label={`Delete ${currentWidget.name} from pipeline`} disabled={busy||locked} onClick={event=>{stop(event);removeWidget(step);}}><Trash2 size={11}/><span>Delete</span></button>
        </div></div>}
    };
  });
  const edges: Edge[] = nodes.slice(1).map((node,i)=>({id:"edge-"+i,source:nodes[i].id,target:node.id,type:"smoothstep",markerEnd:{type:MarkerType.ArrowClosed}}));

  return <>
    <div className="pd-bar"><span className="pd-status">{dirty?"Edited draft":plan.status==="DEFAULT"?"Standard pipeline":plan.status.toLowerCase()+" · v"+plan.id}</span>
      <small>Published · {plan.published_id?"v"+plan.published_id:"Standard"}</small>
      <div className="pd-actions">{["validate","draft","publish"].map((action,i)=><button className={i===2?"pd-primary":""} key={action} disabled={busy} onClick={()=>save(action)}>{["Validate pipeline","Save draft","Publish pipeline"][i]}</button>)}</div>
    </div>
    {message && <p className="pd-message" role="status">{message}</p>}
    <div className="pd-work">
      <aside className="pd-library"><h3>Pipeline stages</h3><label className="pd-search"><Search size={15}/><input aria-label="Search stages" placeholder="Search stages…" value={search} onChange={e=>searchFor(e.target.value)}/></label>
        {plan.stages.map((stage,i)=>{
          const query = search.trim().toLowerCase();
          const items = stage.operations.flatMap(step=>library.filter(w=>w.step===step && w.status==="PUBLISHED" && (stage.name.toLowerCase().includes(query)||w.name.toLowerCase().includes(query))));
          return items.length>0 && <details key={stage.name} open={stageIndex===i || !!query}><summary>{i+1}. {stage.name}<ChevronDown size={13}/></summary>
            {items.map(w=><button key={w.id} className={widget.id===w.id?"pd-selected":""} onClick={()=>pick(w)}>{w.name}{w.partner_id?" / v"+w.version:""}</button>)}</details>;
        })}
        {library.some(w=>w.status==="DRAFT") && <details><summary>Widget drafts</summary>{library.filter(w=>w.status==="DRAFT").map(w=><button key={w.id} onClick={()=>pick(w)}>{w.name} · v{w.version}</button>)}</details>}
      </aside>
      <div className="pd-canvas" style={{height:Math.max(530,Math.ceil(plan.steps.length/4)*150+30)}}>
        <div className="pd-canvas-title"><GitBranch size={16}/><strong>{partner.name}</strong><small>{plan.steps.length} widgets · {plan.skipped_steps.length} skipped</small></div>
        <ReactFlow nodes={nodes} edges={edges} fitView fitViewOptions={{padding:.08,maxZoom:1.25}} minZoom={.25}
          nodesDraggable={false} nodesConnectable={false} onNodeClick={(_,n)=>pick(bound(n.id))}><Background gap={17} size={1}/><Controls showInteractive={false}/><MiniMap pannable zoomable/></ReactFlow>
      </div>
      <aside className="pd-right">
        <h3>{index+1}. {widget.name}</h3>
        {stage.operations.length>1 ? stage.operations.map((step, operationIndex) => {
          const operation = bound(step);
          const operationIncluded = plan.steps.includes(step);
          return <section className="pd-operation" key={step}>
            <h4>{operationIndex + 1}. {operation.name}</h4>
            <WidgetInspector widget={operation} config={plan.configuration} description={sources[step]} partnerId={partner.id} intakeLayoutId={plan.stage_settings.INTAKE?.layout_id} selectedCampaignId={mediaCampaignSelection(plan.stage_settings.MEDIA_LINK)?.[0]} onRefresh={()=>void refreshPipelineConfiguration()}
              settings={plan.stage_settings[step] || {}} onChange={settings => {
                const steps = plan.steps.includes(step) ? [...plan.steps] : [...plan.steps, step];
                const widgets = {...plan.widgets};
                delete widgets[step];
                update({steps, widgets, stage_settings:{...plan.stage_settings, [step]:settings}});
              }} />
            {!operationIncluded && <button onClick={() => update({steps:[...plan.steps.filter(value=>value!=="OUTPUT"),step,"OUTPUT"]})}>Add operation to pipeline</button>}
          </section>;
        }) : <WidgetInspector widget={widget} config={plan.configuration} description={sources[widget.step]} partnerId={partner.id} intakeLayoutId={plan.stage_settings.INTAKE?.layout_id} selectedCampaignId={mediaCampaignSelection(plan.stage_settings.MEDIA_LINK)?.[0]} onRefresh={()=>void refreshPipelineConfiguration()}
          settings={(!included && widget.partner_id ? widget.settings : plan.stage_settings[widget.step]) || (widget.step==="MEMBER_MATCH"?{action:plan.member_action}:{})}
          onChange={settings=>{
            const steps=plan.steps.includes(widget.step)?plan.steps:[...plan.steps.filter(value=>value!=="OUTPUT"), widget.step,"OUTPUT"];
            const widgets={...plan.widgets};delete widgets[widget.step];inspect(null);select(widget.step);
            update({steps,widgets,stage_settings:{...plan.stage_settings,[widget.step]:settings}});
          }}/>
        }
        {widget.step === "INTAKE" && <div className="pd-upload"><PartnerFileUploadPanel fixedPartnerId={partner.id} allowedCampaignIds={mediaCampaignSelection(plan.stage_settings.MEDIA_LINK)} layoutId={plan.stage_settings.INTAKE?.layout_id ?? plan.configuration.layouts.find(layout=>layout.active)?.id} canRun={!dirty && plan.status!=="DRAFT"} onConfigureLayout={()=>onConfigure("layout-management")} onRunCreated={onRunCreated} compact /></div>}
        {widget.step!=="SPOKEN_KEY"&&widget.step!=="FULFILMENT_QC"&&widget.step!=="MEDIA_LINK"&&widget.step!=="STATE_FILTER" && <button className="pd-source-link" disabled={busy} onClick={async()=>{
          if(dirty && !await save("draft")) return;
          const sourceTabs:Record<string,string>={SEED_BUILD:"seeds",MEDIA_LINK:"media-links",UNIVERSE:"members",INTAKE:"layout-management",SUPPRESSION:"suppression",CLIENT_SUPPRESSION:"suppression",CASS:"postal",NCOA:"postal",MEMBER_MATCH:"suppression",OUTPUT:"run-monitoring"};
          onConfigure(sourceTabs[widget.step]||"configuration");
        }}>{dirty?"Save pipeline draft & open source":"Open configuration source"}</button>}
        {included && <details><summary>Save as reusable stage</summary><label>Stage name<input value={presetName} maxLength={100} onChange={e=>setPresetName(e.target.value)} /></label>
          <button disabled={busy||!presetName.trim()} onClick={async()=>{
            setBusy(true);
            try {
              const settings=plan.stage_settings[widget.step]||{};
              const r=await fetch(url+"/widgets/publish",{method:"POST",headers,body:JSON.stringify({step:widget.step,name:presetName,settings})});
              const release=await r.json(); if(!r.ok) throw Error(release.detail||"Unable to publish stage.");
              setPlan({...plan,library:[...plan.library,release],widgets:{...plan.widgets,[widget.step]:release.id}});
              inspect(release.id);markDirty(true);setPresetName("");report("Stage version published. Save the pipeline to use it here.");
            } catch(e){report((e as Error).message);} finally{setBusy(false);}
          }}>Publish reusable version</button></details>}
        <div className="pd-placement"><h4>Pipeline placement</h4>
          {included?<><small><Check size={13}/> On canvas, widget {index+1}{plan.skipped_steps.includes(widget.step)?" · skipped":" · active"}</small>
            {!plan.required_steps.includes(widget.step) && <><button disabled={selectedLocked} title={selectedDependents.length?"Disable or remove dependent widgets first":undefined} onClick={()=>toggleSkipped(widget.step)}>{plan.skipped_steps.includes(widget.step)?"Enable widget":"Skip widget"}</button><button disabled={selectedLocked} title={selectedDependents.length?"Disable or remove dependent widgets first":undefined} onClick={()=>removeWidget(widget.step)}>Delete from pipeline</button></>}</>
            : <button disabled={busy||widget.status!=="PUBLISHED"} onClick={()=>useWidget(widget)}>{index<0?"Add to canvas":"Use this version"}</button>}
        </div>
      </aside>
    </div>
    <details className="pd-run" onToggle={e=>{if(e.currentTarget.open) void loadHistory();}}><summary>Pipeline version history</summary>
      {history.length>0 ? <><label>Saved version<select value={versionToView} onChange={e=>setVersionToView(e.target.value)}>{history.map(v=><option key={v.id} value={String(v.id)}>v{v.id} ? {v.status}</option>)}</select></label>
        {historical && <><ol>{historical.steps.map(step=><li key={step}>{bound(step)?.name||step}{JSON.stringify(historical.stage_settings[step]||{})!==JSON.stringify(plan.stage_settings[step]||{})?" ? configuration differs from canvas":""}</li>)}</ol>
          <button disabled={busy} onClick={()=>{if(dirty && !window.confirm("Replace unsaved canvas edits with this version?"))return;update({steps:historical.steps,skipped_steps:historical.skipped_steps||[],widgets:{},stage_settings:historical.stage_settings,member_action:historical.member_action});report("Version loaded for editing. Save draft or publish when ready.");}}>Use version as draft</button></>}
      </>:<p>No saved versions available.</p>}
    </details>
    <details className="pd-run" open><summary>Partner configuration sources</summary>
      <div className="pd-source-grid">{[
        ["INTAKE","Published file layouts",plan.configuration.layouts.map(l=>l.display_name+" ? "+Object.keys(l.mapping).length+" mapped columns")],
        ["VALIDATION","Rules & Reference Data",plan.configuration.rulesets.map(r=>(r.display_name||"Ruleset v"+r.version)+(r.section_key&&r.section_key!=="ALL"?" · "+r.section_key.toLowerCase():" · combined")+(r.version===plan.configuration.ruleset?" · effective":""))],
        ["SUPPRESSION","Suppression lists",plan.configuration.references.filter(r=>["DECEASED","DO_NOT_MAIL","POLICYHOLDERS","PRIOR_RESPONDERS"].includes(r.type)).map(r=>(r.name||r.file||r.type)+" ? "+r.rows+" rows")],
        ["SELECTION","Campaigns",plan.configuration.campaigns.map(c=>c.name+" ? "+c.product+" ? cap "+c.cap)],
        ["CASS","Postal reference data",plan.configuration.references.filter(r=>["CASS","NCOA"].includes(r.type)).map(r=>r.type+" ? v"+r.version+" ? "+r.rows+" rows")],
      ].map(([step,title,items])=><div key={String(step)}><button onClick={()=>{pick(bound(String(step)));document.querySelector(".pd-right")?.scrollIntoView({block:"center"});}}>{title}</button>{(items as string[]).length?(items as string[]).map((v,i)=><p key={i}>{v}</p>):<p>None available</p>}</div>)}</div>
    </details>
  </>;
}
