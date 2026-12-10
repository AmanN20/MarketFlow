import { useState } from "react";
import { Bell, ChartNoAxesCombined, ClipboardList, FlaskConical, GitBranch, LayoutDashboard } from "lucide-react";
import RoleLayout from "../components/RoleLayout";
import RulesSandboxPanel from "../components/RulesSandboxPanel";
import PartnerTrendsPanel from "../components/PartnerTrendsPanel";
import NotificationHistoryPanel from "../components/NotificationHistoryPanel";
import RunHistoryPanel from "../components/RunHistoryPanel";
import LineageInspectorPanel from "../components/LineageInspectorPanel";

export default function AnalystPage() {
  const [tab, setTab] = useState<"overview" | "trends" | "history" | "lineage" | "notifications" | "sandbox">("overview");

  return (
    <RoleLayout
      expectedRole="ANALYST"
      title="Campaign & Data Analyst"
      subtitle="Partner data quality, error-rate trends, dedupe/suppression stats & DBM selection"
      accentColor="#C0E1D2"
    >
      {(user) => (
        <div style={{ display: "grid", gap: 20 }}>
          <div style={tabsStyle} role="tablist" aria-label="Analyst dashboard sections">
            <TabButton active={tab === "overview"} onClick={() => setTab("overview")}><LayoutDashboard size={15} /> Overview</TabButton>
            <TabButton active={tab === "trends"} onClick={() => setTab("trends")}><ChartNoAxesCombined size={15} /> Partner Error-Rate Trends</TabButton>
            <TabButton active={tab === "history"} onClick={() => setTab("history")}><ClipboardList size={15} /> Run History</TabButton>
            <TabButton active={tab === "lineage"} onClick={() => setTab("lineage")}><GitBranch size={15} /> Lineage Inspector</TabButton>
            <TabButton active={tab === "notifications"} onClick={() => setTab("notifications")}><Bell size={15} /> Run Notifications</TabButton>
            <TabButton active={tab === "sandbox"} onClick={() => setTab("sandbox")}><FlaskConical size={15} /> Rules Sandbox</TabButton>
          </div>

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
      )}
    </RoleLayout>
  );
}

function TabButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return <button type="button" role="tab" aria-selected={active} onClick={onClick} style={tabStyle(active)}>{children}</button>;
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
const tabsStyle: React.CSSProperties = { display: "flex", gap: 8, flexWrap: "wrap", borderBottom: "1px solid #D5DDD6", paddingBottom: 10 };
function tabStyle(active: boolean): React.CSSProperties {
  return {
    display: "inline-flex",
    alignItems: "center",
    gap: 6,
    padding: "8px 13px",
    borderRadius: 6,
    border: active ? "1px solid #162623" : "1px solid #D5DDD6",
    background: active ? "#C0E1D2" : "#FFFFFF",
    color: "#0F172A",
    fontSize: 12.5,
    fontWeight: 600,
    cursor: "pointer",
  };
}
