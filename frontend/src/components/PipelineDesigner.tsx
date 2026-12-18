import { useSearchParams } from "react-router-dom";
import { useEffect, useState, type MouseEvent } from "react";
import { Background, Controls, MarkerType, MiniMap, Position, ReactFlow, type Node, type Edge } from "@xyflow/react";
import { ArrowDown, ArrowUp, Check, ChevronDown, Database, Filter, GitBranch, Layers, ListFilter, Pause, Play, Search, Settings2, Trash2, Upload, Users } from "lucide-react";
import WidgetInspector, { Widget, Configuration, Settings } from "./WidgetInspector";
import "@xyflow/react/dist/style.css";
import "./PipelineDesigner.css";

const sources: Record<string, string> = {
  FILE_STANDARDISATION: "Uses the layout selected at Intake and a published Validation ruleset to emit the canonical FMG CSV before validation.",
  MEDIA_LINK: "Uses the campaign selected for this pipeline and tags every record with its generated campaign code and offer code.",
  POST_AUDIT: "After NCOA move updates, apply any after-cleaning rules from the active client rules automatically. CASS handles address deliverability checks and ZIP+4.",
  SEED_BUILD: "Add controlled SD records to verify the mail file and pipeline filters. Upload and publish your partner's SD CSV, then choose the number of records and their spacing. SD records enter before filtering; rejected records remain in the rejects output and only passing records enter the mail file.",
  SPOKEN_KEY: "Generate a unique spoken key for every record and include it in the output CSV files.",
  FULFILMENT_QC: "Checks the final mail count, required key fields, and output structure. Issues pause the run for review before output is delivered.",
  UNIVERSE: "Combines incoming prospects with the selected product-holdings file. Widget 8 uses the configured match key to remove campaign-product owners and keep other-product customers up to this stage’s record limit.",
  STATE_FILTER: "Uses the Media link campaign when that widget is active. Otherwise, select a campaign here and keep only its target states.",
  INTAKE: "Widget 1 checks the filename, size and file structure against the published partner layout before starting the run.",
  VALIDATION: "Widget 3 validates incoming records using the selected partner-specific Client rules version.",
  HYGIENE: "Cleans address text before postal verification: consistent casing, spacing, street types, directions, and unit formatting.",
  CASS: "Verifies postal deliverability against the selected CASS reference. Matched addresses receive ZIP+4 and delivery-point status; records that fail verification are rejected.",
  NCOA: "Matches cleaned names and prior addresses against the pinned NCOA mover data. When a person is found, updates their address, city, state and ZIP+4 to the new deliverable address.",
  MEMBER_MATCH: "Uses the published matching rules configured by the admin to compare records with FMG member holdings. Campaign-product owners are removed; other-product members remain eligible.",
  PROSPECT_SPLIT: "Removes existing customers and policyholders identified by the earlier member merge and matching stages. Only prospects continue to the mailing file.",
  DEDUPLICATION: "Uses the published matching rules configured for Member Match to find duplicate records in this file, keeps the most complete copy, and removes the other copies. It also checks for records already mailed for this campaign.",
  SUPPRESSION: "Applies required deceased and do-not-mail safeguards, plus the published suppression lists selected here.",
  CLIENT_SUPPRESSION: "Removes records matching this partner's published opt-out, do-not-mail, and just-in-time suppression files.",
  SELECTION: "Applies campaign quantity, control group and published scoring settings.",
  OUTPUT: "Writes the final mailing file and the rejects file with reasons.",
};
const skipPreviewSteps = new Set(["MEMBER_MATCH", "PROSPECT_SPLIT", "SUPPRESSION", "SELECTION", "SPOKEN_KEY"]);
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
function insertAtStagePosition(steps:string[], block:string[], stages:Stage[]) {
  const order=stages.flatMap(stage=>stage.operations);
  const remaining=steps.filter(step=>step!=="OUTPUT"&&!block.includes(step));
  const firstRank=Math.min(...block.map(step=>order.indexOf(step)).filter(rank=>rank>=0));
  const insertAt=remaining.findIndex(step=>order.indexOf(step)>=0&&order.indexOf(step)>firstRank);
  remaining.splice(insertAt<0?remaining.length:insertAt,0,...block.filter(step=>!remaining.includes(step)));
  return [...remaining,...(steps.includes("OUTPUT")? ["OUTPUT"]:[])];
}
function withAddressHygiene(steps:string[], stages:Stage[]) {
  return insertAtStagePosition(steps,["HYGIENE","CASS"],stages);
}
type Plan = {stages: Stage[]; required_steps: string[]; skipped_steps: string[]; library: Widget[]; widgets: Record<string,number>; stage_settings:Record<string,Settings>; configuration:Configuration; id:number|null; published_id:number|null; status:string; steps:string[]; member_action:string; needs_migration?:boolean};
const icons:Record<string,typeof Filter> = {Intake:Upload, "Rules & hygiene":Settings2, "Address hygiene":Settings2, Matching:Users, Suppression:Filter, "Selection & build":ListFilter, Output:Database};
type Partner = {id: number; name: string; layout?: {version: number} | null};

export default function PipelineDesigner({partners,onConfigure}: {onConfigure:(tab:string)=>void; partners: Partner[]}) {
  const [params,setParams]=useSearchParams();
  const chosen=Number(params.get("partner"));
  function choose(id:number){setParams(previous=>{const next=new URLSearchParams(previous);next.set("partner",String(id));return next;});}
  const partner = partners.find(p => p.id === chosen) ?? partners[0];
  return <section className="pd"><div className="pd-title"><div className="pd-symbol"><GitBranch/></div><div><h2>Pipeline Designer</h2><p>Configure and publish a mailing workflow for each partner.</p></div></div><label className="pd-partner">Partner <select value={partner?.id ?? ""} onChange={e => choose(Number(e.target.value))}>
    {partners.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
  </select></label>{partner ? <Editor onConfigure={onConfigure} key={partner.id} partner={partner}/> : <p>Add a partner to design a pipeline.</p>}</section>;
}

function Editor({partner,onConfigure}: {onConfigure:(tab:string)=>void; partner: Partner}) {
  const [plan, setPlan] = useState<Plan | null>(null);
  const [previewSkipped, setPreviewSkipped] = useState<string[]>([]);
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
      if(saved.needs_migration){markDirty(true);report("Universe assembly and Prospect/member split were restored to this pipeline. Configure the member holdings file, then save and publish the updated pipeline.");}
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
      const remaining = values.steps;
      setPreviewSkipped(current => current.filter(step => remaining.includes(step)));
      if (!values.skipped_steps) values.skipped_steps = plan.skipped_steps.filter(step => values.steps!.includes(step));
    }
    setPlan({...plan, ...values}); markDirty(true); report("");
  }
  function updateAddressHygiene(hygiene:Settings,cass:Settings) {
    if(!plan) return;
    const widgets={...plan.widgets};delete widgets.HYGIENE;delete widgets.CASS;
    update({steps:withAddressHygiene(plan.steps,plan.stages),widgets,stage_settings:{...plan.stage_settings,HYGIENE:hygiene,CASS:cass}});
  }
  async function save(action: string) {
    if (!plan) return;
    setBusy(true); report("");
    try {
      const r = await fetch(url + "/" + action, {method: "POST", headers,
        body: JSON.stringify({base_id: plan.id, steps: plan.steps, skipped_steps:plan.skipped_steps, stage_settings:Object.fromEntries(plan.steps.map(step=>[step,plan.stage_settings[step]||{}])), member_action: plan.member_action,widgets:Object.fromEntries(Object.entries(plan.widgets).filter(([step])=>plan.steps.includes(step)))})});
      const result = await r.json();
      if (!r.ok) throw Error(typeof result.detail === "string" ? result.detail : "Unable to save pipeline.");
      if (action !== "validate") {setPlan(result); setPreviewSkipped([]); markDirty(false);}
      report(action === "validate" ? "Pipeline order is valid." : action === "publish" ? "Published for new runs." : "Draft saved.");
      return true;
    } catch (e) {report((e as Error).message);} finally {setBusy(false);}
  }
  if (!plan) return <p role="status">{message || "Loading pipeline…"}</p>;
  const library = plan.library;
  const bound = (step:string) => library.find(w=>w.id===plan.widgets[step]) ?? library.find(w=>w.id===inspected&&w.step===step) ?? library.find(w=>w.step===step&&w.partner_id===partner.id) ?? library.find(w=>w.step===step && w.partner_id===null)!;
  const hasMediaLink=plan.steps.includes("MEDIA_LINK")&&!plan.skipped_steps.includes("MEDIA_LINK");
  const showStepThreshold=!
    (plan.steps.includes("VALIDATION")&&!plan.skipped_steps.includes("VALIDATION"));
  const selectedMediaCampaignId=hasMediaLink?mediaCampaignSelection(plan.stage_settings.MEDIA_LINK)?.[0]:undefined;
  const pipelineCampaignId=selectedMediaCampaignId??plan.stage_settings.STATE_FILTER?.campaign_id;
  const visualSteps=plan.steps.filter(step=>step!=="CASS"||!plan.steps.includes("HYGIENE"));
  const displayedSkipped = new Set([...plan.skipped_steps, ...previewSkipped]);
  const widget = library.find(w=>w.id===inspected) ?? bound(selected);
  const index = plan.steps.indexOf(widget.step);
  const visualIndex = visualSteps.indexOf(widget.step);
  const included = index !== -1 && bound(widget.step).id === widget.id;
  const stageIndex = plan.stages.findIndex(stage => stage.operations.includes(widget.step));
  const stage = plan.stages[stageIndex];
  const selectedDependents = plan.steps.filter(other => !(widget.step==="HYGIENE"&&other==="CASS") && widgetDependencies[other]?.includes(widget.step) && !plan.skipped_steps.includes(other));
  const selectedLocked = plan.required_steps.includes(widget.step) || selectedDependents.length > 0;
  const historical=history.find(v=>String(v.id)===versionToView);
  function selectPipelineCampaign(campaignId:number) {
    if(!plan) return;
    const stage_settings={...plan.stage_settings};
    if(plan.steps.includes("MEDIA_LINK")) stage_settings.MEDIA_LINK={...(stage_settings.MEDIA_LINK||{}),campaign_id:campaignId,campaign_ids:undefined};
    if(plan.steps.includes("STATE_FILTER")) stage_settings.STATE_FILTER={...(stage_settings.STATE_FILTER||{}),campaign_id:campaignId};
    update({stage_settings});
  }
  function pick(w:Widget) {const target=w.step==="CASS"?bound("HYGIENE"):w;select(target.step);inspect(target.id);}
  function useWidget(w:Widget) {
    if(!plan || w.status!=="PUBLISHED") return;
    if(w.step==="HYGIENE") {
      update({steps:withAddressHygiene(plan.steps,plan.stages),stage_settings:{...plan.stage_settings,HYGIENE:w.settings,CASS:plan.stage_settings.CASS||{}},widgets:{...plan.widgets,HYGIENE:w.id}});
      pick(w);return;
    }
    update({steps:plan.steps.includes(w.step)?plan.steps:insertAtStagePosition(plan.steps,[w.step],plan.stages), stage_settings:{...plan.stage_settings,[w.step]:w.settings}, widgets:{...plan.widgets,[w.step]:w.id}});
    pick(w);
  }
  function moveWidget(step:string, direction:-1|1) {
    if(!plan) return;
    if(step==="INTAKE"||step==="OUTPUT") return;
    const block=step==="HYGIENE"&&plan.steps.includes("CASS")?["HYGIENE","CASS"]:[step];
    const from=plan.steps.indexOf(step), insertion=from+direction;
    if(from<1 || insertion<1 || insertion+block.length>plan.steps.length-1) return;
    const steps=[...plan.steps];steps.splice(from,block.length);steps.splice(insertion,0,...block);update({steps});
  }
  function toggleSkipped(step:string) {
    if(!plan || busy) return;
    // Preview skips stay outside the plan used by validation, saving and publishing.
    if (skipPreviewSteps.has(step) && !plan.skipped_steps.includes(step)) {
      setPreviewSkipped(current => current.includes(step)
        ? current.filter(value => value !== step)
        : [...current, step]);
      return;
    }
    const group=step==="HYGIENE"?["HYGIENE","CASS"].filter(value=>plan.steps.includes(value)):[step];
    const allSkipped=group.every(value=>plan.skipped_steps.includes(value));
    const skipped=allSkipped?plan.skipped_steps.filter(value=>!group.includes(value)):[...new Set([...plan.skipped_steps,...group])];
    update({skipped_steps:skipped});
  }
  function removeWidget(step:string) {
    if(!plan) return;
    const group=step==="HYGIENE"?["HYGIENE","CASS"]:[step];
    const widgets={...plan.widgets};group.forEach(value=>delete widgets[value]);
    const stage_settings={...plan.stage_settings};group.forEach(value=>delete stage_settings[value]);
    update({steps:plan.steps.filter(value=>!group.includes(value)), skipped_steps:plan.skipped_steps.filter(value=>!group.includes(value)), widgets, stage_settings});
  }
  function stageSummary(step:string) {
    const config=plan!.configuration;
    const settings=plan!.stage_settings[step]||{};
    const customWidget=library.find(widget=>widget.step===step&&widget.custom&&widget.id===plan!.widgets[step]);
    if(customWidget)return `${customWidget.widget_key} · v${customWidget.version}`;
    if(step==="SEED_BUILD") return settings.seed_id?(settings.quantity||1)+" SD records":"Choose a published SD file";
    if(step==="MEDIA_LINK") return "Campaign codes from the run selection";
    if(step==="SPOKEN_KEY") return "Unique ID on every record";
    if(step==="FULFILMENT_QC") {
      const campaign=config.campaigns.find(item=>item.id===pipelineCampaignId);
      return campaign?`Campaign cap ${campaign.cap.toLocaleString()} records`:"Campaign quantity cap";
    }
    if(step==="UNIVERSE") {
      const population=config.member_populations.find(s=>s.id===settings.population_id);
      if(settings.member_s3_key) return `S3 holdings · ${String(settings.member_s3_key).split("/").pop()} · up to ${(settings.max_member_records??1000).toLocaleString()} additions`;
      return population?`${population.rows.toLocaleString()} holdings · up to ${(settings.max_member_records??1000).toLocaleString()} additions`:"Choose member holdings";
    }
    if(step==="INTAKE") return settings.layout_id?(config.layouts.find(l=>l.id===settings.layout_id)?.display_name||"Published layout"):config.layouts.length+" approved layouts";
    if(step==="SUPPRESSION") return (settings.list_ids?.length||0)+" selected · required global lists";
    if(step==="CLIENT_SUPPRESSION") return (settings.list_ids?.length||0)+" partner lists selected";
    if(step==="MEMBER_MATCH") return "Match FMG members using configured key";
    if(step==="PROSPECT_SPLIT") return "Keep prospects only";
    if(step==="CASS" || step==="NCOA") return settings.reference_s3_key?settings.reference_s3_key:config.references.filter(r=>r.type===step && (!settings.reference_id||settings.reference_id===r.id)).length+" datasets";
    if(step==="STATE_FILTER") {
      const campaignId=plan!.steps.includes("MEDIA_LINK")&&!plan!.skipped_steps.includes("MEDIA_LINK")?mediaCampaignSelection(plan!.stage_settings.MEDIA_LINK)?.[0]:settings.campaign_id;
      const campaign=config.campaigns.find(item=>item.id===campaignId);
      return campaign?`${campaign.name} target states`:"Choose campaign target states";
    }
    if(step==="OUTPUT") return "Mail and rejects CSV";
    if(step==="VALIDATION") {
      const validationLabel=settings.ruleset_id?config.rulesets.find(r=>r.id===settings.ruleset_id)?.display_name:undefined;
      const thresholdLabel=settings.threshold_ruleset_id?config.rulesets.find(r=>r.id===settings.threshold_ruleset_id)?.display_name:undefined;
      return [validationLabel||"Effective client rules",thresholdLabel?"Thresholds: "+thresholdLabel:""].filter(Boolean).join(" · ");
    }
    if(step==="HYGIENE") {
      const cassSettings=plan!.stage_settings.CASS||{};
      const cassRef=config.references.find(r=>r.type==="CASS"&&r.id===cassSettings.reference_id);
      return cassSettings.reference_s3_key?`CASS from S3 · ${cassSettings.reference_s3_key}`:cassRef?`Address cleanup · CASS v${cassRef.version} · ${cassRef.rows} addresses`:"Address cleanup · active CASS reference";
    }
    if(step==="CASS") {
      const cassSettings=plan!.stage_settings.CASS||{};
      const cassRef=config.references.find(r=>r.type==="CASS"&&r.id===cassSettings.reference_id);
      return cassRef?`${cassRef.name||cassRef.file} v${cassRef.version} · ${cassRef.rows} addresses`:"Use active CASS reference";
    }
    const version=settings.ruleset_id?config.rulesets.find(r=>r.id===settings.ruleset_id)?.version:config.ruleset;
    const selectedRule=settings.ruleset_id?config.rulesets.find(r=>r.id===settings.ruleset_id):undefined;
    return selectedRule?.display_name || (version?"Ruleset v"+version:"No effective ruleset");
  }
  const nodes: Node[] = visualSteps.map((step, index) => {
    const row = Math.floor(index / 4), col = index % 4, backwards = row % 2 === 1;
    const currentWidget = bound(step);
    const Icon = icons[currentWidget.category] || Layers;
    const isSkipped = displayedSkipped.has(step);
    const previewOnly = skipPreviewSteps.has(step) && !plan.skipped_steps.includes(step);
    const skippedLabel = previewOnly ? "Skipped · preview only" : "Skipped · will not run";
    const isRequired = plan.required_steps.includes(step);
    const positionLocked = step === "INTAKE" || step === "FILE_STANDARDISATION" || step === "OUTPUT" || Boolean(currentWidget.custom);
    const activeDependents = plan.steps.filter(other => widgetDependencies[other]?.includes(step) && !plan.skipped_steps.includes(other));
    const locked = isRequired || activeDependents.length > 0;
    const skipLocked = locked && !previewOnly;
    const skipTitle = previewOnly
      ? (isSkipped ? "Clear skip preview" : "Preview skip on canvas only")
      : skipLocked
        ? (isRequired ? "This widget is required" : "Disable or remove dependent widgets first")
        : (isSkipped ? "Enable widget" : "Skip widget");
    const dimActions = busy || ["INTAKE", "FILE_STANDARDISATION", "FULFILMENT_QC", "OUTPUT"].includes(step);
    const skipDeleteClass = dimActions ? "nodrag nopan" : "nodrag nopan pd-full-contrast";
    const stop = (event: MouseEvent) => event.stopPropagation();
    return {id:step, position:{x:(backwards ? 3-col : col)*245, y:row*150},
      sourcePosition:col===3 ? Position.Bottom : backwards ? Position.Left : Position.Right,
      targetPosition:col===0 && row>0 ? Position.Top : backwards ? Position.Right : Position.Left,
      className:"pd-node pd-widget-card"+(step===selected?" pd-node-active":"")+(isSkipped?" pd-widget-skipped":""),
      data:{label:<div className="pd-stage-label"><Icon size={18}/><strong>{index+1}. {currentWidget.name}</strong><small>{isSkipped ? skippedLabel : stageSummary(step)}</small>
        <div className="pd-widget-actions">
          <button type="button" className="nodrag nopan" title={currentWidget.custom?"Custom widgets stay in their configured stage":"Move earlier"} aria-label={`Move ${currentWidget.name} earlier`} disabled={busy||positionLocked||index<=1} onClick={event=>{stop(event);moveWidget(step,-1);}}><ArrowUp size={11}/><span>Up</span></button>
          <button type="button" className="nodrag nopan" title={currentWidget.custom?"Custom widgets stay in their configured stage":"Move later"} aria-label={`Move ${currentWidget.name} later`} disabled={busy||positionLocked||visualIndex>=visualSteps.length-2} onClick={event=>{stop(event);moveWidget(step,1);}}><ArrowDown size={11}/><span>Down</span></button>
          <button type="button" className={skipDeleteClass} title={skipTitle}
            aria-label={`${isSkipped?"Enable":"Skip"} ${currentWidget.name}${previewOnly ? " (preview only)" : ""}`}
            disabled={busy || skipLocked} onClick={event=>{stop(event);toggleSkipped(step);}}>
            {isSkipped?<Play size={11}/>:<Pause size={11}/>}<span>{isSkipped?"Resume":"Skip"}</span>
          </button>
          <button type="button" className={skipDeleteClass} title={locked?isRequired?"This widget is required":"Disable or remove dependent widgets first":"Delete widget from pipeline"} aria-label={`Delete ${currentWidget.name} from pipeline`} disabled={busy||locked} onClick={event=>{stop(event);removeWidget(step);}}><Trash2 size={11}/><span>Delete</span></button>
        </div></div>}
    };
  });
  const edges: Edge[] = nodes.slice(1).map((node,i)=>({id:"edge-"+i,source:nodes[i].id,target:node.id,type:"smoothstep",markerEnd:{type:MarkerType.ArrowClosed}}));
  const renderPlan = plan;
  function renderStageOperation(step:string,operationIndex:number) {
    const operation=bound(step);
    const operationIncluded=renderPlan.steps.includes(step);
    return <section className="pd-operation" key={step}>
      <h4>{operationIndex+1}. {operation.name}</h4>
      <WidgetInspector widget={operation} config={renderPlan.configuration} description={operation.custom?(operation.description||"Custom processing stage configured in the Widget Registry."):sources[step]} partnerId={partner.id} intakeLayoutId={renderPlan.stage_settings.INTAKE?.layout_id} selectedCampaignId={selectedMediaCampaignId} qcCampaignId={pipelineCampaignId} hasMediaLink={hasMediaLink} showStepThreshold={showStepThreshold} onRefresh={()=>void refreshPipelineConfiguration()}
        settings={renderPlan.stage_settings[step]||(operation.custom?operation.settings:{})} onChange={settings=>{
          const steps=renderPlan.steps.includes(step)?[...renderPlan.steps]:insertAtStagePosition(renderPlan.steps,[step],renderPlan.stages);
          const widgets={...renderPlan.widgets};if(operation.custom)widgets[step]=operation.id;else delete widgets[step];
          const stage_settings={...renderPlan.stage_settings,[step]:settings};
          if(step==="MEDIA_LINK"&&typeof settings.campaign_id==="number"&&steps.includes("STATE_FILTER"))stage_settings.STATE_FILTER={...(stage_settings.STATE_FILTER||{}),campaign_id:settings.campaign_id};
          if(step==="STATE_FILTER"&&typeof settings.campaign_id==="number"&&steps.includes("MEDIA_LINK"))stage_settings.MEDIA_LINK={...(stage_settings.MEDIA_LINK||{}),campaign_id:settings.campaign_id,campaign_ids:undefined};
          update({steps,widgets,stage_settings});
        }}/>
      {!operationIncluded&&<button onClick={()=>operation.custom?useWidget(operation):update({steps:insertAtStagePosition(renderPlan.steps,[step],renderPlan.stages)})}>Add operation to pipeline</button>}
    </section>;
  }

  return <>
    <div className="pd-bar"><span className="pd-status">{dirty?"Edited draft":plan.status==="DEFAULT"?"Standard pipeline":plan.status.toLowerCase()+" · v"+plan.id}</span>
      {(plan.steps.includes("MEDIA_LINK")||plan.steps.includes("STATE_FILTER"))&&<label className="pd-campaign-picker">Campaign for this pipeline<select aria-label="Campaign for this pipeline" value={pipelineCampaignId||""} onChange={event=>selectPipelineCampaign(Number(event.target.value))}><option value="">Select campaign</option>{plan.configuration.campaigns.map(campaign=><option key={campaign.id} value={campaign.id}>{campaign.name}</option>)}</select></label>}
      <small>Published · {plan.published_id?"v"+plan.published_id:"Standard"}</small>
      <div className="pd-actions">{["validate","draft","publish"].map((action,i)=><button className={i===2?"pd-primary":""} key={action} disabled={busy} onClick={()=>save(action)}>{["Validate pipeline","Save draft","Publish pipeline"][i]}</button>)}</div>
    </div>
    {message && <p className="pd-message" role="status">{message}</p>}
    <div className="pd-work">
      <aside className="pd-library"><h3>Pipeline stages</h3><label className="pd-search"><Search size={15}/><input aria-label="Search stages" placeholder="Search stages…" value={search} onChange={e=>searchFor(e.target.value)}/></label>
        {plan.stages.map((stage,i)=>{
          const query = search.trim().toLowerCase();
          const items = stage.operations.flatMap(step=>step==="CASS"?[]:library.filter(w=>w.step===step && w.status==="PUBLISHED" && (stage.name.toLowerCase().includes(query)||w.name.toLowerCase().includes(query))));
          return items.length>0 && <details key={stage.name} open={stageIndex===i || !!query}><summary>{i+1}. {stage.name}<ChevronDown size={13}/></summary>
            {items.map(w=><div className="pd-library-item" key={w.id}>
              <button className={widget.id===w.id?"pd-selected":""} onClick={()=>pick(w)}>{w.name}{w.partner_id?" / v"+w.version:""}</button>
              {!plan.steps.includes(w.step)&&<button className="pd-library-add" disabled={busy||w.status!=="PUBLISHED"} title={`Add ${w.name} back to the pipeline`} onClick={event=>{event.stopPropagation();useWidget(w);}}><span aria-hidden="true">＋</span> Add</button>}
            </div>)}</details>;
        })}
        {library.some(w=>w.status==="DRAFT") && <details><summary>Widget drafts</summary>{library.filter(w=>w.status==="DRAFT").map(w=><button key={w.id} onClick={()=>pick(w)}>{w.name} · v{w.version}</button>)}</details>}
      </aside>
      <div className="pd-canvas" style={{height:Math.max(530,Math.ceil(visualSteps.length/4)*150+30)}}>
        <div className="pd-canvas-title"><GitBranch size={16}/><strong>{partner.name}</strong><small>{visualSteps.length} widgets · {visualSteps.filter(step=>displayedSkipped.has(step)).length} skipped</small></div>
        <ReactFlow nodes={nodes} edges={edges} fitView fitViewOptions={{padding:.08,maxZoom:1.25}} minZoom={.25}
          nodesDraggable={false} nodesConnectable={false} onNodeClick={(_,n)=>pick(bound(n.id))}><Background gap={17} size={1}/><Controls showInteractive={false}/><MiniMap pannable zoomable/></ReactFlow>
      </div>
      <aside className="pd-right">
        <h3>{visualIndex+1}. {widget.name}</h3>
        {stage.name==="Address hygiene" ? <>
          <WidgetInspector widget={bound("HYGIENE")} config={plan.configuration} description={sources.HYGIENE} partnerId={partner.id} intakeLayoutId={plan.stage_settings.INTAKE?.layout_id} showStepThreshold={showStepThreshold} toleranceSteps={stage.operations.includes("CASS")?["HYGIENE","CASS"]:["HYGIENE"]} cassSettings={plan.stage_settings.CASS||{}} onCassChange={cass=>updateAddressHygiene(plan.stage_settings.HYGIENE||{},cass)} onRefresh={()=>void refreshPipelineConfiguration()}
            settings={plan.stage_settings.HYGIENE||{}} onChange={hygiene=>updateAddressHygiene(hygiene,plan.stage_settings.CASS||{})}/>
          {stage.operations.filter(step=>!(["HYGIENE","CASS"].includes(step))).map((step,index)=>renderStageOperation(step,index))}
        </> : stage.operations.length>1 ? stage.operations.map((step,index)=>renderStageOperation(step,index)) : <WidgetInspector widget={widget} config={plan.configuration} description={widget.custom?(widget.description||"Custom processing stage configured in the Widget Registry."):sources[widget.step]} partnerId={partner.id} intakeLayoutId={plan.stage_settings.INTAKE?.layout_id} selectedCampaignId={selectedMediaCampaignId} qcCampaignId={pipelineCampaignId} hasMediaLink={hasMediaLink} showStepThreshold={showStepThreshold} onRefresh={()=>void refreshPipelineConfiguration()}
          settings={(!included && (widget.custom||widget.partner_id) ? widget.settings : plan.stage_settings[widget.step]) || (widget.step==="MEMBER_MATCH"?{action:plan.member_action}:{})}
          onChange={settings=>{
            const steps=plan.steps.includes(widget.step)?plan.steps:insertAtStagePosition(plan.steps,[widget.step],plan.stages);
            const widgets={...plan.widgets};if(widget.custom)widgets[widget.step]=widget.id;else delete widgets[widget.step];inspect(null);select(widget.step);
            const stage_settings={...plan.stage_settings,[widget.step]:settings};
            if(widget.step==="MEDIA_LINK"&&typeof settings.campaign_id==="number"&&steps.includes("STATE_FILTER")) stage_settings.STATE_FILTER={...(stage_settings.STATE_FILTER||{}),campaign_id:settings.campaign_id};
            if(widget.step==="STATE_FILTER"&&typeof settings.campaign_id==="number"&&steps.includes("MEDIA_LINK")) stage_settings.MEDIA_LINK={...(stage_settings.MEDIA_LINK||{}),campaign_id:settings.campaign_id,campaign_ids:undefined};
            update({steps,widgets,stage_settings});
          }}/>
        }
        {!widget.custom&&widget.step!=="SPOKEN_KEY"&&widget.step!=="FULFILMENT_QC"&&widget.step!=="MEDIA_LINK"&&widget.step!=="STATE_FILTER"&&widget.step!=="HYGIENE"&&widget.step!=="CASS"&&widget.step!=="NCOA"&&widget.step!=="UNIVERSE" && <button className="pd-source-link" disabled={busy} onClick={async()=>{
          if(dirty && !await save("draft")) return;
          const sourceTabs:Record<string,string>={SEED_BUILD:"seeds",INTAKE:"layout-management",SUPPRESSION:"suppression",CLIENT_SUPPRESSION:"suppression",MEMBER_MATCH:"suppression",OUTPUT:"run-monitoring"};
          onConfigure(sourceTabs[widget.step]||"configuration");
        }}>{dirty?"Save pipeline draft & open source":"Open configuration source"}</button>}
        {included && !widget.custom && <details><summary>Save as reusable stage</summary><label>Stage name<input value={presetName} maxLength={100} onChange={e=>setPresetName(e.target.value)} /></label>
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
          {included?<><small><Check size={13}/> On canvas, widget {visualIndex+1}{previewSkipped.includes(widget.step) ? " · skipped (preview only)" : plan.skipped_steps.includes(widget.step) ? " · skipped" : " · active"}</small>
            {!plan.required_steps.includes(widget.step) && <><button disabled={selectedLocked} title={selectedDependents.length?"Disable or remove dependent widgets first":undefined} onClick={()=>toggleSkipped(widget.step)}>{displayedSkipped.has(widget.step)?"Enable widget":"Skip widget"}</button><button disabled={selectedLocked} title={selectedDependents.length?"Disable or remove dependent widgets first":undefined} onClick={()=>removeWidget(widget.step)}>Delete from pipeline</button></>}</>
            : <button disabled={busy||widget.status!=="PUBLISHED"} onClick={()=>useWidget(widget)}>{index<0?"Add to canvas":"Use this version"}</button>}
        </div>
      </aside>
    </div>
    <details className="pd-run" onToggle={e=>{if(e.currentTarget.open) void loadHistory();}}><summary>Pipeline version history</summary>
      {history.length>0 ? <><label>Saved version<select value={versionToView} onChange={e=>setVersionToView(e.target.value)}>{history.map(v=><option key={v.id} value={String(v.id)}>v{v.id} ? {v.status}</option>)}</select></label>
        {historical && <><ol>{historical.steps.map(step=><li key={step}>{bound(step)?.name||step}{JSON.stringify(historical.stage_settings[step]||{})!==JSON.stringify(plan.stage_settings[step]||{})?" ? configuration differs from canvas":""}</li>)}</ol>
          <button disabled={busy} onClick={()=>{
            if(dirty && !window.confirm("Replace unsaved canvas edits with this version?")) return;
            setPreviewSkipped([]);
            update({steps:historical.steps,skipped_steps:historical.skipped_steps||[],widgets:{},stage_settings:historical.stage_settings,member_action:historical.member_action});
            report("Version loaded for editing. Save draft or publish when ready.");
          }}>Use version as draft</button></>}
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
