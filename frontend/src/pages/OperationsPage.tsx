import RoleLayout from "../components/RoleLayout";
import PartnerFileUploadPanel from "../components/PartnerFileUploadPanel";
import PartnerLayoutPanel from "../components/PartnerLayoutPanel";
import SuppressionManagementPanel from "../components/SuppressionManagementPanel";
import RunMetricsPanel from "../components/RunMetricsPanel";
import NotificationHistoryPanel from "../components/NotificationHistoryPanel";

export default function OperationsPage() {
  return (
    <RoleLayout
      expectedRole="DATA_OPS"
      title="Data Operations"
      subtitle="Partner file intake, layout submission, pipeline execution & breach investigation"
      accentColor="#C0E1D2"
    >
      {() => (
        <div style={{ display: "grid", gap: 20 }}>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14 }}>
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
          </div>

          <section style={panelStyle}>
            <h2 style={{ margin: "0 0 10px", fontSize: 16, fontWeight: 700, color: "#0F172A" }}>
              Operations Console
            </h2>
            <p style={{ margin: 0, fontSize: 13.5, color: "#475569", lineHeight: 1.6 }}>
              Authorized for file uploads, applying partner layouts, submitting new layouts and suppression lists for Admin approval,
              monitoring/retrying failed runs, and downloading final mail &amp; reject files.
            </p>
          </section>

          <PartnerFileUploadPanel />
          <PartnerLayoutPanel />
          <SuppressionManagementPanel />
          <RunMetricsPanel />
          <NotificationHistoryPanel />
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
