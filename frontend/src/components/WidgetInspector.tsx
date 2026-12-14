import {useState} from "react";
import {Filter, SlidersHorizontal} from "lucide-react";

export type Settings = {seed_id?:number;quantity?:number;interval?:number;cap_mode?:string;media_id?:number;campaign_id?:number;campaign_ids?:number[];max_member_records?:number;prefix?:string;suffix?:string;population_id?:number;layout_id?:number; list_ids?:number[];ruleset_id?:number;threshold_ruleset_id?:number;mode?:string; states?:string[]; action?:string; reference_id?:number;expected_quantity?:number;count_tolerance?:number;required_fields?:string[]};
export type Widget = {id:number; step:string; name:string; category:string; status:string; version:number; partner_id:number|null; settings:Settings};
type Reference = {id:number; type:string; name:string|null; file:string|null; rows:number; version:number; product:string|null; partner_id?:number|null};
type Threshold = {partner_id:number|null;step_name:string;metric_name:string;warn_threshold_pct:number;stop_threshold_pct:number};
type Rule = {id:number;version:number;display_name?:string;partner_id?:number|null;section_key?:"ALL"|"VALIDATION"|"HYGIENE"|"MATCHING"|"SCORING"|"TOLERANCE";tolerance_rules?:Threshold[]} & Partial<Record<"HYGIENE"|"POST_AUDIT"|"VALIDATION"|"DEDUPLICATION"|"MATCH_KEY"|"SELECTION", Record<string,unknown>>>;
export type Configuration = {
  client_instructions:Record<string,unknown>;
  valid_states:{name:string;code:string}[];
  seed_files:{id:number;rows:number;filename:string}[];
  media_links:{id:number;rows:number;filename:string}[];
  member_populations:{id:number;rows:number;filename:string}[];
  landing:string;delivery_schedule:string;layouts:{id:number;version:number;display_name:string;active:boolean;intake?:Record<string,unknown>;format:string;mapping:Record<string,string>}[];
  campaigns:{id:number;name:string;campaign_code?:string|null;offer_code?:string|null;product:string;states:string[];cap:number;control_pct:number;drop_date:string;schedule:string|null}[];
  ruleset:number|null;rulesets:Rule[];references:Reference[];
  exclusions:{product:string;states:string[];days:number}[];
  tolerances:{step:string;metric:string;warn:number;stop:number;scope:string}[];
  hygiene_defaults:Record<string,unknown>;outputs:Record<string,string[]>;
};
const states = "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split(" ");

function valueText(v:unknown):string {
  if(Array.isArray(v)) return v.map(valueText).join(", ") || "None";
  if(v && typeof v==="object") return Object.entries(v).map(([k,val])=>k+" → "+valueText(val)).join(" · ") || "None";
  return String(v ?? "None");
}
function Values({values}:{values:Record<string,unknown>}) {
  return <dl className="pd-values">{Object.entries(values).map(([k,v])=><div key={k}><dt>{k.replace(/_/g," ")}</dt><dd>{valueText(v)}</dd></div>)}</dl>;
}
function refLabel(r:Reference){return (r.name||r.file||r.type)+" · v"+r.version+" · "+(r.product||"Global")+" · "+r.rows.toLocaleString()+" rows";}

export default function WidgetInspector({widget,config,settings,onChange,description,intakeLayoutId,partnerId,selectedCampaignId,onRefresh}:{
  widget:Widget;config:Configuration;settings:Settings;onChange:(s:Settings)=>void;description:string;intakeLayoutId?:number;partnerId?:number;selectedCampaignId?:number;onRefresh?:()=>void;
}) {
  const [seedUploadFile,setSeedUploadFile]=useState<File|null>(null);
  const [seedUploadBusy,setSeedUploadBusy]=useState(false);
  const [seedUploadMessage,setSeedUploadMessage]=useState("");
  const step=widget.step;
  const ruleStep=["HYGIENE","VALIDATION","SELECTION","TOLERANCE"].includes(step);
  const neededSection=step==="TOLERANCE"?"TOLERANCE":(["VALIDATION","POST_AUDIT"].includes(step)?"VALIDATION":step==="HYGIENE"?"HYGIENE":"SCORING");
  const matchingRuleset=config.rulesets.find(r=>(r.section_key==="MATCHING"||r.section_key==="ALL")&&(r.partner_id==null||r.partner_id===partnerId));
  const availableRulesets=config.rulesets.filter(r=>(r.section_key||"ALL")==="ALL"||r.section_key===neededSection)
    .filter(r=>r.partner_id==null||r.partner_id===partnerId);
  const availableThresholdRulesets=config.rulesets.filter(r=>(r.section_key||"ALL")==="ALL"||r.section_key==="TOLERANCE")
    .filter(r=>r.partner_id==null||r.partner_id===partnerId);
  const pinnedRule=settings.ruleset_id?config.rulesets.find(r=>r.id===settings.ruleset_id):undefined;
  const rule=pinnedRule || config.rulesets.find(r=>r.version===config.ruleset && ((r.section_key||"ALL")==="ALL"||r.section_key===neededSection) && (r.partner_id==null||r.partner_id===partnerId));
  const thresholdRule=settings.threshold_ruleset_id?config.rulesets.find(r=>r.id===settings.threshold_ruleset_id):undefined;
  // Older saved rules may include numeric character offsets from a text editor.
  // The worker consumes the named rule fields only.
  const values=Object.fromEntries(Object.entries(rule?.[step as "HYGIENE"]||{}).filter(([key])=>!/^\d+$/.test(key)));
  const refs=config.references.filter(r=>r.type===(step==="MEMBER_MATCH"?"POLICYHOLDERS":step));
  const rules=step==="TOLERANCE"?(rule?.section_key==="TOLERANCE"?(rule.tolerance_rules||[]).filter(t=>t.partner_id===partnerId||t.partner_id===null).map(t=>({step:t.step_name,metric:t.metric_name,warn:t.warn_threshold_pct,stop:t.stop_threshold_pct,scope:t.partner_id===null?"Global":"Partner"})):config.tolerances):config.tolerances.filter(t=>t.step.toUpperCase()===step);
  const campaigns=step==="SELECTION";
  const targetCampaigns=config.campaigns.filter(c=>selectedCampaignId==null||c.id===selectedCampaignId);
  const source=step==="UNIVERSE"?"Member populations":step==="MEDIA_LINK"?"Campaigns & media links":step==="SEED_BUILD"?"SD file records":step==="SPOKEN_KEY"?"Pipeline configuration":step==="FULFILMENT_QC"?"Output quality checks":step==="INTAKE"||step==="FILE_STANDARDISATION"?"Layouts & File Uploads":step==="HYGIENE"||step==="CASS"?"Address hygiene":step==="NCOA"||step==="POST_AUDIT"?"Post-hygiene audit":step==="SUPPRESSION"?"Global drops":step==="CLIENT_SUPPRESSION"?"Partner opt-outs & JIT lists":step==="STATE_FILTER"?"Campaign target states":step==="DEDUPLICATION"?"Matching rules":step==="OUTPUT"?"Run Monitoring & Downloads":"Rules & Reference Data";
  return <section className="pd-inspector">
    <header><span className="pd-symbol">{step==="STATE_FILTER"?<Filter/>:<SlidersHorizontal/>}</span><div><h3>{widget.name}</h3><small>{source}</small></div></header>
    <p>{description}</p>
    {step==="MEMBER_MATCH" && <><h4>Published matching rules</h4><p>{matchingRuleset?`${matchingRuleset.display_name||`Matching v${matchingRuleset.version}`} · configured in Business Rules`:"No matching rules have been published in Business Rules yet."}</p><p>This stage uses the published rules to compare incoming records with member holdings. The same rules are used for deduplication.</p></>}
    {step==="SEED_BUILD" && <>
      <p>Upload and publish an SD CSV here. Its records enter at the start of the run and pass through the same validation, address, member, state, and suppression checks as other records.</p>
      <label>Upload SD CSV<input type="file" accept=".csv,text/csv" disabled={seedUploadBusy||!partnerId} onChange={event=>{setSeedUploadFile(event.target.files?.[0]||null);setSeedUploadMessage("")}}/></label>
      <button type="button" disabled={!seedUploadFile||seedUploadBusy||!partnerId} onClick={async()=>{
        if(!seedUploadFile||!partnerId)return;
        setSeedUploadBusy(true);setSeedUploadMessage("");
        try {
          const headers={Authorization:"Bearer "+(sessionStorage.getItem("mf_token")||"")};
          const body=new FormData();body.append("file",seedUploadFile);
          const uploaded=await fetch(`/api/v1/config-files/seed-addresses/${partnerId}`,{method:"POST",headers,body});
          const draft=await uploaded.json();
          if(!uploaded.ok)throw new Error(draft.detail||"Could not upload the SD file.");
          const published=await fetch(`/api/v1/config-files/seed-addresses/${partnerId}/${draft.id}/publish`,{method:"POST",headers});
          const result=await published.json();
          if(!published.ok)throw new Error(result.detail||"Could not publish the SD file.");
          onChange({...settings,seed_id:result.id,quantity:1,interval:1,cap_mode:"inside"});
          setSeedUploadFile(null);setSeedUploadMessage(`${result.filename} published and selected (${result.rows} records).`);
          await onRefresh?.();
        } catch(error) {
          setSeedUploadMessage(error instanceof Error?error.message:"SD file upload failed.");
        } finally {setSeedUploadBusy(false)}
      }}>{seedUploadBusy?"Uploading and publishing…":"Upload and publish SD file"}</button>
      {seedUploadMessage&&<p role="status">{seedUploadMessage}</p>}
      <p>CSV headers: first_name, last_name, address_1, city, state, zip. dob and last_mailed_date are optional. Only passing SD records enter the mail file; rejected records remain in the rejects output.</p>
      <label>Published SD file<select value={settings.seed_id||""} onChange={e=>onChange({quantity:1,interval:1,cap_mode:"inside",...settings,seed_id:Number(e.target.value)||undefined})}>
        <option value="">Select a published SD file</option>{config.seed_files.map(s=><option key={s.id} value={s.id}>{s.filename} / v{s.id} / {s.rows} records</option>)}</select></label>
      {!config.seed_files.length && <p>No SD files are published for this partner. Open the SD file records source to upload one.</p>}
      {settings.seed_id && <><label>Maximum SD records<input type="number" min="1" value={settings.quantity??1} onChange={e=>onChange({...settings,quantity:Number(e.target.value)})}/></label>
      <label>Place one SD record after this many mail records<input type="number" min="1" value={settings.interval??1} onChange={e=>onChange({...settings,interval:Number(e.target.value)})}/></label>
      <label>Campaign mailing quantity<select value={settings.cap_mode||"inside"} onChange={e=>onChange({...settings,cap_mode:e.target.value})}><option value="inside">Count SD records within the campaign limit</option><option value="additional">Add SD records after the customer quantity</option></select></label>
      <p>SD records rejected by the pipeline are written to the rejects output. Passing SD records are placed at the selected interval; extras are placed at the end.</p></>}
    </>}
    {step==="MEDIA_LINK" && <>
      <p>Choose one campaign for this pipeline. Its campaign code and offer code will be attached to every record.</p>
      <fieldset><legend>Campaign selected for this pipeline</legend>{config.campaigns.length?config.campaigns.map(c=>{
        const selectedCampaignId=settings.campaign_id??(settings.campaign_ids?.length===1?settings.campaign_ids[0]:undefined);
        return <label key={c.id} className="pd-list-option"><input type="radio" name={`media-campaign-${widget.id}`} checked={selectedCampaignId===c.id} onChange={()=>onChange({...settings,campaign_id:c.id,campaign_ids:undefined})}/>
          <span><strong>{c.name}</strong><br/><small>Campaign: {c.campaign_code||"—"} · Offer: {c.offer_code||"—"}</small></span></label>;
      }):<p>No campaigns are configured for this partner.</p>}</fieldset>
      {config.campaigns.length>0 && settings.campaign_id===undefined && settings.campaign_ids?.length!==1 && <p role="alert">Choose one campaign for this pipeline.</p>}
    </>}
    {step==="SPOKEN_KEY" && <>{(["prefix","suffix"] as const).map(field=><label key={field}>Spoken key {field}<input maxLength={16} value={settings[field]||""} onChange={e=>onChange({...settings,[field]:e.target.value.toUpperCase()})}/></label>)}
      <p>A unique spoken_key is attached to every processed record and included in both the mailing and rejects CSV files.</p></>}
    {step==="FULFILMENT_QC" && <>
      <p>QC runs after selection and spoken-key generation. Any failed check pauses the run for review before the output files are delivered.</p>
      <label>Expected mail quantity (optional)<input type="number" min="0" step="1" value={settings.expected_quantity??""} onChange={e=>onChange({...settings,expected_quantity:e.target.value===""?undefined:Number(e.target.value)})}/></label>
      <label>Allowed count difference<input type="number" min="0" step="1" value={settings.count_tolerance??0} onChange={e=>onChange({...settings,count_tolerance:Number(e.target.value)})}/></label>
      <p>Leave expected quantity blank when the campaign quantity is a maximum rather than a target.</p>
      <fieldset><legend>Mandatory mail output fields</legend>
        {["first_name","last_name","address_1","city","state","zip","key_code","spoken_key","dob","last_mailed_date"].map(field=>{
          const required=settings.required_fields??["first_name","last_name","address_1","city","state","zip","key_code","spoken_key"];
          const fixed=["key_code","spoken_key"].includes(field);
          return <label key={field} className="pd-list-option"><input type="checkbox" checked={required.includes(field)} disabled={fixed} onChange={e=>onChange({...settings,required_fields:e.target.checked?[...required,field]:required.filter(value=>value!==field)})}/>
            <span>{field.replace(/_/g," ")}{fixed?" · always required":""}</span></label>;
        })}
      </fieldset>
      <p>QC also checks the output column structure and confirms the mailing count does not exceed the campaign limit.</p>
    </>}
    {step==="UNIVERSE" && <>
      <label>Published member holdings file<select value={settings.population_id||""} onChange={e=>onChange({...settings,population_id:Number(e.target.value)||undefined,max_member_records:settings.max_member_records??1000})}>
        <option value="">Select a member file</option>{config.member_populations.map(s=><option key={s.id} value={s.id}>{s.filename} / v{s.id} / {s.rows} rows</option>)}</select></label>
      <label>Maximum existing-customer records to add<input type="number" min="0" step="1" value={settings.max_member_records??1000} onChange={e=>onChange({...settings,max_member_records:Number(e.target.value)})}/></label>
      <p>Prospects already in the incoming file do not count toward this limit. Existing customers who own the campaign product are excluded; other-product customers can be added up to this limit.</p>
    </>}
    {step==="INTAKE" && <>
      <label>Approved partner layout<select value={settings.layout_id||""} onChange={e=>onChange({layout_id:Number(e.target.value)||undefined})}>
        <option value="">Use current published partner layout{config.layouts.find(l=>l.active)?` (${config.layouts.find(l=>l.active)?.display_name})`:""}</option>{config.layouts.map(l=><option key={l.id} value={l.id}>{l.display_name} ({l.format})</option>)}</select></label>
      {config.layouts.filter(l=>settings.layout_id?settings.layout_id===l.id:l.active).map(l=><details key={l.id}><summary>{l.display_name} · column mapping</summary><Values values={l.mapping}/>{l.intake && <><h4>File acceptance checks</h4><Values values={Object.fromEntries(Object.entries(l.intake).filter(([key])=>key!=="expected_columns" && (l.format==="CSV"||!["encoding","delimiter"].includes(key))))}/></>}</details>)}
      {!config.layouts.length && <p>No approved layout for this partner.</p>}
      <Values values={{"Landing folder":config.landing,"Delivery schedule":config.delivery_schedule}}/>
    </>}
    {step==="FILE_STANDARDISATION" && <>
      <p>The stage automatically uses the published file layout pinned at Intake. It renames partner columns to FMG field names and creates the standardized CSV used by the remaining pipeline.</p>
      {config.layouts.filter(l=>intakeLayoutId?l.id===intakeLayoutId:l.active).map(l=><details key={l.id} open><summary>{l.display_name} · source-to-standard mapping</summary><Values values={l.mapping}/></details>)}
      {!config.layouts.length && <p>No published partner layout is available. Intake needs an approved layout before a run can start.</p>}
    </>}
    {ruleStep && step!=="HYGIENE" && <>
      <label>{step==="TOLERANCE"?"Published threshold ruleset":["MEMBER_MATCH","DEDUPLICATION"].includes(step)?"Match key configuration":"Published ruleset"}<select value={settings.ruleset_id||""} onChange={e=>onChange({...settings,ruleset_id:Number(e.target.value)||undefined})}>
        <option value="">{["MEMBER_MATCH","DEDUPLICATION"].includes(step)?"Use effective match key":"Effective at intake"}{!["MEMBER_MATCH","DEDUPLICATION"].includes(step)&&config.ruleset?" · currently v"+config.ruleset:""}</option>{availableRulesets.map(r=><option key={r.id} value={r.id}>{["MEMBER_MATCH","DEDUPLICATION"].includes(step)?(r.display_name||`Matching v${r.version}`):`Pin ${r.display_name||`v${r.version}`}`}{r.section_key&&r.section_key!=="ALL"?` · ${r.section_key.toLowerCase()}`:""}</option>)}</select></label>
      {step==="VALIDATION" && <><label>Published threshold ruleset<select value={settings.threshold_ruleset_id||""} onChange={e=>onChange({...settings,threshold_ruleset_id:Number(e.target.value)||undefined})}>
        <option value="">Use effective threshold rules</option>{availableThresholdRulesets.map(r=><option key={r.id} value={r.id}>Pin {r.display_name||`v${r.version}`}{r.section_key&&r.section_key!=="ALL"?` · ${r.section_key.toLowerCase()}`:" · combined legacy thresholds"}</option>)}</select></label>
        {thresholdRule && <details open><summary>Thresholds · {thresholdRule.display_name}</summary>{(thresholdRule.tolerance_rules||[]).filter(t=>t.partner_id===partnerId||t.partner_id===null).map((t,i)=><p key={i}>{t.step_name} / {t.metric_name} · warn {t.warn_threshold_pct}% / stop {t.stop_threshold_pct}%</p>)}</details>}
        {!availableThresholdRulesets.some(r=>r.section_key==="TOLERANCE") && <p>No published threshold rulesets are available for this partner. Publish one under Business Rules → Threshold rules.</p>}</>}
      {!(["MEMBER_MATCH","DEDUPLICATION"].includes(step)) && <><h4>Configured values{rule?" · v"+rule.version:""}</h4>
      {Object.keys(values).length?<Values values={values}/>:<p>{rule?"No overrides in this ruleset.":"No effective ruleset available."}</p>}</>}
      {step==="HYGIENE" && <details><summary>Standardisation defaults</summary><Values values={config.hygiene_defaults}/></details>}
    </>}
    {["CASS","NCOA"].includes(step) && <>
      <label>Published reference data<select value={settings.reference_id||""} onChange={e=>onChange({...settings,reference_id:Number(e.target.value)||undefined})}><option value="">Use active data at intake</option>
        {refs.map(r=><option key={r.id} value={r.id}>{refLabel(r)}</option>)}</select></label>
      {refs.filter(r=>!settings.reference_id||r.id===settings.reference_id).map(r=><p key={r.id}>{refLabel(r)}</p>)}
      {!refs.length&&<p>No published dataset available.</p>}
      {step==="CASS" && <p>The CASS lookup uses the cleaned address, city, state, and ZIP5. Matching reference rows provide deliverability status and ZIP+4; address corrections are applied when supplied by the reference.</p>}
      {step==="NCOA" && <p>When the person and previous address match an NCOA mover record, their address, city, state, and ZIP+4 are updated to the new address. The post-hygiene audit then evaluates the updated record.</p>}
    </>}
    {step==="DEDUPLICATION" && <p>Duplicate keys use the same published matching rules as Member Match. One record survives for each key; duplicates in the same file and previously mailed campaign records are removed.</p>}
    {step==="STATE_FILTER" && <>
      <h4>Campaign target states</h4>
      <p>The run keeps records from the selected campaign’s target states. A campaign with no state targets allows all valid states.</p>
      {targetCampaigns.length?targetCampaigns.map(c=><div className="pd-state-campaign" key={c.id}><strong>{c.name}</strong><span>{c.states?.length?c.states.join(", "):"All valid states"}</span></div>):<p>No campaigns are configured for this partner.</p>}
      <details open><summary>Valid U.S. state codes · {config.valid_states.length} states and DC</summary>
        <p>Incoming state values must use one of these two-letter postal codes.</p>
        <div className="pd-state-grid">{config.valid_states.map(state=><span className="pd-state-code" key={state.code}><strong>{state.code}</strong><small>{state.name}</small></span>)}</div>
      </details>
    </>}
    {step==="SUPPRESSION" && <>
      <details open><summary>Published suppression lists</summary>
        <p>Deceased and do-not-mail safeguards are always applied. Select any additional lists for this pipeline.</p>
        <fieldset><legend>Available lists</legend>{config.references.filter(r=>["DECEASED","DO_NOT_MAIL","PRIOR_RESPONDERS","POLICYHOLDERS"].includes(r.type)).map(r=>{
          const mandatory=["DECEASED","DO_NOT_MAIL"].includes(r.type);
          return <label key={r.id} className="pd-list-option"><input type="checkbox" disabled={mandatory} checked={mandatory||settings.list_ids?.includes(r.id)||false} onChange={e=>onChange({list_ids:e.target.checked?[...(settings.list_ids||[]),r.id]:(settings.list_ids||[]).filter(id=>id!==r.id)})}/>
            <span><strong>{r.type.replace(/_/g," ")}{mandatory?" · required":""}</strong><br/><small>{refLabel(r)}</small></span></label>;
        })}{!config.references.some(r=>["DECEASED","DO_NOT_MAIL","PRIOR_RESPONDERS","POLICYHOLDERS"].includes(r.type))&&<p>No published suppression lists are available for this partner.</p>}</fieldset>
      </details>
      <h4>Product exclusions · run ruleset</h4>{config.exclusions.length?config.exclusions.map((x,i)=><Values key={i} values={{Product:x.product,"Excluded states":x.states,"Contact cooldown (days)":x.days}}/>):<p>No exclusions configured for this partner’s campaign products.</p>}
    </>}
    {step==="CLIENT_SUPPRESSION" && <>
      <p>Remove records found in the selected partner-owned do-not-mail, opt-out, or just-in-time files. These lists are separate from the required global drops.</p>
      <button type="button" onClick={onRefresh} disabled={!onRefresh}>Refresh published lists</button>
      <fieldset><legend>Published client suppression lists</legend>
        {config.references.filter(r=>r.type==="CLIENT_SUPPRESSION"&&r.partner_id===partnerId).map(r=>{
          const selected=settings.list_ids?.includes(r.id)||false;
          return <label key={r.id} className="pd-list-option"><input type="checkbox" checked={selected} onChange={e=>onChange({...settings,list_ids:e.target.checked?[...(settings.list_ids||[]),r.id]:(settings.list_ids||[]).filter(id=>id!==r.id)})}/>
            <span><strong>{r.name||"Client suppression list"} · v{r.version}</strong><br/><small>{r.rows.toLocaleString()} records · uploaded file {r.file||"—"}</small></span></label>;
        })}
        {!config.references.some(r=>r.type==="CLIENT_SUPPRESSION"&&r.partner_id===partnerId)&&<p>No published client lists for this partner. Upload and approve one in Suppression Lists.</p>}
      </fieldset>
    </>}
    {campaigns && <><h4>Campaign settings</h4>{config.campaigns.length?config.campaigns.map(c=><details key={c.id} open><summary>{c.name} · {c.product}</summary><Values values={{"Campaign code":c.campaign_code,"Offer code":c.offer_code,"Target states":c.states?.length?c.states:"All states","Mail quantity":c.cap,"Control group":c.control_pct+"%","Drop date":c.drop_date,"Run schedule":c.schedule||"Manual"}}/></details>):<p>No campaigns configured for this partner.</p>}</>}
    {step==="NCOA" && Object.keys(config.client_instructions).length>0 && <details open><summary>Published client instructions</summary><Values values={config.client_instructions}/></details>}
    {step==="OUTPUT" && <Values values={config.outputs}/>}
    {step==="TOLERANCE" && <>{!rules.length && <p>No thresholds configured for this ruleset. Create and publish them under Business Rules → Threshold rules.</p>}{rules.length>0 && <details open><summary>Tolerance gates · {settings.ruleset_id?rule?.display_name:"effective baseline"}</summary>{rules.map((t,i)=><p key={i}>{t.step} / {t.scope} · {t.metric} · warn {t.warn}% / stop {t.stop}%</p>)}</details>}</>}
  </section>;
}
