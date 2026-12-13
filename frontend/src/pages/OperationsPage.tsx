import { useState } from "react";
import { Bell, ClipboardCheck, ClipboardList, FileCog, LayoutDashboard, ScrollText, Upload } from "lucide-react";
import RoleLayout from "../components/RoleLayout";
import PartnerFileUploadPanel from "../components/PartnerFileUploadPanel";
import PartnerLayoutPanel from "../components/PartnerLayoutPanel";
import SuppressionManagementPanel from "../components/SuppressionManagementPanel";
import SuppressionApprovalPanel from "../components/SuppressionApprovalPanel";
import RunMetricsPanel from "../components/RunMetricsPanel";
import NotificationHistoryPanel from "../components/NotificationHistoryPanel";
import RunApprovalRequestsPanel from "../components/RunApprovalRequestsPanel";
import OperationsRulesetPanel from "../components/OperationsRulesetPanel";

export default function OperationsPage() {
  const [tab, setTab] = useState<"overview" | "intake" | "configuration" | "suppression-reviews" | "rulesets" | "monitoring" | "run-requests" | "notifications">("overview");
  const [newRunId, setNewRunId] = useState("");

  function showNewRun(runId: string) {
    setNewRunId(runId);
    setTab("monitoring");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  return (
    <RoleLayout
      expectedRole="DATA_OPS"
      title="Data Operations"
      subtitle="Partner file intake, layout submission, pipeline execution & breach investigation"
      accentColor="#C0E1D2"
    >
      {(user) => (
        <div style={{ display: "grid", gap: 20 }}>
          {tab === "overview" && <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14 }}>
            <div style={panelStyle}>
              <div style={labelStyle}>File Intake</div>
              <div style={valStyle}>CSV / XLSX</div>
              <div style={subStyle}>Upload &amp; map to standard layout</div>
            </div>
            <div style={panelStyle}>
              <div style={labelStyle}>Pipeline Engine</div>
              <div style={valStyle}>9 Stations</div>
              <div style={subStyle}>Validation → CASS → NCOA → Dedupe → Suppress</div>
            </div>
            <div style={panelStyle}>
              <div style={labelStyle}>Tolerance Gate</div>
              <div style={valStyle}>0 Breaches</div>
              <div style={subStyle}>Runs pause as NEEDS_REVIEW on stop limit</div>
            </div>
          </div>}

          {tab === "overview" && <section style={panelStyle}>
            <h2 style={{ margin: "0 0 10px", fontSize: 16, fontWeight: 700, color: "#0F172A" }}>
              Operations Console
            </h2>
            <p style={{ margin: 0, fontSize: 13.5, color: "#475569", lineHeight: 1.6 }}>
              Authorized for file uploads, applying partner layouts, submitting suppression lists for Admin approval, reviewing Admin suppression submissions,
              monitoring/retrying failed runs, and downloading final mail &amp; reject files.
            </p>
          </section>}

          <div style={tabsStyle} role="tablist" aria-label="Operations dashboard sections">
            <TabButton active={tab === "overview"} onClick={() => setTab("overview")}><LayoutDashboard size={15} /> Overview</TabButton>
            <TabButton active={tab === "intake"} onClick={() => setTab("intake")}><Upload size={15} /> Run pipeline</TabButton>
            <TabButton active={tab === "configuration"} onClick={() => setTab("configuration")}><FileCog size={15} /> Layouts &amp; Suppression</TabButton>
            <TabButton active={tab === "suppression-reviews"} onClick={() => setTab("suppression-reviews")}><ClipboardCheck size={15} /> Suppression Reviews</TabButton>
            <TabButton active={tab === "rulesets"} onClick={() => setTab("rulesets")}><ScrollText size={15} /> Business Rules</TabButton>
            <TabButton active={tab === "monitoring"} onClick={() => setTab("monitoring")}><ClipboardList size={15} /> Run Monitoring</TabButton>
            <TabButton active={tab === "run-requests"} onClick={() => setTab("run-requests")}><ClipboardCheck size={15} /> Run Approval Requests</TabButton>
            <TabButton active={tab === "notifications"} onClick={() => setTab("notifications")}><Bell size={15} /> Notifications</TabButton>
          </div>

          {tab === "overview" && <div style={overviewHintStyle}>Choose a section above to work with file intake, configuration, run monitoring, or notifications.</div>}
          {tab === "intake" && <PartnerFileUploadPanel allowSuppressionSelection onRunCreated={showNewRun} />}
          {tab === "configuration" && <div style={{ display: "grid", gap: 20 }}><PartnerLayoutPanel /><SuppressionManagementPanel currentUserId={user.id} currentRole="DATA_OPS" /></div>}
          {tab === "suppression-reviews" && <SuppressionApprovalPanel currentUserId={user.id} currentRole="DATA_OPS" />}
          {tab === "rulesets" && <OperationsRulesetPanel userId={user.id} />}
          {tab === "monitoring" && <RunMetricsPanel initialRunId={newRunId} />}
          {tab === "run-requests" && <RunApprovalRequestsPanel currentUserId={user.id} />}
          {tab === "notifications" && <NotificationHistoryPanel />}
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
const overviewHintStyle: React.CSSProperties = { ...panelStyle, color: "#475569", fontSize: 13.5 };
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
