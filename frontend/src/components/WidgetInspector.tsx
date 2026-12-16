import {Filter, SlidersHorizontal} from "lucide-react";

export type Settings = {seed_id?:number;quantity?:number;interval?:number;cap_mode?:string;media_id?:number;campaign_id?:number;campaign_ids?:number[];max_member_records?:number;prefix?:string;suffix?:string;population_id?:number;layout_id?:number; list_ids?:number[];ruleset_id?:number;threshold_ruleset_id?:number;mode?:string; states?:string[]; action?:string; reference_id?:number;reference_s3_key?:string;required_fields?:string[];[key:string]:unknown};
export type Widget = {id:number; step:string; name:string; category:string; status:string; version:number; partner_id:number|null; settings:Settings;custom?:boolean;widget_key?:string;stage_key?:string;execution_mode?:"PYTHON"|"SQL"|"JSON";source_code?:string;description?:string;input_description?:string;output_description?:string;data_owner?:string;settings_schema?:Array<Record<string,unknown>>};
type Reference = {id:number; type:string; name:string|null; file:string|null; rows:number; version:number; product:string|null; partner_id?:number|null};
type Threshold = {partner_id:number|null;step_name:string;metric_name:string;warn_threshold_pct:number;stop_threshold_pct:number};
type Rule = {id:number;version:number;display_name?:string;partner_id?:number|null;section_key?:"ALL"|"VALIDATION"|"HYGIENE"|"MATCHING"|"SCORING"|"TOLERANCE";tolerance_rules?:Threshold[]} & Partial<Record<"HYGIENE"|"POST_AUDIT"|"VALIDATION"|"DEDUPLICATION"|"MATCH_KEY"|"SELECTION", Record<string,unknown>>>;
export type Configuration = {
  client_instructions:Record<string,unknown>;
  valid_states:{name:string;code:string}[];
  seed_files:{id:number;rows:number;filename:string}[];

  member_populations:{id:number;rows:number;filename:string}[];
  member_s3_files:{key:string;filename:string}[];
  landing:string;delivery_schedule:string;layouts:{id:number;version:number;display_name:string;active:boolean;intake?:Record<string,unknown>;format:string;mapping:Record<string,string>}[];
  campaigns:{id:number;name:string;campaign_code?:string|null;offer_code?:string|null;product:string;states:string[];cap:number;control_pct:number;drop_date:string;schedule:string|null}[];
  ruleset:number|null;rulesets:Rule[];references:Reference[];s3_references:{CASS:string[];NCOA:string[]};
  tolerances:{step:string;metric:string;warn:number;stop:number;scope:string}[];
  hygiene_defaults:Record<string,unknown>;outputs:Record<string,string[]>;
};
const states = "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY".split(" ");

function valueText(v:unknown):string {
  if(Array.isArray(v)) return v.map(valueText).join(", ") || "None";
  if(v && typeof v==="object") return Object.entries(v).map(([k,val])=>k+" â†’ "+valueText(val)).join(" Â· ") || "None";
  return String(v ?? "None");
}
function Values({values}:{values:Record<string,unknown>}) {
  return <dl className="pd-values">{Object.entries(values).map(([k,v])=><div key={k}><dt>{k.replace(/_/g," ")}</dt><dd>{valueText(v)}</dd></div>)}</dl>;
}
function refLabel(r:Reference){return (r.name||r.file||r.type)+" Â· v"+r.version+" Â· "+(r.product||"Global")+" Â· "+r.rows.toLocaleString()+" rows";}

export default function WidgetInspector({widget,config,settings,onChange,description,intakeLayoutId,partnerId,selectedCampaignId,qcCampaignId,hasMediaLink,onRefresh,cassSettings,onCassChange,showStepThreshold=false,toleranceSteps}:{
  widget:Widget;config:Configuration;settings:Settings;onChange:(s:Settings)=>void;description:string;intakeLayoutId?:number;partnerId?:number;selectedCampaignId?:number;qcCampaignId?:number;hasMediaLink?:boolean;onRefresh?:()=>void;cassSettings?:Settings;onCassChange?:(s:Settings)=>void;showStepThreshold?:boolean;toleranceSteps?:string[];
}) {
  const step=widget.step;
  const ruleStep=["FILE_STANDARDISATION","HYGIENE","VALIDATION","SELECTION","TOLERANCE","MEMBER_MATCH","DEDUPLICATION"].includes(step);
  const neededSection=step==="TOLERANCE"?"TOLERANCE":(["FILE_STANDARDISATION","VALIDATION","POST_AUDIT"].includes(step)?"VALIDATION":step==="HYGIENE"?"HYGIENE":["MEMBER_MATCH","DEDUPLICATION"].includes(step)?"MATCHING":"SCORING");
  const matchingRuleset=config.rulesets.find(r=>(r.section_key==="MATCHING"||r.section_key==="ALL")&&(r.partner_id==null||r.partner_id===partnerId));
  const availableRulesets=config.rulesets.filter(r=>["MEMBER_MATCH","DEDUPLICATION"].includes(step)?(r.section_key==="MATCHING"||r.section_key==="ALL"):(r.section_key||"ALL")==="ALL"||r.section_key===neededSection)
    .filter(r=>r.partner_id==null||r.partner_id===partnerId);
  const availableThresholdRulesets=config.rulesets.filter(r=>(r.section_key||"ALL")==="ALL"||r.section_key==="TOLERANCE")
    .filter(r=>r.partner_id==null||r.partner_id===partnerId);
  const localToleranceSteps=showStepThreshold
    ?(toleranceSteps||(["FILE_STANDARDISATION","HYGIENE","CASS","NCOA","MEDIA_LINK","UNIVERSE","MEMBER_MATCH","PROSPECT_SPLIT","SUPPRESSION","STATE_FILTER","DEDUPLICATION","CLIENT_SUPPRESSION","SEED_BUILD","SELECTION","POST_AUDIT","SPOKEN_KEY","FULFILMENT_QC","OUTPUT"].includes(step)?[step]:[]))
    :[];
  const pinnedRule=settings.ruleset_id?config.rulesets.find(r=>r.id===settings.ruleset_id):undefined;
  const rule=pinnedRule || config.rulesets.find(r=>r.version===config.ruleset && ((r.section_key||"ALL")==="ALL"||r.section_key===neededSection) && (r.partner_id==null||r.partner_id===partnerId));
  const thresholdRule=settings.threshold_ruleset_id?config.rulesets.find(r=>r.id===settings.threshold_ruleset_id):undefined;
  const validationRule=step==="VALIDATION"?(thresholdRule||rule):rule;
  // Older saved rules may include numeric character offsets from a text editor.
  // The worker consumes the named rule fields only.
  const values=Object.fromEntries(Object.entries(step==="FILE_STANDARDISATION"?validationRule?.VALIDATION||{}:validationRule?.[step as "HYGIENE"]||{}).filter(([key])=>!/^\d+$/.test(key)));
  const postalStep=step==="HYGIENE"?"CASS":step;
  const postalSettings=step==="HYGIENE"?(cassSettings||{}):settings;
  const onPostalChange=step==="HYGIENE"?(onCassChange||onChange):onChange;
  const refs=config.references.filter(r=>r.type===(step==="MEMBER_MATCH"?"POLICYHOLDERS":step==="HYGIENE"?"CASS":step));
  const globalSuppressionLists=config.references.filter(r=>["DECEASED","DO_NOT_MAIL","PRIOR_RESPONDERS","POLICYHOLDERS"].includes(r.type)&&(r.partner_id==null||r.partner_id===partnerId));
  const rules=step==="TOLERANCE"?(rule?.section_key==="TOLERANCE"?(rule.tolerance_rules||[]).filter(t=>t.partner_id===partnerId||t.partner_id===null).map(t=>({step:t.step_name,metric:t.metric_name,warn:t.warn_threshold_pct,stop:t.stop_threshold_pct,scope:t.partner_id===null?"Global":"Partner"})):config.tolerances):config.tolerances.filter(t=>t.step.toUpperCase()===step);
  const campaigns=step==="SELECTION";
  const qcCampaign=config.campaigns.find(c=>c.id===qcCampaignId);
  const stateFilterCampaignId=selectedCampaignId??settings.campaign_id;
  const targetCampaigns=stateFilterCampaignId==null?[]:config.campaigns.filter(c=>c.id===stateFilterCampaignId);
  const source=widget.custom?`${widget.execution_mode} custom widget · ${widget.stage_key}`:step==="UNIVERSE"?"Member populations":step==="MEDIA_LINK"?"Campaign selection":step==="SEED_BUILD"?"SD file records":step==="SPOKEN_KEY"?"Pipeline configuration":step==="FULFILMENT_QC"?"Output quality checks":step==="INTAKE"||step==="FILE_STANDARDISATION"?"Layouts & File Uploads":step==="HYGIENE"?"Address cleanup":step==="CASS"?"Postal verification":step==="NCOA"?"Address updates":step==="SUPPRESSION"?"Global drops":step==="CLIENT_SUPPRESSION"?"Partner opt-outs & JIT lists":step==="STATE_FILTER"?"Campaign target states":step==="DEDUPLICATION"?"Matching rules":step==="OUTPUT"?"Run Monitoring & Downloads":"Rules & Reference Data";
  return <section className="pd-inspector">
    <header><span className="pd-symbol">{step==="STATE_FILTER"?<Filter/>:<SlidersHorizontal/>}</span><div><h3>{widget.name}</h3><small>{source}</small></div></header>
    <p>{description}</p>
    {widget.custom&&<><h4>Custom widget settings</h4><p>{widget.description||"No description provided."}</p><div className="pd-custom-settings">{(widget.settings_schema||[]).map(field=>{
      const key=String(field.key||"");const fieldType=String(field.field_type||"string");const label=String(field.label||key);const value=settings[key]??widget.settings[key]??(fieldType==="boolean"?false:"");
      return <label key={key}>{label}{fieldType==="select"?<select value={String(value)} onChange={event=>{const option=(Array.isArray(field.options)?field.options:[]).find(item=>String(item)===event.target.value);onChange({...settings,[key]:option});}}>{(Array.isArray(field.options)?field.options:[]).map(option=><option key={String(option)} value={String(option)}>{String(option)}</option>)}</select>:<input type={fieldType==="number"||fieldType==="integer"?"number":fieldType==="boolean"?"checkbox":"text"} checked={fieldType==="boolean"?Boolean(value):undefined} value={fieldType==="boolean"?undefined:String(value)} min={typeof field.min==="number"?field.min:undefined} max={typeof field.max==="number"?field.max:undefined} onChange={event=>onChange({...settings,[key]:fieldType==="boolean"?event.target.checked:fieldType==="number"?Number(event.target.value):fieldType==="integer"?parseInt(event.target.value,10):event.target.value})}/>}</label>;
    })}</div><details><summary>Widget contract & code</summary><p>Input: {widget.input_description||"Candidate records"} · Output: {widget.output_description||"Updated records"} · Owner: {widget.data_owner||"MarketFlow"}</p><pre className="pd-custom-code">{widget.source_code}</pre></details></>}
    {["MEMBER_MATCH","DEDUPLICATION"].includes(step) && <><h4>Match key</h4><p>{step==="MEMBER_MATCH"?"Select the published match key configuration used to compare incoming records with FMG member holdings.":"Select the published match key configuration used to find duplicate records in this file."}</p>{(pinnedRule||matchingRuleset)?.MATCH_KEY && <details open><summary>Configured match fields</summary><Values values={(pinnedRule||matchingRuleset)!.MATCH_KEY as Record<string,unknown>}/></details>}{!availableRulesets.length&&<p>No published matching rules are available for this partner. Publish a matching configuration in Business Rules.</p>}</>}
    {step==="SEED_BUILD" && <>
      <p>Select a published SD file from SD file records. Its records enter at the start of the run and pass through the same validation, address, member, state, and suppression checks as other records.</p>
      <label>Published SD file<select value={settings.seed_id||""} onChange={e=>onChange({quantity:1,interval:1,cap_mode:"inside",...settings,seed_id:Number(e.target.value)||undefined})}>
        <option value="">Select a published SD file</option>{config.seed_files.map(s=><option key={s.id} value={s.id}>{s.filename} / v{s.id} / {s.rows} records</option>)}</select></label>
      {!config.seed_files.length && <p>No SD files are published for this partner. Upload and publish one in SD file records, then refresh this pipeline.</p>}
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
          <span><strong>{c.name}</strong><br/><small>Campaign: {c.campaign_code||"â€”"} Â· Offer: {c.offer_code||"â€”"}</small></span></label>;
      }):<p>No campaigns are configured for this partner.</p>}</fieldset>
      {config.campaigns.length>0 && settings.campaign_id===undefined && settings.campaign_ids?.length!==1 && <p role="alert">Choose one campaign for this pipeline.</p>}
    </>}
    {step==="SPOKEN_KEY" && <>{(["prefix","suffix"] as const).map(field=><label key={field}>Spoken key {field}<input maxLength={16} value={settings[field]||""} onChange={e=>onChange({...settings,[field]:e.target.value.toUpperCase()})}/></label>)}
      <p>A unique spoken_key is attached to every processed record and included in both the mailing and rejects CSV files.</p></>}
    {step==="FULFILMENT_QC" && <>
      <p>QC runs after selection and spoken-key generation. Any failed check pauses the run for review before the output files are delivered.</p>
      <p>Campaign mail quantity cap: <strong>{qcCampaign?qcCampaign.cap.toLocaleString():"Uses the campaign selected for this run"}</strong>. QC pauses the run only if the selected records exceed this cap.</p>
      <fieldset><legend>Mandatory mail output fields</legend>
        {["first_name","last_name","address_1","city","state","zip","key_code","spoken_key","dob","last_mailed_date"].map(field=>{
          const required=settings.required_fields??["first_name","last_name","address_1","city","state","zip","key_code","spoken_key"];
          const fixed=["key_code","spoken_key"].includes(field);
          return <label key={field} className="pd-list-option"><input type="checkbox" checked={required.includes(field)} disabled={fixed} onChange={e=>onChange({...settings,required_fields:e.target.checked?[...required,field]:required.filter(value=>value!==field)})}/>
            <span>{field.replace(/_/g," ")}{fixed?" Â· always required":""}</span></label>;
        })}
      </fieldset>
      <p>QC also checks the output column structure and confirms the mailing count does not exceed the campaign limit.</p>
    </>}
    {step==="UNIVERSE" && <>
      <label>Member holdings file<select value={settings.member_s3_key?`s3:${settings.member_s3_key}`:settings.population_id?`db:${settings.population_id}`:""} onChange={e=>{const value=e.target.value;onChange({...settings,population_id:value.startsWith("db:")?Number(value.slice(3))||undefined:undefined,member_s3_key:value.startsWith("s3:")?value.slice(3):undefined,max_member_records:settings.max_member_records??1000})}}>
        <option value="">Select a member file</option>
        {config.member_s3_files.length>0&&<optgroup label="S3 member holdings">{config.member_s3_files.map(file=><option key={file.key} value={`s3:${file.key}`}>{file.key}</option>)}</optgroup>}
        {config.member_populations.length>0&&<optgroup label="Previously uploaded files">{config.member_populations.map(s=><option key={s.id} value={`db:${s.id}`}>{s.filename} / v{s.id} / {s.rows} rows</option>)}</optgroup>}
      </select></label>
      <p>Upload a CSV to <code>reference/&lt;partner-code&gt;/member-holdings/</code> in the configured S3 bucket, then refresh this page to see it here.</p>
      <label>Maximum existing-customer records to add<input type="number" min="0" step="1" value={settings.max_member_records??1000} onChange={e=>onChange({...settings,max_member_records:Number(e.target.value)})}/></label>
      <p>Prospects already in the incoming file do not count toward this limit. Existing customers who own the campaign product are excluded; other-product customers can be added up to this limit.</p>
    </>}
    {step==="INTAKE" && <>
      <label>Approved partner layout<select value={settings.layout_id||""} onChange={e=>onChange({layout_id:Number(e.target.value)||undefined})}>
        <option value="">Use current published partner layout{config.layouts.find(l=>l.active)?` (${config.layouts.find(l=>l.active)?.display_name})`:""}</option>{config.layouts.map(l=><option key={l.id} value={l.id}>{l.display_name} ({l.format})</option>)}</select></label>
      {config.layouts.filter(l=>settings.layout_id?settings.layout_id===l.id:l.active).map(l=><details key={l.id}><summary>{l.display_name} Â· column mapping</summary><Values values={l.mapping}/>{l.intake && <><h4>File acceptance checks</h4><Values values={Object.fromEntries(Object.entries(l.intake).filter(([key])=>key!=="expected_columns" && (l.format==="CSV"||!["encoding","delimiter"].includes(key))))}/></>}</details>)}
      {!config.layouts.length && <p>No approved layout for this partner.</p>}
      <Values values={{"Landing folder":config.landing,"Delivery schedule":config.delivery_schedule}}/>
    </>}
    {step==="FILE_STANDARDISATION" && <>
      <p>The stage automatically uses the published file layout pinned at Intake. It renames partner columns to FMG field names and creates the standardized CSV used by the remaining pipeline.</p>
      <label>Published Validation ruleset<select value={settings.ruleset_id||""} onChange={e=>onChange({...settings,ruleset_id:Number(e.target.value)||undefined})}>
        <option value="">Use latest published Validation ruleset</option>{availableRulesets.filter(r=>r.section_key==="VALIDATION").map(r=><option key={r.id} value={r.id}>{r.display_name||`Validation v${r.version}`}</option>)}
      </select></label>
      {validationRule && <details><summary>Validation fields used for standardisation · v{validationRule.version}</summary><Values values={values}/></details>}
      {config.layouts.filter(l=>intakeLayoutId?l.id===intakeLayoutId:l.active).map(l=><details key={l.id} open><summary>{l.display_name} Â· source-to-standard mapping</summary><Values values={l.mapping}/></details>)}
      {!config.layouts.length && <p>No published partner layout is available. Intake needs an approved layout before a run can start.</p>}
    </>}
    {step==="HYGIENE" && <>
      <h4>Address text cleanup</h4>
      <p>Applies casing, spacing, street-type, directional, and apartment/unit formatting before postal verification.</p>
      <details><summary>Standardization defaults</summary><Values values={config.hygiene_defaults}/></details>
    </>}
    {ruleStep && step!=="HYGIENE" && step!=="FILE_STANDARDISATION" && !(step==="VALIDATION"&&showStepThreshold) && <>
      {step==="VALIDATION" ? <label>Published threshold ruleset<select value={settings.threshold_ruleset_id||""} onChange={e=>onChange({...settings,threshold_ruleset_id:Number(e.target.value)||undefined,ruleset_id:undefined})}>
        <option value="">Use effective threshold rules</option>{availableThresholdRulesets.map(r=><option key={r.id} value={r.id}>{r.display_name||`Ruleset v${r.version}`}{r.section_key&&r.section_key!=="ALL"?` Â· ${r.section_key.toLowerCase()}`:" Â· combined legacy thresholds"}</option>)}</select></label>
      : <label>{step==="TOLERANCE"?"Published threshold ruleset":["MEMBER_MATCH","DEDUPLICATION"].includes(step)?"Match key configuration":"Published ruleset"}<select value={settings.ruleset_id||""} onChange={e=>onChange({...settings,ruleset_id:Number(e.target.value)||undefined})}>
        <option value="">{["MEMBER_MATCH","DEDUPLICATION"].includes(step)?"Use latest published match key":"Use latest published ruleset"}{!["MEMBER_MATCH","DEDUPLICATION"].includes(step)&&config.ruleset?" Â· currently v"+config.ruleset:""}</option>{availableRulesets.map(r=><option key={r.id} value={r.id}>{["MEMBER_MATCH","DEDUPLICATION"].includes(step)?(r.display_name||`Matching v${r.version}`):`Pin ${r.display_name||`v${r.version}`}`}{r.section_key&&r.section_key!=="ALL"?` Â· ${r.section_key.toLowerCase()}`:""}</option>)}</select></label>
      }
      {step==="VALIDATION" && <>
        {thresholdRule && <details open><summary>Thresholds Â· {thresholdRule.display_name}</summary>
          <p>Age filter: {String(thresholdRule.VALIDATION?.min_age??"No minimum")} to {String(thresholdRule.VALIDATION?.max_age??"No maximum")} years.</p>
          {(thresholdRule.tolerance_rules||[]).filter(t=>t.partner_id===partnerId||t.partner_id===null).map((t,i)=><p key={i}>{t.step_name} rejection rate Â· warn {t.warn_threshold_pct}% / stop {t.stop_threshold_pct}%</p>)}</details>}
        {!availableThresholdRulesets.some(r=>r.section_key==="TOLERANCE") && <p>No published threshold rulesets are available for this partner. Publish one under Business Rules â†’ Threshold rules.</p>}</>}
      {!(["MEMBER_MATCH","DEDUPLICATION"].includes(step)) && <><h4>Configured values{validationRule?" Â· v"+validationRule.version:""}</h4>
      {Object.keys(values).length?<Values values={values}/>:<p>{validationRule?"No overrides in this ruleset.":"No effective ruleset available."}</p>}</>}
    </>}
    {(["CASS","NCOA"].includes(step)||step==="HYGIENE") && <>
      {step==="HYGIENE"&&<h4>CASS verification and ZIP+4</h4>}
      <label>{postalStep==="CASS"?"CASS dataset":"NCOA dataset"}<select value={postalSettings.reference_s3_key?`s3:${postalSettings.reference_s3_key}`:postalSettings.reference_id?`ref:${postalSettings.reference_id}`:""} onChange={e=>{const value=e.target.value;if(value.startsWith("s3:"))onPostalChange({...postalSettings,reference_id:undefined,reference_s3_key:value.slice(3)});else onPostalChange({...postalSettings,reference_s3_key:undefined,reference_id:value.startsWith("ref:")?Number(value.slice(4))||undefined:undefined})}}><option value="">Use active data at intake</option>
        {refs.map(r=><option key={`ref-${r.id}`} value={`ref:${r.id}`}>Registered · {refLabel(r)}</option>)}
        {(config.s3_references?.[postalStep as "CASS"|"NCOA"]||[]).map(key=><option key={key} value={`s3:${key}`}>S3 · {key}</option>)}</select></label>
      {postalSettings.reference_s3_key&&<p>Pipeline will read this object directly from S3: {postalSettings.reference_s3_key}</p>}
      {!refs.length&&!(config.s3_references?.[postalStep as "CASS"|"NCOA"]||[]).length&&<p>No published dataset or S3 object is available for this stage.</p>}
      {postalStep==="CASS" && <p>Checks the cleaned address, city, state, and ZIP5 against the selected CASS reference. Verified addresses receive ZIP+4 and delivery-point status; unverified addresses are rejected from the mailing output.</p>}
      {step==="NCOA" && <p>When the person and previous address match NCOA mover data, the address, city, state, and ZIP+4 are updated to the new address.</p>}
    </>}
    {step==="DEDUPLICATION" && <p>Duplicate keys use the same published matching rules as Member Match. One record survives for each key; duplicates in the same file and previously mailed campaign records are removed.</p>}
    {step==="STATE_FILTER" && <>
      <h4>Campaign target states</h4>
      <p>The run keeps records from the selected campaign’s target states. A campaign with no state targets allows all valid states.</p>
      {selectedCampaignId!=null?<p>Campaign is selected automatically from Media link.</p>:hasMediaLink?<p>Select a campaign in Media link to use its target states here.</p>:<label>Campaign for state filter<select value={settings.campaign_id||""} onChange={e=>onChange({...settings,campaign_id:Number(e.target.value)||undefined})}><option value="">Select a campaign</option>{config.campaigns.map(c=><option key={c.id} value={c.id}>{c.name}</option>)}</select></label>}
      {targetCampaigns.map(c=><div className="pd-state-campaign" key={c.id}><strong>{c.name}</strong><span>{c.states?.length?c.states.join(", "):"All valid states"}</span></div>)}
      {!targetCampaigns.length&&<p>{config.campaigns.length?hasMediaLink?"No campaign is selected in Media link yet.":"Choose a campaign to view its target states.":"No campaigns are configured for this partner."}</p>}
    </>}
    {step==="SUPPRESSION" && <>
      <details open><summary>Published suppression lists</summary>
        <p>Deceased and do-not-mail safeguards are always applied. Select any additional lists for this pipeline.</p>
        <fieldset><legend>Available lists</legend>{globalSuppressionLists.map(r=>{
          const mandatory=["DECEASED","DO_NOT_MAIL"].includes(r.type);
          return <label key={r.id} className="pd-list-option"><input type="checkbox" disabled={mandatory} checked={mandatory||settings.list_ids?.includes(r.id)||false} onChange={e=>onChange({list_ids:e.target.checked?[...(settings.list_ids||[]),r.id]:(settings.list_ids||[]).filter(id=>id!==r.id)})}/>
            <span><strong>{r.type.replace(/_/g," ")}{mandatory?" Â· required":""}</strong><br/><small>{refLabel(r)}</small></span></label>;
        })}{!globalSuppressionLists.length&&<p>No published suppression lists are available for this partner.</p>}</fieldset>
      </details>
      <button type="button" onClick={onRefresh} disabled={!onRefresh}>Refresh published lists</button>
    </>}
    {step==="CLIENT_SUPPRESSION" && <>
      <h4>Published client suppression lists</h4>
      <p>Select the approved opt-out, do-not-mail, or just-in-time lists for this partner.</p>
      <fieldset><legend>Available lists</legend>
        {config.references.filter(r=>r.type==="CLIENT_SUPPRESSION"&&r.partner_id===partnerId).map(r=>{
          const selected=settings.list_ids?.includes(r.id)||false;
          return <label key={r.id} className="pd-list-option"><input type="checkbox" checked={selected} onChange={e=>onChange({...settings,list_ids:e.target.checked?[...(settings.list_ids||[]),r.id]:(settings.list_ids||[]).filter(id=>id!==r.id)})}/>
            <span><strong>{r.name||"Client suppression list"} / v{r.version}</strong><br/><small>{r.rows.toLocaleString()} records / uploaded file {r.file||"—"}</small></span></label>;
        })}
        {!config.references.some(r=>r.type==="CLIENT_SUPPRESSION"&&r.partner_id===partnerId)&&<p>No approved client lists for this partner. Submit and approve one in Suppression Lists, then refresh the pipeline configuration.</p>}
      </fieldset>
      <button type="button" onClick={onRefresh} disabled={!onRefresh}>Refresh published lists</button>
    </>}
    {campaigns && <><h4>Campaign settings</h4>{config.campaigns.length?config.campaigns.map(c=><details key={c.id} open><summary>{c.name} Â· {c.product}</summary><Values values={{"Campaign code":c.campaign_code,"Offer code":c.offer_code,"Target states":c.states?.length?c.states:"All states","Mail quantity":c.cap,"Control group":c.control_pct+"%","Drop date":c.drop_date,"Run schedule":c.schedule||"Manual"}}/></details>):<p>No campaigns configured for this partner.</p>}</>}
    {step==="NCOA" && Object.keys(config.client_instructions).length>0 && <details open><summary>Published client instructions</summary><Values values={config.client_instructions}/></details>}
    {step==="OUTPUT" && <Values values={config.outputs}/>}
    {step==="TOLERANCE" && <>{!rules.length && <p>No thresholds configured for this ruleset. Create and publish them under Business Rules â†’ Threshold rules.</p>}{rules.length>0 && <details open><summary>Tolerance gates Â· {settings.ruleset_id?rule?.display_name:"effective baseline"}</summary>{rules.map((t,i)=><p key={i}>{t.step} / {t.scope} Â· {t.metric} Â· warn {t.warn}% / stop {t.stop}%</p>)}</details>}</>}
    {localToleranceSteps.length>0 && <fieldset><legend>Stage tolerance rules</legend><p>Client Rules is skipped. Choose a published Tolerance ruleset for each stage, or use the run's default threshold rules.</p>{localToleranceSteps.map(toleranceStep=>{
      const targetSettings=toleranceStep==="CASS"?(cassSettings||{}):settings;
      const updateTarget=toleranceStep==="CASS"?(onCassChange||onChange):onChange;
      const toleranceId=targetSettings.threshold_ruleset_id;
      const options=config.rulesets.filter(r=>r.section_key==="TOLERANCE"&&(r.partner_id==null||r.partner_id===partnerId));
      const selected=config.rulesets.find(r=>r.id===toleranceId);
      const thresholdRows=(selected?.tolerance_rules||[]).filter(row=>row.step_name.toUpperCase()===toleranceStep&&(row.partner_id===partnerId||row.partner_id===null));
      const threshold=thresholdRows.find(row=>row.partner_id===partnerId)||thresholdRows.find(row=>row.partner_id===null);
      return <label key={toleranceStep}>{toleranceStep.replace(/_/g," ")} threshold ruleset<select value={toleranceId||""} onChange={event=>updateTarget({...targetSettings,threshold_ruleset_id:Number(event.target.value)||undefined})}>
        <option value="">Use run's default threshold rules</option>{options.map(option=>{
          const rows=(option.tolerance_rules||[]).filter(row=>row.step_name.toUpperCase()===toleranceStep&&(row.partner_id===partnerId||row.partner_id===null));
          const item=rows.find(row=>row.partner_id===partnerId)||rows.find(row=>row.partner_id===null);
          const suffix=item?` · warn ${item.warn_threshold_pct}% / stop ${item.stop_threshold_pct}%`:" · no threshold for this stage";
          return <option key={option.id} value={option.id}>{option.display_name||`Tolerance v${option.version}`}{suffix}</option>;
        })}</select>{toleranceId&&!threshold&&<small>The selected ruleset has no threshold row for {toleranceStep.replace(/_/g," ")}.</small>}{!options.length&&<small>No published Tolerance rulesets are available for this partner.</small>}</label>;
    })}</fieldset>}
  </section>;
}
