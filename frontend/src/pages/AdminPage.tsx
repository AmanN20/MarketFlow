import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import "./AdminWorkspace.css";
import ClientInstructionsPanel from "../components/ClientInstructionsPanel";
import MemberPopulationPanel from "../components/MemberPopulationPanel";
import PipelineDesigner from "../components/PipelineDesigner";
import PipelineRunsPage from "../components/PipelineRunsPage";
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
import RunApprovalPanel from "../components/RunApprovalPanel";
import RunMetricsPanel from "../components/RunMetricsPanel";
import RulesetApprovalPanel from "../components/RulesetApprovalPanel";
import LineageInspectorPanel from "../components/LineageInspectorPanel";
import WidgetRegistryPanel from "../components/WidgetRegistryPanel";

interface PartnerSummary {
  id: number;
  code: string;
  name: string;
  contacts: Record<string, string>;
  landing_prefix: string;
  is_active: boolean;
  layout?: { id: number; version: number; display_name: string; file_format: string; column_map: Record<string, string> } | null;
}
const sections = {
  Configure: [
    ["partners","Partners"], ["layout-management","File layouts"], ["configuration","Business rules"], ["member-populations","Member populations"],
    ["postal","Postal references"], ["widget-registry","Widget registry"], ["suppression","Suppression lists"], ["seeds","SD file records"],
  ],
  Review: [["layout-approvals","Layout approvals"],["sandbox","Rules sandbox"],["ruleset-approvals","Ruleset approvals"],["suppression-approvals","Suppression approvals"],["run-approvals","Run decisions"]],
  Pipelines: [["pipeline","Pipeline Designer"],["pipeline-runs","Pipeline versions & runs"],["run-monitoring","Runs & downloads"],["lineage","Record lineage"]],
  Administration: [["users","User access"],["audit","Audit log"]],
};
const destinations: Record<string,[string,string]> = {
  partners:["layout-management","Configure file layouts"],
  "layout-management":["pipeline","Use published file layout in pipeline"],
  configuration:["sandbox","Test business rules"], sandbox:["ruleset-approvals","Review ruleset approvals"],
  "layout-approvals":["configuration","Configure business rules"], "ruleset-approvals":["postal","Configure postal references"],
  postal:["pipeline","Choose references in the pipeline designer"],
  "widget-registry":["pipeline","Add published widgets to a pipeline"],
  suppression:["suppression-approvals","Review suppression submissions"],
  "suppression-approvals":["seeds","Configure SD file records"],
  seeds:["pipeline","Open Pipeline Designer"], "run-approvals":["run-monitoring","View run status"],
  "run-monitoring":["lineage","Inspect record history"], lineage:["run-monitoring","Return to runs"],
};
export default function AdminPage() {
  const [partners, setPartners] = useState<PartnerSummary[]>([]);
  const [params,setParams] = useSearchParams();
  const requested=params.get("section") || "pipeline";
  const sectionId=requested==="instructions"?"partners":requested;
  const group=Object.entries(sections).find(([,items])=>items.some(([id])=>id===sectionId))?.[0] as keyof typeof sections | undefined;
  const activeGroup=group || "Pipelines";
  const tab=group ? sectionId : "pipeline";
  function setTab(section:string) {
    setParams(previous=>{const next=new URLSearchParams(previous); next.set("section",section); return next;});
  }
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
        <div className="admin-workspace">
          <nav aria-label="Admin workflow" className="admin-groups">{Object.entries(sections).map(([label,items])=>
            <button key={label} aria-current={label===activeGroup?"page":undefined} onClick={()=>setTab(items[0][0])}>{label}</button>)}</nav>
          <nav aria-label={activeGroup+" sections"} className="admin-sections">{sections[activeGroup].map(([id,label])=>
            <button key={id} aria-current={id===tab?"page":undefined} onClick={()=>setTab(id)}>{label}</button>)}</nav>
          <div className="admin-panel" key={tab}>
          {tab === "pipeline" ? (
            <PipelineDesigner onConfigure={setTab} partners={partners} onRunCreated={showNewRun} />
          ) : tab === "pipeline-runs" ? (
            <PipelineRunsPage partners={partners} onRunCreated={showNewRun} />
          ) : tab === "users" ? (
            <UserManagementPanel currentUser={user} partners={partners} />
          ) : tab === "partners" ? (
            <><PartnerManagementPanel partners={partners} onPartnersChanged={refreshPartners} />
              <details className="partner-exceptions" key={requested} open={requested==="instructions"}>
                <summary>Partner-specific instructions (optional)</summary>
                <ClientInstructionsPanel partners={partners}/>
              </details></>
          ) : tab === "configuration" || tab === "postal" ? (
            <ConfigurationManagementPanel section={tab==="postal"?"postal":"rules"} />
          ) : tab === "seeds" ? (
            <MemberPopulationPanel seeds partners={partners}/>
          ) : tab === "member-populations" ? (
            <MemberPopulationPanel partners={partners}/>
          ) : tab === "widget-registry" ? (
            <WidgetRegistryPanel partners={partners} isAdmin />
          ) : tab === "suppression" ? (
            <SuppressionManagementPanel currentUserId={user.id} currentRole="ADMIN"/>
          ) : tab === "audit" ? (
            <AuditLogPanel currentUserId={user.id} />
          ) : tab === "sandbox" ? (
            <RulesSandboxPanel />
          ) : tab === "lineage" ? (
            <LineageInspectorPanel />
          ) : tab === "layout-approvals" ? (
            <LayoutApprovalPanel />
          ) : tab === "layout-management" ? (
            <AdminLayoutManagementPanel />
          ) : tab === "suppression-approvals" ? (
            <SuppressionApprovalPanel currentUserId={user.id} currentRole="ADMIN" />
          ) : tab === "ruleset-approvals" ? (
            <RulesetApprovalPanel />
          ) : tab === "run-approvals" ? (
            <RunApprovalPanel />
          ) : (
            <RunMetricsPanel initialRunId={newRunId} />
          )}
          </div>
          {destinations[tab] && <footer className="admin-next"><button onClick={()=>setTab(destinations[tab][0])}>{destinations[tab][1]}</button>
            {destinations[tab][0]!=="pipeline" && <button onClick={()=>setTab("pipeline")}>Open Pipeline Designer</button>}</footer>}
        </div>
      )}
    </RoleLayout>
  );
}
