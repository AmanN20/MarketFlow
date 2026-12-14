import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import "./AdminWorkspace.css";
import ClientInstructionsPanel from "../components/ClientInstructionsPanel";
import ConfigurationManagementPanel from "../components/ConfigurationManagementPanel";
import LayoutApprovalPanel from "../components/LayoutApprovalPanel";
import LineageInspectorPanel from "../components/LineageInspectorPanel";
import MemberPopulationPanel from "../components/MemberPopulationPanel";
import PartnerLayoutPanel from "../components/PartnerLayoutPanel";
import PipelineDesigner from "../components/PipelineDesigner";
import RunApprovalPanel from "../components/RunApprovalPanel";
import RunMetricsPanel from "../components/RunMetricsPanel";
import RulesetApprovalPanel from "../components/RulesetApprovalPanel";
import RulesSandboxPanel from "../components/RulesSandboxPanel";
import SuppressionApprovalPanel from "../components/SuppressionApprovalPanel";
import SuppressionManagementPanel from "../components/SuppressionManagementPanel";
import SuppressionRulesPanel from "../components/SuppressionRulesPanel";
import RoleLayout from "../components/RoleLayout";
import { PartnerOption } from "../types/auth";

const sections = {
  Configure: [
    ["layout-management", "File layouts"], ["configuration", "Business rules"], ["postal", "Postal references"],
    ["media-links", "Campaign media links"], ["members", "Member populations"], ["suppression", "Suppression lists"],
    ["exclusions", "Product exclusions"], ["seeds", "SD file records"], ["instructions", "Client instructions"],
  ],
  Review: [["layout-approvals", "Layout approvals"], ["sandbox", "Rules sandbox"], ["ruleset-approvals", "Ruleset approvals"],
    ["suppression-approvals", "Suppression approvals"], ["run-approvals", "Run decisions"]],
  Pipelines: [["pipeline", "Pipeline Designer"], ["run-monitoring", "Runs & downloads"], ["lineage", "Record lineage"]],
};

const destinations: Record<string, [string, string]> = {
  "layout-management": ["pipeline", "Use published file layout in pipeline"],
  configuration: ["sandbox", "Test business rules"], sandbox: ["ruleset-approvals", "Review ruleset approvals"],
  "layout-approvals": ["configuration", "Configure business rules"], "ruleset-approvals": ["postal", "Configure postal references"],
  postal: ["media-links", "Configure campaign media links"], "media-links": ["members", "Configure member populations"],
  members: ["suppression", "Configure suppression lists"], suppression: ["suppression-approvals", "Review suppression submissions"],
  "suppression-approvals": ["exclusions", "Configure product exclusions"], exclusions: ["seeds", "Configure SD file records"],
  seeds: ["pipeline", "Open Pipeline Designer"], "run-approvals": ["run-monitoring", "View run status"],
  "run-monitoring": ["lineage", "Inspect record history"], lineage: ["run-monitoring", "Return to runs"],
};

type WorkflowGroup = keyof typeof sections;

export default function OperationsPage() {
  const [partners, setPartners] = useState<PartnerOption[]>([]);
  const [partnersLoaded, setPartnersLoaded] = useState(false);
  const [partnerLoadError, setPartnerLoadError] = useState("");
  const [params, setParams] = useSearchParams();
  const requested = params.get("section") || "pipeline";
  const group = (Object.entries(sections).find(([, items]) => items.some(([id]) => id === requested))?.[0] || "Pipelines") as WorkflowGroup;
  const tab = sections[group].some(([id]) => id === requested) ? requested : "pipeline";
  const [newRunId, setNewRunId] = useState("");

  useEffect(() => {
    const token = sessionStorage.getItem("mf_token");
    if (!token) return;
    fetch("/api/v1/partners", { headers: { Authorization: `Bearer ${token}` } })
      .then(async response => {
        const body = await response.json();
        if (!response.ok) throw new Error(body.detail || "Could not load your assigned partners.");
        setPartners(body);
      })
      .catch(error => setPartnerLoadError(error instanceof Error ? error.message : "Could not load assigned partners."))
      .finally(() => setPartnersLoaded(true));
  }, []);

  function setTab(section: string) {
    setParams(previous => { const next = new URLSearchParams(previous); next.set("section", section); return next; });
  }

  function setGroup(next: WorkflowGroup) { setTab(sections[next][0][0]); }

  function showNewRun(runId: string) {
    setNewRunId(runId);
    setTab("run-monitoring");
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function openPipelineSource(section: string) {
    const mapping: Record<string, string> = {
      "layout-management": "layout-management", members: "members", "media-links": "media-links", seeds: "seeds",
      postal: "postal", suppression: "suppression", exclusions: "exclusions", "run-monitoring": "run-monitoring",
      configuration: "configuration",
    };
    setTab(mapping[section] || "configuration");
  }

  return <RoleLayout expectedRole="DATA_OPS" title="Data Operations" subtitle="Partner-scoped configuration, pipeline design, execution & review" accentColor="#C0E1D2">
    {(user) => <div className="admin-workspace">
      <nav aria-label="Operations workflow" className="admin-groups">{Object.keys(sections).map(label => {
        const name = label as WorkflowGroup;
        return <button key={label} aria-current={name === group ? "page" : undefined} onClick={() => setGroup(name)}>{label}</button>;
      })}</nav>
      <nav aria-label={group + " sections"} className="admin-sections">{sections[group].map(([id, label]) =>
        <button key={id} aria-current={id === tab ? "page" : undefined} onClick={() => setTab(id)}>{label}</button>)}</nav>
      <div className="admin-panel" key={tab}>
        {tab === "pipeline" && (partnerLoadError ? <p role="alert">{partnerLoadError}</p> : partners.length ? <PipelineDesigner onConfigure={openPipelineSource} partners={partners} onRunCreated={showNewRun} /> : <p>{partnersLoaded ? "No partner access has been assigned. Ask an Admin to assign your partner scope." : "Loading your assigned partners…"}</p>)}
        {tab === "run-monitoring" && <RunMetricsPanel initialRunId={newRunId} />}
        {tab === "lineage" && <LineageInspectorPanel />}
        {tab === "layout-management" && <PartnerLayoutPanel />}
        {(tab === "configuration" || tab === "postal") && <ConfigurationManagementPanel section={tab === "postal" ? "postal" : "rules"} partnerScopedReferences={tab === "postal"} />}
        {["members", "media-links", "seeds"].includes(tab) && <MemberPopulationPanel seeds={tab === "seeds"} media={tab === "media-links"} partners={partners} />}
        {tab === "suppression" && <SuppressionManagementPanel currentUserId={user.id} currentRole="DATA_OPS" />}
        {tab === "exclusions" && <SuppressionRulesPanel />}
        {tab === "instructions" && <ClientInstructionsPanel partners={partners} />}
        {tab === "layout-approvals" && <LayoutApprovalPanel currentRole="DATA_OPS" />}
        {tab === "sandbox" && <RulesSandboxPanel />}
        {tab === "ruleset-approvals" && <RulesetApprovalPanel currentRole="DATA_OPS" />}
        {tab === "suppression-approvals" && <SuppressionApprovalPanel currentUserId={user.id} currentRole="DATA_OPS" />}
        {tab === "run-approvals" && <RunApprovalPanel />}
      </div>
      {destinations[tab] && <footer className="admin-next"><button onClick={() => setTab(destinations[tab][0])}>{destinations[tab][1]}</button>
        {destinations[tab][0] !== "pipeline" && <button onClick={() => setTab("pipeline")}>Open Pipeline Designer</button>}</footer>}
    </div>}
  </RoleLayout>;
}
