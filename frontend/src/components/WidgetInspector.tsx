import {Filter, SlidersHorizontal} from "lucide-react";

export type Settings = {seed_id?:number;quantity?:number;interval?:number;cap_mode?:string;media_id?:number;prefix?:string;suffix?:string;population_id?:number;layout_id?:number; list_ids?:number[];ruleset_id?:number;mode?:string; states?:string[]; action?:string; reference_id?:number};
export type Widget = {id:number; step:string; name:string; category:string; status:string; version:number; partner_id:number|null; settings:Settings};
type Reference = {id:number; type:string; name:string|null; file:string|null; rows:number; version:number; product:string|null};
type Rule = {id:number;version:number} & Partial<Record<"HYGIENE"|"POST_AUDIT"|"VALIDATION"|"DEDUPLICATION"|"MATCH_KEY"|"SELECTION", Record<string,unknown>>>;
export type Configuration = {
  client_instructions:Record<string,unknown>;
  seed_files:{id:number;rows:number;filename:string}[];
  media_links:{id:number;rows:number;filename:string}[];
  member_populations:{id:number;rows:number;filename:string}[];
  landing:string;delivery_schedule:string;layouts:{id:number;version:number;display_name:string;active:boolean;intake?:Record<string,unknown>;format:string;mapping:Record<string,string>}[];
  campaigns:{id:number;name:string;product:string;states:string[];cap:number;control_pct:number;drop_date:string;schedule:string|null}[];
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

export default function WidgetInspector({widget,config,settings,onChange,description}:{
  widget:Widget;config:Configuration;settings:Settings;onChange:(s:Settings)=>void;description:string;
}) {
  const step=widget.step;
  const ruleStep=["HYGIENE","POST_AUDIT","VALIDATION","MATCH_KEY","DEDUPLICATION","SELECTION"].includes(step);
  const rule=settings.ruleset_id?config.rulesets.find(r=>r.id===settings.ruleset_id):config.rulesets.find(r=>r.version===config.ruleset);
  // Older saved rules may include numeric character offsets from a text editor.
  // The worker consumes the named rule fields only.
  const values=Object.fromEntries(Object.entries(rule?.[step as "HYGIENE"]||{}).filter(([key])=>!/^\d+$/.test(key)));
  const refs=config.references.filter(r=>r.type===(step==="MEMBER_MATCH"?"POLICYHOLDERS":step));
  const rules=config.tolerances.filter(t=>step==="TOLERANCE" || t.step.toUpperCase()===step);
  const campaigns=["SUPPRESSION","SELECTION","STATE_FILTER"].includes(step);
  const source=step==="UNIVERSE"?"Member populations":step==="MEDIA_LINK"?"Campaign media links":step==="SEED_BUILD"?"Test addresses":step==="SPOKEN_KEY"?"Pipeline configuration":step==="INTAKE"?"Layouts & File Uploads":step==="SUPPRESSION"?"Suppression Management":step==="STATE_FILTER"?"Campaigns":step==="OUTPUT"?"Run Monitoring & Downloads":"Rules & Reference Data";
  return <section className="pd-inspector">
    <header><span className="pd-symbol">{step==="STATE_FILTER"?<Filter/>:<SlidersHorizontal/>}</span><div><h3>{widget.name}</h3><small>{source}</small></div></header>
    <p>{description}</p>
    {step==="SEED_BUILD" && <>
      <label>Published test addresses<select value={settings.seed_id||""} onChange={e=>onChange({quantity:1,interval:1,cap_mode:"inside",...settings,seed_id:Number(e.target.value)||undefined})}>
        <option value="">Select a file</option>{config.seed_files.map(s=><option key={s.id} value={s.id}>{s.filename} / v{s.id} / {s.rows} addresses</option>)}</select></label>
      {settings.seed_id && <><label>Maximum test copies<input type="number" min="1" value={settings.quantity??1} onChange={e=>onChange({...settings,quantity:Number(e.target.value)})}/></label>
      <label>Insert one test copy after this many customer letters<input type="number" min="1" value={settings.interval??1} onChange={e=>onChange({...settings,interval:Number(e.target.value)})}/></label>
      <label>Campaign mailing quantity<select value={settings.cap_mode||"inside"} onChange={e=>onChange({...settings,cap_mode:e.target.value})}><option value="inside">Include test copies in the total</option><option value="additional">Add test copies to the customer total</option></select></label>
      <p>Any remaining test copies go at the end of the file.</p></>}
    </>}
    {step==="MEDIA_LINK" && <label>Published campaign media table<select value={settings.media_id||""} onChange={e=>onChange({media_id:Number(e.target.value)||undefined})}>
      <option value="">Select a media table</option>{config.media_links.map(s=><option key={s.id} value={s.id}>{s.filename} / v{s.id} / {s.rows} campaigns</option>)}</select></label>}
    {step==="SPOKEN_KEY" && <>{(["prefix","suffix"] as const).map(field=><label key={field}>Tracking key {field}<input maxLength={16} value={settings[field]||""} onChange={e=>onChange({...settings,[field]:e.target.value.toUpperCase()})}/></label>)}
      <p>Each selected mailpiece gets a unique text identifier in the spoken_key column.</p></>}
    {step==="UNIVERSE" && <label>Published member population<select value={settings.population_id||""} onChange={e=>onChange({population_id:Number(e.target.value)||undefined})}>
      <option value="">Select a member file</option>{config.member_populations.map(s=><option key={s.id} value={s.id}>{s.filename} / v{s.id} / {s.rows} rows</option>)}</select></label>}
    {step==="INTAKE" && <>
      <label>Approved partner layout<select value={settings.layout_id||""} onChange={e=>onChange({layout_id:Number(e.target.value)||undefined})}>
        <option value="">Use current published partner layout{config.layouts.find(l=>l.active)?` (${config.layouts.find(l=>l.active)?.display_name})`:""}</option>{config.layouts.map(l=><option key={l.id} value={l.id}>{l.display_name} ({l.format})</option>)}</select></label>
      {config.layouts.filter(l=>settings.layout_id?settings.layout_id===l.id:l.active).map(l=><details key={l.id}><summary>{l.display_name} · column mapping</summary><Values values={l.mapping}/>{l.intake && <><h4>File acceptance checks</h4><Values values={Object.fromEntries(Object.entries(l.intake).filter(([key])=>key!=="expected_columns" && (l.format==="CSV"||!["encoding","delimiter"].includes(key))))}/></>}</details>)}
      {!config.layouts.length && <p>No approved layout for this partner.</p>}
      <Values values={{"Landing folder":config.landing,"Delivery schedule":config.delivery_schedule}}/>
    </>}
    {ruleStep && <>
      <label>Published ruleset<select value={settings.ruleset_id||""} onChange={e=>onChange({ruleset_id:Number(e.target.value)||undefined})}>
        <option value="">Effective at intake{config.ruleset?" · currently v"+config.ruleset:""}</option>{config.rulesets.map(r=><option key={r.id} value={r.id}>Pin ruleset v{r.version}</option>)}</select></label>
      <h4>Configured values{rule?" · v"+rule.version:""}</h4>
      {Object.keys(values).length?<Values values={values}/>:<p>{rule?"No overrides in this ruleset.":"No effective ruleset available."}</p>}
      {step==="HYGIENE" && <details><summary>Standardisation defaults</summary><Values values={config.hygiene_defaults}/></details>}
    </>}
    {["CASS","NCOA","MEMBER_MATCH"].includes(step) && <>
      <label>Published reference data<select value={settings.reference_id||""} onChange={e=>onChange({...settings,reference_id:Number(e.target.value)||undefined})}><option value="">Use active data at intake</option>
        {refs.map(r=><option key={r.id} value={r.id}>{refLabel(r)}</option>)}</select></label>
      {refs.filter(r=>!settings.reference_id||r.id===settings.reference_id).map(r=><p key={r.id}>{refLabel(r)}</p>)}
      {!refs.length&&<p>No published dataset available.</p>}
    </>}
    {step==="MEMBER_MATCH" && <label>Member eligibility<select value={settings.action||"classify"} onChange={e=>onChange({...settings,action:e.target.value})}><option value="classify">Keep members and prospects</option><option value="exclude_members">Exclude all matched members</option><option value="exclude_product_owners">Exclude campaign product owners</option></select></label>}
    {step==="STATE_FILTER" && <>
      <label>Filter mode<select value={settings.mode||"campaign"} onChange={e=>onChange(e.target.value==="campaign"?{}:{...settings,mode:e.target.value})}><option value="campaign">Use campaign target states</option><option value="include">Include states</option><option value="exclude">Exclude states</option></select></label>
      {settings.mode && <><label>States<select value="" onChange={e=>onChange({...settings,states:[...(settings.states||[]),e.target.value]})}><option value="">Add a state</option>{states.filter(s=>!settings.states?.includes(s)).map(s=><option key={s}>{s}</option>)}</select></label>
      <div className="pd-chips">{settings.states?.map(s=><button key={s} onClick={()=>onChange({...settings,states:settings.states?.filter(x=>x!==s)})}>{s} ×</button>)}</div></>}
    </>}
    {step==="SUPPRESSION" && <>
      <h4>Mandatory global lists</h4>{config.references.filter(r=>!r.product && ["DECEASED","DO_NOT_MAIL"].includes(r.type)).map(r=><p key={r.id}>{refLabel(r)}</p>)}
      <fieldset><legend>Additional approved lists</legend>{config.references.filter(r=>["PRIOR_RESPONDERS","POLICYHOLDERS"].includes(r.type)).map(r=><label key={r.id} className="pd-list-option"><input type="checkbox" checked={settings.list_ids?.includes(r.id)||false} onChange={e=>onChange({list_ids:e.target.checked?[...(settings.list_ids||[]),r.id]:(settings.list_ids||[]).filter(id=>id!==r.id)})}/>{refLabel(r)}</label>)}</fieldset>
      <h4>Product exclusions · run ruleset</h4>{config.exclusions.length?config.exclusions.map((x,i)=><Values key={i} values={{Product:x.product,"Excluded states":x.states,"Contact cooldown (days)":x.days}}/>):<p>No exclusions configured for this partner’s campaign products.</p>}
    </>}
    {campaigns && <><h4>Campaign settings</h4>{config.campaigns.length?config.campaigns.map(c=><details key={c.id} open><summary>{c.name} · {c.product}</summary><Values values={{"Target states":c.states?.length?c.states:"All states","Mail quantity":c.cap,"Control group":c.control_pct+"%","Drop date":c.drop_date,"Run schedule":c.schedule||"Manual"}}/></details>):<p>No campaigns configured for this partner.</p>}</>}
    {["NCOA","STATE_FILTER"].includes(step) && Object.keys(config.client_instructions).length>0 && <details open><summary>Published client instructions</summary><Values values={config.client_instructions}/></details>}
    {step==="OUTPUT" && <Values values={config.outputs}/>}
    {step==="TOLERANCE" && !rules.length && <p>No thresholds configured for this ruleset.</p>}
    {rules.length>0 && <details open><summary>Tolerance gates · run ruleset v{config.ruleset}</summary>{rules.map((t,i)=><p key={i}>{t.step} / {t.scope} · {t.metric} · warn {t.warn}% / stop {t.stop}%</p>)}</details>}
  </section>;
}
