import { useSearchParams } from "react-router-dom";
import RoleLayout from "../components/RoleLayout";
import RulesSandboxPanel from "../components/RulesSandboxPanel";
import PartnerTrendsPanel from "../components/PartnerTrendsPanel";
import NotificationHistoryPanel from "../components/NotificationHistoryPanel";
import RunHistoryPanel from "../components/RunHistoryPanel";
import LineageInspectorPanel from "../components/LineageInspectorPanel";
import "./AdminWorkspace.css";

const sections = {
  Analytics: [["overview", "Overview"], ["trends", "Partner Error-Rate Trends"]],
  "Run review": [["history", "Run History"], ["lineage", "Lineage Inspector"], ["notifications", "Run Notifications"]],
  Tools: [["sandbox", "Rules Sandbox"]],
} as const;
type SectionGroup = keyof typeof sections;

export default function AnalystPage() {
  const [params, setParams] = useSearchParams();
  const requested = params.get("section") || "overview";
  const group = (Object.entries(sections).find(([, items]) => items.some(([id]) => id === requested))?.[0] || "Analytics") as SectionGroup;
  const tab = sections[group].some(([id]) => id === requested) ? requested : "overview";
  function setTab(section: string) { setParams(previous => { const next = new URLSearchParams(previous); next.set("section", section); return next; }); }
  function setGroup(next: SectionGroup) { setTab(sections[next][0][0]); }

  return (
    <RoleLayout
      expectedRole="ANALYST"
      title="Campaign & Data Analyst"
      subtitle="Partner data quality, error-rate trends, dedupe/suppression stats & DBM selection"
      accentColor="#C0E1D2"
    >
      {(user) => (
        <div className="admin-workspace analyst-workspace">
          <nav aria-label="Analyst workspace" className="admin-groups">{Object.keys(sections).map(label => {
            const name = label as SectionGroup;
            return <button key={label} aria-current={name === group ? "page" : undefined} onClick={() => setGroup(name)}>{label}</button>;
          })}</nav>
          <nav aria-label={group + " sections"} className="admin-sections">{sections[group].map(([id, label]) =>
            <button key={id} aria-current={id === tab ? "page" : undefined} onClick={() => setTab(id)}>{label}</button>)}</nav>

          <div className="admin-panel">
          {tab === "overview" && <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14 }}>
            <div style={panelStyle}>
              <div style={labelStyle}>Partner Scope</div>
              <div style={valStyle}>{user.partner_id ? `Partner #${user.partner_id}` : "All Partners"}</div>
              <div style={subStyle}>Strict partner data isolation enforced</div>
            </div>
            <div style={panelStyle}>
              <div style={labelStyle}>Campaign Selection</div>
              <div style={valStyle}>Deciles 1–10</div>
              <div style={subStyle}>Propensity scoring &amp; mail quantity caps</div>
            </div>
            <div style={panelStyle}>
              <div style={labelStyle}>Permissions</div>
              <div style={valStyle}>Read + Selection</div>
              <div style={subStyle}>File upload &amp; run triggers restricted</div>
            </div>
          </div>}

          {tab === "overview" && <section style={panelStyle}>
            <h2 style={{ margin: "0 0 10px", fontSize: 16, fontWeight: 700, color: "#0F172A" }}>
              Analytics &amp; Selection Workspace
            </h2>
            <p style={{ margin: 0, fontSize: 13.5, color: "#475569", lineHeight: 1.6 }}>
              View waterfall reports, analyze partner error-rate trends, review deduplication and suppression statistics,
              configure campaign selection criteria, and export authorized analytical reports.
            </p>
          </section>}

          {tab === "trends" && <PartnerTrendsPanel />}
          {tab === "history" && <RunHistoryPanel />}
          {tab === "lineage" && <LineageInspectorPanel />}
          {tab === "notifications" && <NotificationHistoryPanel />}
          {tab === "sandbox" && <RulesSandboxPanel />}
          </div>
        </div>
      )}
    </RoleLayout>
  );
}

const panelStyle: React.CSSProperties = {
  background: "#FFFFFF",
  border: "1px solid #D5DDD6",
  borderRadius: 8,
  padding: 20,
  boxShadow: "0 1px 2px rgba(15,23,42,0.04)",
};
const labelStyle: React.CSSProperties = { fontSize: 12, color: "#64748B", fontWeight: 600 };
const valStyle: React.CSSProperties = { fontSize: 22, fontWeight: 700, color: "#0F172A", margin: "6px 0 4px" };
const subStyle: React.CSSProperties = { fontSize: 12, color: "#475569" };
