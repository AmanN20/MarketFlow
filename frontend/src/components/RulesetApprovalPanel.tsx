import { useEffect, useState } from "react";

interface RequestItem { id: number; status: string; maker_id: number; payload: { ruleset_version_id?: number; version?: number }; comment: string | null; }
interface Ruleset { id: number; version_number: number; display_name: string; section_key?: "ALL" | "VALIDATION" | "HYGIENE" | "MATCHING" | "SCORING" | "TOLERANCE"; tolerance_rules?: { partner_id?: number | null; step_name: string; metric_name: string; warn_threshold_pct: number; stop_threshold_pct: number }[]; effective_from: string | null; effective_to: string | null; validation_rules: object; hygiene_rules: object; match_key_config: object; scoring_config: object; }

export default function RulesetApprovalPanel({ currentRole = "ADMIN" }: { currentRole?: "ADMIN" | "DATA_OPS" }) {
  const [requests, setRequests] = useState<RequestItem[]>([]);
  const [rulesets, setRulesets] = useState<Ruleset[]>([]);
  const [comments, setComments] = useState<Record<number, string>>({});
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const headers = () => ({ Authorization: `Bearer ${sessionStorage.getItem("mf_token") || ""}` });

  async function refresh() {
    try {
      const [requestResponse, rulesResponse] = await Promise.all([
        fetch("/api/v1/ruleset-requests", { headers: headers() }),
        fetch("/api/v1/rulesets", { headers: headers() }),
      ]);
      if (!requestResponse.ok || !rulesResponse.ok) throw new Error("Unable to load ruleset approvals.");
      setRequests(await requestResponse.json());
      setRulesets(await rulesResponse.json());
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to load rulesets."); }
  }

  useEffect(() => { void refresh(); }, []);

  async function decide(id: number, decision: "APPROVE" | "REJECT") {
    const comment = comments[id]?.trim();
    if (!comment) { setError("A comment is required for every ruleset decision."); return; }
    try {
      const response = await fetch(`/api/v1/ruleset-requests/${id}/decide`, {
        method: "POST", headers: { ...headers(), "Content-Type": "application/json" },
        body: JSON.stringify({ decision, comment }),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Unable to decide ruleset request.");
      setError(""); setMessage(`Ruleset request #${id} ${data.status.toLowerCase()}.`);
      await refresh();
    } catch (err) { setError(err instanceof Error ? err.message : "Unable to decide request."); }
  }

  return <section style={panel}>
    <h2 style={{ margin: 0, fontSize: 16 }}>Ruleset Approval Requests</h2>
    <p style={hint}>{currentRole === "DATA_OPS" ? "Track your submitted rulesets. An Admin reviews and approves them before they are published." : "Review the proposed rules and effective dates, then approve or reject with a comment."}</p>
    {error && <p role="alert" style={errorStyle}>{error}</p>}{message && <p role="status" style={successStyle}>{message}</p>}
    <div style={{ overflowX: "auto" }}><table style={table}>
      <thead><tr style={{ background: "#E5EEE4", textAlign: "left" }}><th style={cell}>Request</th><th style={cell}>Ruleset</th><th style={cell}>Maker</th>{currentRole === "ADMIN" && <><th style={cell}>Checker comment</th><th style={cell}>Decision</th></>}</tr></thead>
      <tbody>{requests.map((request) => {
        const ruleset = rulesets.find((item) => item.id === request.payload.ruleset_version_id);
        return <tr key={request.id} style={{ borderTop: "1px solid #E2E8F0" }}>
          <td style={cell}>#{request.id}<small style={small}>{request.status}</small></td>
          <td style={cell}>{ruleset?.display_name ?? `Version ${request.payload.version ?? "—"}`}{ruleset?.section_key && <small style={small}>{ruleset.section_key === "ALL" ? "Combined legacy rules" : ruleset.section_key.toLowerCase()}</small>}
            {ruleset && <details style={{ marginTop: 6, minWidth: 250 }}><summary style={{ cursor: "pointer" }}>Review configuration</summary>
              <small style={small}>Effective from: {ruleset.effective_from ? new Date(ruleset.effective_from).toLocaleString() : "Immediately"}</small>
              <small style={small}>Effective to: {ruleset.effective_to ? new Date(ruleset.effective_to).toLocaleString() : "No end date"}</small>
              {([ ["VALIDATION", "Validation", ruleset.validation_rules], ["HYGIENE", "Hygiene", ruleset.hygiene_rules], ["MATCHING", "Matching", ruleset.match_key_config], ["SCORING", "Scoring", ruleset.scoring_config] ] as const).filter(([key]) => !ruleset.section_key || ruleset.section_key === "ALL" || ruleset.section_key === key).map(([, name, value]) => <div key={name} style={{ marginTop: 7 }}><strong>{name}</strong><pre style={json}>{JSON.stringify(value, null, 2)}</pre></div>)}
              {(ruleset.section_key === "TOLERANCE" || ruleset.section_key === "ALL") && <div style={{ marginTop: 7 }}><strong>Threshold rules</strong><pre style={json}>{JSON.stringify(ruleset.tolerance_rules || [], null, 2)}</pre></div>}
            </details>}
          </td>
          <td style={cell}>User #{request.maker_id}</td>
          {currentRole === "ADMIN" && <><td style={cell}>{request.status === "PENDING" ? <input aria-label={`Comment for request ${request.id}`} value={comments[request.id] || ""} onChange={(event) => setComments((current) => ({ ...current, [request.id]: event.target.value }))} placeholder="Required comment" style={input} /> : request.comment || "—"}</td>
          <td style={cell}>{request.status === "PENDING" && <div style={{ display: "flex", gap: 6 }}><button type="button" onClick={() => void decide(request.id, "APPROVE")} style={approve}>Approve</button><button type="button" onClick={() => void decide(request.id, "REJECT")} style={reject}>Reject</button></div>}</td></>}
        </tr>;
      })}{requests.length === 0 && <tr><td colSpan={currentRole === "ADMIN" ? 5 : 3} style={{ ...cell, textAlign: "center", color: "#64748B" }}>No ruleset approval requests.</td></tr>}</tbody>
    </table></div>
  </section>;
}

const panel: React.CSSProperties = { background: "#fff", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20 };
const hint: React.CSSProperties = { color: "#475569", fontSize: 13 };
const table: React.CSSProperties = { width: "100%", borderCollapse: "collapse", fontSize: 12.5 };
const cell: React.CSSProperties = { padding: "9px 10px", textAlign: "left", verticalAlign: "top" };
const small: React.CSSProperties = { display: "block", color: "#64748B", fontSize: 11, marginTop: 4 };
const json: React.CSSProperties = { whiteSpace: "pre-wrap", overflowWrap: "anywhere", fontSize: 11, margin: "4px 0" };
const input: React.CSSProperties = { padding: "7px 8px", border: "1px solid #CBD5E1", borderRadius: 4, minWidth: 180 };
const approve: React.CSSProperties = { border: "1px solid #86EFAC", background: "#DCFCE7", color: "#166534", borderRadius: 5, padding: "7px 9px", cursor: "pointer" };
const reject: React.CSSProperties = { border: "1px solid #DC9B9B", background: "#FDECEC", color: "#8B2C2C", borderRadius: 5, padding: "7px 9px", cursor: "pointer" };
const errorStyle: React.CSSProperties = { background: "#FDECEC", color: "#8B2C2C", padding: 10, borderRadius: 5 };
const successStyle: React.CSSProperties = { background: "#DCFCE7", color: "#166534", padding: 10, borderRadius: 5 };
