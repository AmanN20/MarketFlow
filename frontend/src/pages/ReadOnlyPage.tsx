import { useState } from "react";
import { Bell, GitBranch } from "lucide-react";
import RoleLayout from "../components/RoleLayout";
import NotificationHistoryPanel from "../components/NotificationHistoryPanel";
import LineageInspectorPanel from "../components/LineageInspectorPanel";

export default function ReadOnlyPage() {
  const [tab, setTab] = useState<"notifications" | "lineage">("notifications");

  return (
    <RoleLayout
      expectedRole="READ_ONLY"
      title="Read-Only Audit & View"
      subtitle="View-only dashboards, run status & masked compliance audit records"
      accentColor="#E5EEE4"
    >
      {(user) => (
        <div style={{ display: "grid", gap: 20 }}>
          <div style={tabsStyle} role="tablist" aria-label="Read-only dashboard sections">
            <TabButton active={tab === "notifications"} onClick={() => setTab("notifications")}><Bell size={15} /> Run Notifications</TabButton>
            <TabButton active={tab === "lineage"} onClick={() => setTab("lineage")}><GitBranch size={15} /> Lineage Inspector</TabButton>
          </div>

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
    display: "inline-flex", alignItems: "center", gap: 6, padding: "8px 13px", borderRadius: 6,
    border: active ? "1px solid #162623" : "1px solid #D5DDD6",
    background: active ? "#C0E1D2" : "#FFFFFF", color: "#0F172A",
    fontSize: 12.5, fontWeight: 600, cursor: "pointer",
  };
}
