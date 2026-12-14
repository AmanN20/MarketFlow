import { useState } from "react";

type Rules = Record<string, unknown>;
export type RuleSectionKey = "VALIDATION" | "HYGIENE" | "MATCHING" | "SCORING" | "TOLERANCE";
type SectionKey = "validation" | "hygiene" | "matchKey" | "scoring";
type FormRules = Record<SectionKey, Rules>;

const fieldChoices = ["first_name", "last_name", "address_1", "address_2", "city", "state", "zip", "zip5", "dob", "last_mailed_date"];
const stateCodes = "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split(" ");
const card: React.CSSProperties = { border: "1px solid #D5DDD6", borderRadius: 6, padding: 14, marginTop: 14, background: "#FBFCFA" };
const grid: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(170px, 1fr))", gap: 10 };
const label: React.CSSProperties = { display: "grid", gap: 5, color: "#334155", fontSize: 12, fontWeight: 600 };
const input: React.CSSProperties = { boxSizing: "border-box", width: "100%", padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4, fontSize: 12.5, background: "white" };
const button: React.CSSProperties = { border: "1px solid #C0D2C5", borderRadius: 4, padding: "6px 9px", background: "#E5EEE4", color: "#162623", cursor: "pointer", fontSize: 12 };

function list(value: unknown): string[] { return Array.isArray(value) ? value.map(String) : []; }
function map(value: unknown): Record<string, unknown> { return value && typeof value === "object" && !Array.isArray(value) ? value as Rules : {}; }
function numberValue(value: unknown): string { return value === null || value === undefined ? "" : String(value); }

export default function RulesetFields({ form, onChange, sectionKey = "VALIDATION" }: { form: FormRules; onChange: (change: Partial<FormRules>) => void; sectionKey?: RuleSectionKey }) {
  const set = (section: SectionKey, key: string, value: unknown) => onChange({ [section]: { ...form[section], [key]: value } });
  const remove = (section: SectionKey, key: string) => { const next = { ...form[section] }; delete next[key]; onChange({ [section]: next }); };
  const numeric = (section: SectionKey, key: string, value: string) => value === "" ? remove(section, key) : set(section, key, Number(value));
  const phaseRules = Array.isArray(form.validation.phase_rules) ? form.validation.phase_rules.map(map) : [];
  const changeRule = (i:number,key:string,value:string|number)=>set("validation","phase_rules",phaseRules.map((r,j)=>i===j?{...r,[key]:value}:r));
  const bands = Array.isArray(form.scoring.age_bands) ? form.scoring.age_bands.map(map) : [];
  const setBand = (index: number, key: string, value: string) => set("scoring", "age_bands", bands.map((band, i) => i === index ? { ...band, [key]: key === "name" ? value : Number(value) } : band));

  return <>
    {sectionKey === "VALIDATION" && <>
    <section style={card}><h4 style={{ margin: "0 0 12px" }}>Validation</h4>
      <TagList title="Required fields" values={list(form.validation.required_fields)} suggestions={fieldChoices} onChange={(value) => set("validation", "required_fields", value)} />
      <div style={{ ...grid, marginTop: 12 }}><NumberInput title="Minimum age" value={form.validation.min_age} onChange={(value) => numeric("validation", "min_age", value)} /><NumberInput title="Maximum age" value={form.validation.max_age} onChange={(value) => numeric("validation", "max_age", value)} /></div>
      <TagList title="Values treated as junk" values={list(form.validation.junk_values)} onChange={(value) => set("validation", "junk_values", value)} />
      <label style={{ ...label, marginTop: 12, display: "flex", alignItems: "center" }}><input type="checkbox" checked={Object.prototype.hasOwnProperty.call(form.validation, "valid_state_codes")} onChange={(event) => event.target.checked ? set("validation", "valid_state_codes", stateCodes) : remove("validation", "valid_state_codes")} /> Customize valid state codes</label>
      {Object.prototype.hasOwnProperty.call(form.validation, "valid_state_codes") && <StateCheckboxes title="Valid state codes" description="Only selected states pass validation." values={list(form.validation.valid_state_codes)} onChange={(value) => set("validation", "valid_state_codes", value)} />}
    </section>

    <section style={card}><h4>Rules before and after address cleaning</h4>
      <p style={hint}>A rule runs when the percentage of matching rows exceeds its threshold. Use the Post-hygiene audit stage for after-cleaning rules.</p>
      {phaseRules.map((r,i)=><fieldset key={i} style={grid}><legend>Rule {i+1}</legend>
        {Object.entries({phase:["before","after"],field:["first_name","last_name","address_1","city","state","zip","dob"],condition:["blank","equals"],action:["alert","drop"]}).map(([k,choices])=><label key={k} style={label}>{k}<select style={input} value={String(r[k])} onChange={e=>changeRule(i,k,e.target.value)}>{choices.map(c=><option key={c}>{c}</option>)}</select></label>)}
        {r.condition==="equals" && <label style={label}>Value<input style={input} value={String(r.value||"")} onChange={e=>changeRule(i,"value",e.target.value)}/></label>}
        <label style={label}>More than (%)<input style={input} type="number" min="0" max="100" step="any" value={Number(r.threshold)} onChange={e=>changeRule(i,"threshold",Number(e.target.value))}/></label>
        <button type="button" style={button} onClick={()=>set("validation","phase_rules",phaseRules.filter((_,j)=>j!==i))}>Remove rule</button></fieldset>)}
      <button type="button" style={button} onClick={()=>set("validation","phase_rules",[...phaseRules,{phase:"before",field:"address_1",condition:"blank",action:"alert",threshold:1}])}>Add rule</button>
    </section>
    </>}
    {sectionKey === "HYGIENE" && <section style={card}><h4 style={{ margin: "0 0 5px" }}>Hygiene</h4>
      <p style={hint}>Automatic cleanup applies to every run: name and city casing, extra spaces, full state names, common street and direction abbreviations, and apartment or suite details.</p>
      <p style={hint}>Postal address verification and ZIP+4 assignment happen in the CASS stage.</p>
      <HygieneMappings rules={form.hygiene} onChange={(key,value)=>set("hygiene",key,value)} />
      <TagList title="Additional combined address columns" values={list(form.hygiene.combined_address_fields)} onChange={value=>set("hygiene","combined_address_fields",value)}/>
    </section>}

    {sectionKey === "MATCHING" && <section style={card}><h4 style={{ margin: "0 0 12px" }}>Matching and deduplication</h4>
      <TagList title="Fields in match key" values={list(form.matchKey.fields)} suggestions={fieldChoices} onChange={(value) => set("matchKey", "fields", value)} />
      <div style={{ ...grid, marginTop: 12 }}><label style={label}>Field separator<input value={String(form.matchKey.separator ?? "|")} onChange={(e) => set("matchKey", "separator", e.target.value)} style={input} /></label></div>
      <p style={hint}>When duplicates match, the most recent and complete record survives.</p>
    </section>}

    {sectionKey === "SCORING" && <section style={card}><h4 style={{ margin: "0 0 12px" }}>Selection scoring</h4>
      <p style={hint}>Every record starts at 0 points. The boosts below determine its ranking.</p>
      <div style={grid}><NumberInput title="Preferred state boost" value={form.scoring.state_boost} onChange={(value) => numeric("scoring", "state_boost", value)} /></div>
      <StateCheckboxes title="Preferred state codes" description="Records in these states receive the preferred state boost." values={list(form.scoring.preferred_states)} onChange={(value) => set("scoring", "preferred_states", value)} />
      <Mapping title="Record attribute boosts (field=value → points)" values={map(form.scoring.attribute_boosts)} numeric onChange={(value) => set("scoring", "attribute_boosts", value)} />
      <p style={hint}>Use state=IL, city=Chicago, or zip=60601 to add points only to matching records. Values are case-insensitive; ZIP matches use ZIP5.</p>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: 16 }}><strong style={{ fontSize: 12 }}>Age bands</strong><button type="button" style={button} onClick={() => set("scoring", "age_bands", [...bands, { name: "", min_age: 18, max_age: 35, score: 0 }])}>Add age band</button></div>
      {bands.map((band, index) => <div key={index} style={{ ...grid, marginTop: 8, alignItems: "end" }}><label style={label}>Name<input value={String(band.name ?? "")} onChange={(e) => setBand(index, "name", e.target.value)} style={input} /></label>{([ ["min_age", "From age"], ["max_age", "To age"], ["score", "Score boost"] ] as const).map(([key, title]) => <NumberInput key={key} title={title} value={band[key]} onChange={(value) => setBand(index, key, value)} />)}<button type="button" style={button} onClick={() => set("scoring", "age_bands", bands.filter((_, i) => i !== index))}>Remove</button></div>)}
    </section>}
  </>;
}

const hint: React.CSSProperties = { color: "#64748B", fontSize: 12, margin: "6px 0 12px" };
function NumberInput({ title, value, onChange }: { title: string; value: unknown; onChange: (value: string) => void }) { return <label style={label}>{title}<input type="number" value={numberValue(value)} onChange={(e) => onChange(e.target.value)} style={input} /></label>; }

function StateCheckboxes({ title, description, values, onChange }: { title: string; description: string; values: string[]; onChange: (values: string[]) => void }) {
  const options = [...stateCodes, ...values.filter((value) => !stateCodes.includes(value))];
  return <fieldset style={{ border: "1px solid #CBD5E1", borderRadius: 6, padding: "10px 12px 12px", margin: "14px 0 0" }}>
    <legend style={{ color: "#334155", fontSize: 12, fontWeight: 600 }}>{title}</legend>
    <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "center", flexWrap: "wrap", marginBottom: 9 }}><span style={{ color: "#64748B", fontSize: 11 }}>{description}</span><span style={{ display: "flex", gap: 6 }}><button type="button" style={stateAction} onClick={() => onChange(stateCodes)}>Select all</button><button type="button" style={stateAction} onClick={() => onChange([])}>Clear</button></span></div>
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(70px, 1fr))", gap: 6 }}>{options.map((state) => <label key={state} style={{ display: "flex", alignItems: "center", gap: 6, border: "1px solid #E2E8F0", borderRadius: 4, padding: "6px 8px", color: "#334155", fontSize: 12, cursor: "pointer", background: "#FFFFFF" }}><input type="checkbox" checked={values.includes(state)} onChange={(event) => onChange(event.target.checked ? [...values, state] : values.filter((value) => value !== state))} />{state}</label>)}</div>
    <div style={{ marginTop: 9, color: "#475569", fontSize: 11 }}>{values.length} state{values.length === 1 ? "" : "s"} selected</div>
  </fieldset>;
}
const stateAction: React.CSSProperties = { border: "1px solid #C0E1D2", background: "#E5EEE4", color: "#162623", borderRadius: 4, padding: "4px 7px", fontSize: 11, cursor: "pointer" };

function TagList({ title, values, onChange, suggestions }: { title: string; values: string[]; onChange: (values: string[]) => void; suggestions?: string[] }) {
  const [entry, setEntry] = useState("");
  const add = () => { const value = entry.trim(); if (value && !values.includes(value)) onChange([...values, value]); setEntry(""); };
  const choices = suggestions?.filter((choice) => !values.includes(choice)) || [];
  return <div style={{ marginTop: 12 }}><strong style={{ fontSize: 12, color: "#334155" }}>{title}</strong><div style={{ display: "flex", gap: 5, flexWrap: "wrap", marginTop: 6 }}>{values.map((value, index) => <span key={`${value}-${index}`} style={{ background: "#E5EEE4", borderRadius: 12, padding: "4px 7px", fontSize: 12 }}>{value} <button type="button" aria-label={`Remove ${value}`} onClick={() => onChange(values.filter((_, i) => i !== index))} style={{ border: 0, background: "transparent", cursor: "pointer" }}>×</button></span>)}</div><div style={{ display: "flex", gap: 6, marginTop: 6 }}><input aria-label={`Add ${title}`} list={suggestions ? `suggest-${title.replace(/\W/g, "-")}` : undefined} value={entry} onChange={(e) => setEntry(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); add(); } }} style={input} placeholder="Add a value" />{suggestions && <datalist id={`suggest-${title.replace(/\W/g, "-")}`}>{choices.map((choice) => <option key={choice} value={choice} />)}</datalist>}<button type="button" style={button} onClick={add}>Add</button></div></div>;
}

function Mapping({ title, values, onChange, numeric = false }: { title: string; values: Record<string, unknown>; onChange: (values: Rules) => void; numeric?: boolean }) {
  const [source, setSource] = useState(""); const [target, setTarget] = useState("");
  const add = () => { const key = source.trim(); if (!key || target.trim() === "" || (numeric && !Number.isFinite(Number(target)))) return; onChange({ ...values, [key]: numeric ? Number(target) : target.trim() }); setSource(""); setTarget(""); };
  return <div style={{ marginTop: 15 }}><strong style={{ fontSize: 12, color: "#334155" }}>{title}</strong>{Object.entries(values).map(([key, value]) => <div key={key} style={{ display: "grid", gridTemplateColumns: "1fr auto 1fr auto", gap: 6, marginTop: 6, alignItems: "center" }}><span style={{ fontSize: 12 }}>{key}</span><span>→</span><input aria-label={`${title} replacement for ${key}`} type={numeric ? "number" : "text"} value={String(value)} onChange={(e) => onChange({ ...values, [key]: numeric ? Number(e.target.value) : e.target.value })} style={input} /><button type="button" aria-label={`Remove ${key}`} style={button} onClick={() => { const next = { ...values }; delete next[key]; onChange(next); }}>Remove</button></div>)}<div style={{ display: "grid", gridTemplateColumns: "1fr auto 1fr auto", gap: 6, marginTop: 6, alignItems: "center" }}><input aria-label={`${title} new source`} value={source} onChange={(e) => setSource(e.target.value)} placeholder={numeric ? "Partner ID" : "From"} style={input} /><span>→</span><input aria-label={`${title} new replacement`} type={numeric ? "number" : "text"} value={target} onChange={(e) => setTarget(e.target.value)} placeholder={numeric ? "Points" : "To"} style={input} /><button type="button" style={button} onClick={add}>Add</button></div></div>;
}

const hygieneMaps = [["street_abbreviations","Street abbreviations"],["directionals","Directions"],["unit_abbreviations","Unit abbreviations"],["unit_designators","Unit designators"],["prefixes","Name prefixes"],["suffixes","Name suffixes"]];

function HygieneMappings({rules,onChange}:{rules:Rules;onChange:(key:string,value:Record<string,unknown>)=>void}) {
  const [section,setSection]=useState("street_abbreviations");
  const [source,setSource]=useState("");
  const [replacement,setReplacement]=useState("");
  const entries=map(rules[section]);
  return <fieldset style={card}><legend>Custom replacements</legend>
    <label style={label}>Replacement type<select value={section} style={input} onChange={e=>{setSection(e.target.value);setSource("");setReplacement("");}}>
      {hygieneMaps.map(([key,title])=><option key={key} value={key}>{title}</option>)}</select></label>
    {Object.entries(entries).map(([from,to])=><p key={from}>{from} ? {String(to)} <button type="button" style={button} aria-label={"Remove "+from} onClick={()=>{const next={...entries};delete next[from];onChange(section,next);}}>Remove</button></p>)}
    <div style={grid}><label style={label}>Incoming text<input style={input} value={source} onChange={e=>setSource(e.target.value)}/></label>
      <label style={label}>Replace with<input style={input} value={replacement} onChange={e=>setReplacement(e.target.value)}/></label></div>
    <button type="button" style={button} disabled={!source.trim()||!replacement.trim()} onClick={()=>{onChange(section,{...entries,[source.trim().toUpperCase()]:replacement.trim()});setSource("");setReplacement("");}}>Apply replacement to draft</button>
  </fieldset>;
}
