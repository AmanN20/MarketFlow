import { useEffect, useState } from "react";
import RulesetFields, { type RuleSectionKey } from "./RulesetFields";
import ThresholdRulesFields, { type ThresholdRule } from "./ThresholdRulesFields";

type Rules = Record<string, unknown>;
interface Ruleset {
  id: number;
  version_number: number;
  partner_id: number | null;
  partner_name: string | null;
  section_key?: "ALL" | RuleSectionKey;
  display_name: string;
  status: string;
  created_by: number | null;
  effective_from: string | null;
  effective_to: string | null;
  validation_rules: Rules;
  hygiene_rules: Rules;
  match_key_config: Rules;
  scoring_config: Rules;
  tolerance_rules?: ThresholdRule[];
}
interface Approval { id: number; status: string; maker_id: number; payload: { ruleset_version_id?: number }; comment: string | null; }
interface Partner { id: number; name: string; code: string; }
interface Form { validation: Rules; hygiene: Rules; matchKey: Rules; scoring: Rules; toleranceRules: ThresholdRule[]; effectiveFrom: string; effectiveTo: string; }

function localTime(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}
const ruleSections: { key: RuleSectionKey; label: string }[] = [
  { key: "VALIDATION", label: "Validation" }, { key: "HYGIENE", label: "Hygiene" },
  { key: "MATCHING", label: "Matching & deduplication" }, { key: "SCORING", label: "Selection scoring" }, { key: "TOLERANCE", label: "Threshold rules" },
];

function fromRuleset(item?: Ruleset, targetPartnerId = ""): Form {
  const effectiveThresholds = new Map<string, ThresholdRule>();
  for (const rule of item?.tolerance_rules || []) {
    if (rule.partner_id !== null && rule.partner_id !== undefined && Number(rule.partner_id) !== Number(targetPartnerId)) continue;
    const key = `${rule.step_name}:${rule.metric_name}`;
    if (!effectiveThresholds.has(key) || Number(rule.partner_id) === Number(targetPartnerId)) effectiveThresholds.set(key, { ...rule });
  }
  return {
    validation: structuredClone(item?.validation_rules ?? { required_fields: [] }),
    hygiene: structuredClone(item?.hygiene_rules ?? {}),
    matchKey: structuredClone(item?.match_key_config ?? { fields: [] }),
    scoring: structuredClone(item?.scoring_config ?? {}),
    toleranceRules: [...effectiveThresholds.values()],
    effectiveFrom: item ? localTime(item.effective_from) : localTime(new Date().toISOString()),
    effectiveTo: item ? localTime(item.effective_to) : "",
  };
}

async function responseError(response: Response): Promise<string> {
  const data = await response.json().catch(() => ({}));
  return typeof data.detail === "string" ? data.detail : "The request could not be completed.";
}

export default function OperationsRulesetPanel({ userId }: { userId: number }) {
  const [rulesets, setRulesets] = useState<Ruleset[]>([]);
  const [partners, setPartners] = useState<Partner[]>([]);
  const [partnerId, setPartnerId] = useState("");
  const [requests, setRequests] = useState<Approval[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [activeSection, setActiveSection] = useState<RuleSectionKey>("VALIDATION");
  const [form, setForm] = useState<Form>(() => fromRuleset());
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [dirty, setDirty] = useState(false);
  const headers = () => ({ Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` });
  const selected = rulesets.find((item) => item.id === selectedId);
  const pending = requests.some((request) => request.status === "PENDING" && request.payload.ruleset_version_id === selectedId);
  const canEdit = !selected || (selected.status === "DRAFT" && selected.created_by === userId && !pending);

  async function refresh() {
    try {
      const [rulesResponse, requestsResponse, partnersResponse] = await Promise.all([
        fetch("/api/v1/rulesets", { headers: headers() }),
        fetch("/api/v1/ruleset-requests", { headers: headers() }),
        fetch("/api/v1/partners", { headers: headers() }),
      ]);
      if (!rulesResponse.ok) throw new Error(await responseError(rulesResponse));
      if (!requestsResponse.ok) throw new Error(await responseError(requestsResponse));
      setRulesets(await rulesResponse.json());
      setRequests(await requestsResponse.json());
      if (partnersResponse.ok) { const data: Partner[] = await partnersResponse.json(); setPartners(data); setPartnerId((current) => current || (data[0] ? String(data[0].id) : "")); }
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to load rulesets."); }
  }

  useEffect(() => { void refresh(); }, []);

  function newDraft(targetPartnerId = partnerId, targetSection = activeSection) {
    const published = rulesets.find((item) => item.status === "PUBLISHED" && String(item.partner_id ?? "") === targetPartnerId && item.section_key === targetSection)
      ?? rulesets.find((item) => item.status === "PUBLISHED" && String(item.partner_id ?? "") === targetPartnerId && (item.section_key || "ALL") === "ALL")
      ?? rulesets.find((item) => item.status === "PUBLISHED" && item.partner_id === null && (item.section_key || "ALL") === "ALL");
    setSelectedId(null);
    setForm({ ...fromRuleset(published, targetPartnerId), effectiveFrom: localTime(new Date().toISOString()), effectiveTo: "" });
    setDirty(false);
    setError(""); setMessage("");
  }

  async function save() {
    setError(""); setMessage("");
    if (!canEdit || busy) return;
    if (!partnerId) { setError("Choose a partner for this ruleset."); return; }
    if (activeSection === "VALIDATION" && (!Array.isArray(form.validation.required_fields) || form.validation.required_fields.length === 0)) { setError("Choose at least one required field."); return; }
    if (activeSection === "MATCHING" && (!Array.isArray(form.matchKey.fields) || form.matchKey.fields.length === 0)) { setError("Choose at least one match-key field."); return; }
    if (activeSection === "VALIDATION" && form.validation.min_age !== undefined && form.validation.max_age !== undefined && Number(form.validation.min_age) > Number(form.validation.max_age)) { setError("Minimum age must not exceed maximum age."); return; }
    if (activeSection === "SCORING" && Array.isArray(form.scoring.age_bands) && form.scoring.age_bands.some((band) => { const item = band as Record<string, unknown>; return Number(item.min_age) > Number(item.max_age); })) { setError("Each age band needs a valid age range."); return; }
    if (activeSection === "TOLERANCE" && form.toleranceRules.some((rule) => rule.stop_threshold_pct < rule.warn_threshold_pct)) { setError("Each stop threshold must be at least its warning threshold."); return; }
    if (activeSection === "TOLERANCE" && new Set(form.toleranceRules.map((rule) => `${rule.step_name}:${rule.metric_name}`)).size !== form.toleranceRules.length) { setError("Each step and metric can have only one threshold rule."); return; }
    if (form.effectiveFrom && form.effectiveTo && new Date(form.effectiveTo) <= new Date(form.effectiveFrom)) { setError("Effective to must be after effective from."); return; }
    setBusy(true);
    try {
      const response = await fetch(selectedId ? `/api/v1/rulesets/${selectedId}` : "/api/v1/rulesets", {
        method: selectedId ? "PUT" : "POST",
        headers: { ...headers(), "Content-Type": "application/json" },
        body: JSON.stringify({
          section_key: selectedId ? (selected?.section_key || "ALL") : activeSection,
          validation_rules: form.validation,
          hygiene_rules: form.hygiene,
          match_key_config: form.matchKey,
          scoring_config: form.scoring,
          tolerance_rules: form.toleranceRules,
          partner_id: selectedId ? selected?.partner_id ?? null : Number(partnerId),
          effective_from: form.effectiveFrom ? new Date(form.effectiveFrom).toISOString() : null,
          effective_to: form.effectiveTo ? new Date(form.effectiveTo).toISOString() : null,
        }),
      });
      if (!response.ok) throw new Error(await responseError(response));
      const saved: Ruleset = await response.json();
      setSelectedId(saved.id);
      setDirty(false);
      setMessage(`Draft version ${saved.version_number} saved. Submit it for Admin approval when ready.`);
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to save draft."); }
    finally { setBusy(false); }
  }

  async function submit() {
    if (!selected || !canEdit || busy || dirty) return;
    setError(""); setMessage(""); setBusy(true);
    try {
      const response = await fetch(`/api/v1/rulesets/${selected.id}/publish`, { method: "POST", headers: headers() });
      if (!response.ok) throw new Error(await responseError(response));
      setMessage(`Version ${selected.version_number} submitted for Admin approval. It is not active yet.`);
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to submit ruleset."); }
    finally { setBusy(false); }
  }

  return <section style={panel}>
    <div style={top}><div><h2 style={{ margin: 0, fontSize: 16 }}>Business Rules</h2><p style={hint}>Create an independent partner and stage version, then submit it to an Admin. Pipeline stages can pin the approved version.</p></div><button type="button" onClick={() => newDraft()} style={secondary}>New {ruleSections.find((item) => item.key === activeSection)?.label} draft</button></div>
    {error && <p role="alert" style={errorStyle}>{error}</p>}{message && <p role="status" style={successStyle}>{message}</p>}
    <label style={label}>Partner<select value={partnerId} onChange={(event) => { setPartnerId(event.target.value); newDraft(event.target.value); }} style={input}><option value="">Choose partner</option>{partners.map((partner) => <option key={partner.id} value={partner.id}>{partner.name} ({partner.code})</option>)}</select></label>
    <nav aria-label="Rule categories" style={{ display: "flex", flexWrap: "wrap", gap: 8, margin: "14px 0" }}>{ruleSections.map((item) => <button key={item.key} type="button" aria-pressed={activeSection === item.key} onClick={() => { if (dirty && !window.confirm("Discard unsaved edits and switch rule category?")) return; setActiveSection(item.key); newDraft(partnerId, item.key); }} style={{ ...secondary, background: activeSection === item.key ? "#162623" : "#E5EEE4", color: activeSection === item.key ? "white" : "#162623" }}>{item.label}</button>)}</nav>
    <div style={columns}>
      <div><h3 style={heading}>{ruleSections.find((item) => item.key === activeSection)?.label} versions</h3>{rulesets.filter((item) => (String(item.partner_id ?? "") === partnerId || item.partner_id === null) && ((item.section_key || "ALL") === activeSection || (item.section_key || "ALL") === "ALL")).map((item) => {
        const request = requests.find((entry) => entry.payload.ruleset_version_id === item.id);
        return <button key={item.id} type="button" onClick={() => { setSelectedId(item.id); if (item.section_key && item.section_key !== "ALL") setActiveSection(item.section_key); setForm(fromRuleset(item, partnerId)); setDirty(false); setError(""); setMessage(""); }} style={{ ...version, background: selectedId === item.id ? "#E5EEE4" : "white" }}>
          <strong>{item.display_name} · {item.section_key && item.section_key !== "ALL" ? item.section_key.toLowerCase() : "combined"}</strong><span>{request?.status === "PENDING" ? "PENDING APPROVAL" : request?.status === "REJECTED" ? "REJECTED" : item.status}</span><small>{item.created_by === userId ? "Your draft" : `Created by user #${item.created_by ?? "system"}`}</small>{request?.comment && <small>Admin comment: {request.comment}</small>}
        </button>;
      })}{rulesets.length === 0 && <p style={hint}>No rulesets yet. Create the first draft.</p>}</div>
      <div><h3 style={heading}>{selected ? `Version ${selected.version_number}` : "New draft"}</h3>
        {!canEdit && <p style={hint}>This version is read only. Create a new draft to propose changes.</p>}
        <fieldset disabled={!canEdit || busy} style={{ border: 0, padding: 0, margin: 0 }}>
          <div style={dates}><label style={label}>Effective from<input type="datetime-local" value={form.effectiveFrom} onChange={(event) => { setForm({ ...form, effectiveFrom: event.target.value }); setDirty(true); }} style={input} /></label><label style={label}>Effective to (optional)<input type="datetime-local" value={form.effectiveTo} onChange={(event) => { setForm({ ...form, effectiveTo: event.target.value }); setDirty(true); }} style={input} /></label></div>
          {activeSection === "TOLERANCE" ? <ThresholdRulesFields value={form.toleranceRules} onChange={(toleranceRules) => { setForm((current) => ({ ...current, toleranceRules })); setDirty(true); }} /> : <RulesetFields form={form} sectionKey={activeSection} onChange={(change) => { setForm((current) => ({ ...current, ...change })); setDirty(true); }} />}
        </fieldset>
        {canEdit && <div style={{ display: "flex", gap: 8, marginTop: 16, alignItems: "center" }}><button type="button" disabled={busy} onClick={() => void save()} style={primary}>Save draft</button>{selected && <button type="button" disabled={busy || dirty} onClick={() => void submit()} style={secondary}>Submit for Admin approval</button>}{selected && dirty && <span style={hint}>Save changes before submitting.</span>}</div>}
      </div>
    </div>
  </section>;
}

const panel: React.CSSProperties = { background: "#fff", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20 };
const top: React.CSSProperties = { display: "flex", justifyContent: "space-between", gap: 12, flexWrap: "wrap" };
const hint: React.CSSProperties = { color: "#475569", fontSize: 13, lineHeight: 1.45 };
const columns: React.CSSProperties = { display: "grid", gridTemplateColumns: "minmax(220px, .75fr) minmax(0, 1.5fr)", gap: 18 };
const heading: React.CSSProperties = { fontSize: 14, margin: "18px 0 10px" };
const version: React.CSSProperties = { width: "100%", display: "grid", gap: 5, textAlign: "left", border: "1px solid #D5DDD6", borderRadius: 5, padding: 10, marginBottom: 7, cursor: "pointer", color: "#0F172A" };
const dates: React.CSSProperties = { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: 10 };
const label: React.CSSProperties = { display: "grid", gap: 5, fontSize: 12, fontWeight: 600, color: "#334155" };
const input: React.CSSProperties = { padding: "8px 9px", border: "1px solid #CBD5E1", borderRadius: 4 };
const primary: React.CSSProperties = { padding: "8px 12px", border: 0, borderRadius: 5, background: "#162623", color: "white", cursor: "pointer" };
const secondary: React.CSSProperties = { padding: "8px 12px", border: "1px solid #C0E1D2", borderRadius: 5, background: "#E5EEE4", color: "#162623", cursor: "pointer" };
const errorStyle: React.CSSProperties = { padding: 10, background: "#FDECEC", color: "#8B2C2C", borderRadius: 5 };
const successStyle: React.CSSProperties = { padding: 10, background: "#DCFCE7", color: "#166534", borderRadius: 5 };
