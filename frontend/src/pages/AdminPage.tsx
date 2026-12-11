import { useEffect, useState } from "react";
import { BarChart3, Building2, ClipboardList, FileCog, PlayCircle, Users } from "lucide-react";
import RoleLayout from "../components/RoleLayout";
import UserManagementPanel from "../components/UserManagementPanel";
import AuditLogPanel from "../components/AuditLogPanel";
import PartnerManagementPanel from "../components/PartnerManagementPanel";
import ConfigurationManagementPanel from "../components/ConfigurationManagementPanel";
import RulesSandboxPanel from "../components/RulesSandboxPanel";
import LayoutApprovalPanel from "../components/LayoutApprovalPanel";
import AdminLayoutManagementPanel from "../components/AdminLayoutManagementPanel";
import SuppressionApprovalPanel from "../components/SuppressionApprovalPanel";
import SuppressionManagementPanel from "../components/SuppressionManagementPanel";
import SuppressionRulesPanel from "../components/SuppressionRulesPanel";
import RunApprovalPanel from "../components/RunApprovalPanel";
import RunMetricsPanel from "../components/RunMetricsPanel";
import RulesetApprovalPanel from "../components/RulesetApprovalPanel";
import LineageInspectorPanel from "../components/LineageInspectorPanel";

interface PartnerSummary {
  id: number;
  code: string;
  name: string;
  contacts: Record<string, string>;
  landing_prefix: string;
  is_active: boolean;
  layout?: { id: number; version: number; file_format: string; column_map: Record<string, string> } | null;
}
export default function AdminPage() {
  const [partners, setPartners] = useState<PartnerSummary[]>([]);
  const [tab, setTab] = useState<"users" | "partners" | "configuration" | "audit" | "sandbox" | "lineage" | "layout-management" | "layout-approvals" | "suppression-approvals" | "ruleset-approvals" | "run-approvals" | "run-monitoring">("users");
  const [newRunId, setNewRunId] = useState("");

  function showNewRun(runId: string) {
    setNewRunId(runId);
    setTab("run-monitoring");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function refreshPartners() {
    const token = sessionStorage.getItem("mf_token");
    if (!token) return;
    fetch("/api/v1/partners", { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => (r.ok ? r.json() : []))
      .then((data) => setPartners(data))
      .catch(() => {});
  }

  useEffect(() => {
    refreshPartners();
  }, []);

  return (
    <RoleLayout
      expectedRole="ADMIN"
      title="Platform Administration"
      subtitle="Users, partner access control, onboarding, rulesets & Maker-Checker approvals"
      accentColor="#DC9B9B"
    >
      {(user) => (
        <div style={{ display: "grid", gap: 20 }}>
          {/* Admin Section Tabs */}
          <div style={{ display: "flex", gap: 8, borderBottom: "1px solid #D5DDD6", paddingBottom: 10 }}>
            <button
              type="button"
              onClick={() => setTab("users")}
              style={tabBtnStyle(tab === "users")}
            >
              <Users size={15} /> User Management &amp; Access Control
            </button>
            <button type="button" onClick={() => setTab("configuration")} style={tabBtnStyle(tab === "configuration")}>
              <FileCog size={15} /> Rules &amp; Reference Data
            </button>
            <button
              type="button"
              onClick={() => setTab("partners")}
              style={tabBtnStyle(tab === "partners")}
            >
              <Building2 size={15} /> Partners ({partners.length})
            </button>
            <button
              type="button"
              onClick={() => setTab("audit")}
              style={tabBtnStyle(tab === "audit")}
            >
              <ClipboardList size={15} /> Audit Log
            </button>
            <button
              type="button"
              onClick={() => setTab("sandbox")}
              style={tabBtnStyle(tab === "sandbox")}
            >
              <PlayCircle size={15} /> Rules Sandbox
            </button>
            <button type="button" onClick={() => setTab("lineage")} style={tabBtnStyle(tab === "lineage")}>
              <ClipboardList size={15} /> Lineage Inspector
            </button>
            <button type="button" onClick={() => setTab("layout-approvals")} style={tabBtnStyle(tab === "layout-approvals")}>
              <FileCog size={15} /> Layout Approvals
            </button>
            <button type="button" onClick={() => setTab("layout-management")} style={tabBtnStyle(tab === "layout-management")}>
              <FileCog size={15} /> Layouts &amp; File Uploads
            </button>
            <button type="button" onClick={() => setTab("suppression-approvals")} style={tabBtnStyle(tab === "suppression-approvals")}>
              <FileCog size={15} /> Suppression Approvals
            </button>
            <button type="button" onClick={() => setTab("ruleset-approvals")} style={tabBtnStyle(tab === "ruleset-approvals")}>
              <FileCog size={15} /> Ruleset Approvals
            </button>
            <button type="button" onClick={() => setTab("run-approvals")} style={tabBtnStyle(tab === "run-approvals")}>
              <ClipboardList size={15} /> Run Approvals
            </button>
            <button type="button" onClick={() => setTab("run-monitoring")} style={tabBtnStyle(tab === "run-monitoring")}>
              <BarChart3 size={15} /> Run Monitoring &amp; Downloads
            </button>
          </div>

          {tab === "users" ? (
            <UserManagementPanel currentUser={user} partners={partners} />
          ) : tab === "partners" ? (
            <PartnerManagementPanel partners={partners} onPartnersChanged={refreshPartners} />
          ) : tab === "configuration" ? (
            <div style={{ display: "grid", gap: 20 }}><ConfigurationManagementPanel /><SuppressionRulesPanel /></div>
          ) : tab === "audit" ? (
            <AuditLogPanel currentUserId={user.id} />
          ) : tab === "sandbox" ? (
            <RulesSandboxPanel />
          ) : tab === "lineage" ? (
            <LineageInspectorPanel />
          ) : tab === "layout-approvals" ? (
            <LayoutApprovalPanel />
          ) : tab === "layout-management" ? (
            <AdminLayoutManagementPanel onRunCreated={showNewRun} />
          ) : tab === "suppression-approvals" ? (
            <div style={{ display: "grid", gap: 20 }}><SuppressionManagementPanel currentUserId={user.id} currentRole="ADMIN" /><SuppressionApprovalPanel currentUserId={user.id} currentRole="ADMIN" /></div>
          ) : tab === "ruleset-approvals" ? (
            <RulesetApprovalPanel />
          ) : tab === "run-approvals" ? (
            <RunApprovalPanel />
          ) : (
            <RunMetricsPanel initialRunId={newRunId} />
          )}
        </div>
      )}
    </RoleLayout>
  );
}

function tabBtnStyle(active: boolean): React.CSSProperties {
  return {
    display: "inline-flex",
    alignItems: "center",
    gap: 6,
    padding: "8px 14px",
    borderRadius: 6,
    border: active ? "1px solid #162623" : "1px solid #D5DDD6",
    background: active ? "#C0E1D2" : "#FFFFFF",
    color: "#0F172A",
    fontSize: 13,
    fontWeight: 600,
    cursor: "pointer",
  };
}
