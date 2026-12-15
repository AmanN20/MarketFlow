import { useSearchParams } from "react-router-dom";
import RoleLayout from "../components/RoleLayout";
import NotificationHistoryPanel from "../components/NotificationHistoryPanel";
import LineageInspectorPanel from "../components/LineageInspectorPanel";
import "./AdminWorkspace.css";

const sections = { Monitoring: [["notifications", "Run Notifications"], ["lineage", "Lineage Inspector"]] } as const;

export default function ReadOnlyPage() {
  const [params, setParams] = useSearchParams();
  const tab = params.get("section") === "lineage" ? "lineage" : "notifications";
  function setTab(section: "notifications" | "lineage") { setParams(previous => { const next = new URLSearchParams(previous); next.set("section", section); return next; }); }

  return (
    <RoleLayout
      expectedRole="READ_ONLY"
      title="Read-Only Audit & View"
      subtitle="View-only dashboards, run status & masked compliance audit records"
      accentColor="#E5EEE4"
    >
      {(user) => (
        <div className="admin-workspace readonly-workspace">
          <nav aria-label="Read-only workspace" className="admin-groups"><button aria-current="page">Monitoring</button></nav>
          <nav aria-label="Monitoring sections" className="admin-sections">{sections.Monitoring.map(([id, label]) =>
            <button key={id} aria-current={id === tab ? "page" : undefined} onClick={() => setTab(id)}>{label}</button>)}</nav>

          <div className="admin-panel">
          {tab === "notifications" && <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14 }}>
            <div style={panelStyle}>
              <div style={labelStyle}>Access Mode</div>
              <div style={valStyle}>View Only</div>
              <div style={subStyle}>No uploads, edits, or approvals</div>
            </div>
            <div style={panelStyle}>
              <div style={labelStyle}>PII Protection</div>
              <div style={valStyle}>Masked</div>
              <div style={subStyle}>Names, addresses &amp; DOBs redacted</div>
            </div>
            <div style={panelStyle}>
              <div style={labelStyle}>Partner Scope</div>
              <div style={valStyle}>{user.partner_id ? `Partner #${user.partner_id}` : "Global"}</div>
              <div style={subStyle}>Authorized dashboards &amp; audit logs only</div>
            </div>
          </div>}

          {tab === "notifications" && <section style={panelStyle}>
            <h2 style={{ margin: "0 0 10px", fontSize: 16, fontWeight: 700, color: "#0F172A" }}>
              Compliance &amp; Status Overview
            </h2>
            <p style={{ margin: 0, fontSize: 13.5, color: "#475569", lineHeight: 1.6 }}>
              You have read-only visibility into authorized run statuses, aggregate waterfall counts, and permitted audit logs.
              Personal information remains masked.
            </p>
          </section>}

          {tab === "notifications" && <NotificationHistoryPanel />}
          {tab === "lineage" && <LineageInspectorPanel />}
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
