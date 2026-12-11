import { useEffect, useState } from "react";
import RulesetFields from "./RulesetFields";

type Rules = Record<string, unknown>;
interface Ruleset {
  id: number;
  version_number: number;
  status: string;
  created_by: number | null;
  effective_from: string | null;
  effective_to: string | null;
  validation_rules: Rules;
  hygiene_rules: Rules;
  match_key_config: Rules;
  scoring_config: Rules;
}
interface Approval { id: number; status: string; maker_id: number; payload: { ruleset_version_id?: number }; comment: string | null; }
interface Form { validation: Rules; hygiene: Rules; matchKey: Rules; scoring: Rules; effectiveFrom: string; effectiveTo: string; }

function localTime(value: string | null): string {
  if (!value) return "";
  const date = new Date(value);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function fromRuleset(item?: Ruleset): Form {
  return {
    validation: structuredClone(item?.validation_rules ?? { required_fields: [] }),
    hygiene: structuredClone(item?.hygiene_rules ?? {}),
    matchKey: structuredClone(item?.match_key_config ?? { fields: [] }),
    scoring: structuredClone(item?.scoring_config ?? {}),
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
  const [requests, setRequests] = useState<Approval[]>([]);
  const [selectedId, setSelectedId] = useState<number | null>(null);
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
      const [rulesResponse, requestsResponse] = await Promise.all([
        fetch("/api/v1/rulesets", { headers: headers() }),
        fetch("/api/v1/ruleset-requests", { headers: headers() }),
      ]);
      if (!rulesResponse.ok) throw new Error(await responseError(rulesResponse));
      if (!requestsResponse.ok) throw new Error(await responseError(requestsResponse));
      setRulesets(await rulesResponse.json());
      setRequests(await requestsResponse.json());
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to load rulesets."); }
  }

  useEffect(() => { void refresh(); }, []);

  function newDraft() {
    const published = rulesets.find((item) => item.status === "PUBLISHED");
    setSelectedId(null);
    setForm({ ...fromRuleset(published), effectiveFrom: localTime(new Date().toISOString()), effectiveTo: "" });
    setDirty(false);
    setError(""); setMessage("");
  }

  async function save() {
    setError(""); setMessage("");
    if (!canEdit || busy) return;
    if (!Array.isArray(form.validation.required_fields) || form.validation.required_fields.length === 0) { setError("Choose at least one required field."); return; }
    if (!Array.isArray(form.matchKey.fields) || form.matchKey.fields.length === 0) { setError("Choose at least one match-key field."); return; }
    if (form.effectiveFrom && form.effectiveTo && new Date(form.effectiveTo) <= new Date(form.effectiveFrom)) { setError("Effective to must be after effective from."); return; }
    setBusy(true);
    try {
      const response = await fetch(selectedId ? `/api/v1/rulesets/${selectedId}` : "/api/v1/rulesets", {
        method: selectedId ? "PUT" : "POST",
        headers: { ...headers(), "Content-Type": "application/json" },
        body: JSON.stringify({
          validation_rules: form.validation,
          hygiene_rules: form.hygiene,
          match_key_config: form.matchKey,
          scoring_config: form.scoring,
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
    <div style={top}><div><h2 style={{ margin: 0, fontSize: 16 }}>Business Rules</h2><p style={hint}>Create a versioned draft and submit it to an Admin. New runs use it only after approval and its effective date.</p></div><button type="button" onClick={newDraft} style={secondary}>New draft</button></div>
    {error && <p role="alert" style={errorStyle}>{error}</p>}{message && <p role="status" style={successStyle}>{message}</p>}
    <div style={columns}>
      <div><h3 style={heading}>Versions</h3>{rulesets.map((item) => {
        const request = requests.find((entry) => entry.payload.ruleset_version_id === item.id);
        return <button key={item.id} type="button" onClick={() => { setSelectedId(item.id); setForm(fromRuleset(item)); setDirty(false); setError(""); setMessage(""); }} style={{ ...version, background: selectedId === item.id ? "#E5EEE4" : "white" }}>
          <strong>Version {item.version_number}</strong><span>{request?.status === "PENDING" ? "PENDING APPROVAL" : request?.status === "REJECTED" ? "REJECTED" : item.status}</span><small>{item.created_by === userId ? "Your draft" : `Created by user #${item.created_by ?? "system"}`}</small>{request?.comment && <small>Admin comment: {request.comment}</small>}
        </button>;
      })}{rulesets.length === 0 && <p style={hint}>No rulesets yet. Create the first draft.</p>}</div>
      <div><h3 style={heading}>{selected ? `Version ${selected.version_number}` : "New draft"}</h3>
        {!canEdit && <p style={hint}>This version is read only. Create a new draft to propose changes.</p>}
        <fieldset disabled={!canEdit || busy} style={{ border: 0, padding: 0, margin: 0 }}>
          <div style={dates}><label style={label}>Effective from<input type="datetime-local" value={form.effectiveFrom} onChange={(event) => { setForm({ ...form, effectiveFrom: event.target.value }); setDirty(true); }} style={input} /></label><label style={label}>Effective to (optional)<input type="datetime-local" value={form.effectiveTo} onChange={(event) => { setForm({ ...form, effectiveTo: event.target.value }); setDirty(true); }} style={input} /></label></div>
          <RulesetFields form={form} onChange={(change) => { setForm((current) => ({ ...current, ...change })); setDirty(true); }} />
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
