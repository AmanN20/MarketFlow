import RoleLayout from "../components/RoleLayout";
import NotificationHistoryPanel from "../components/NotificationHistoryPanel";
import LineageInspectorPanel from "../components/LineageInspectorPanel";

export default function ReadOnlyPage() {
  return (
    <RoleLayout
      expectedRole="READ_ONLY"
      title="Read-Only Audit & View"
      subtitle="View-only dashboards, run status & masked compliance audit records"
      accentColor="#E5EEE4"
    >
      {(user) => (
        <div style={{ display: "grid", gap: 20 }}>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14 }}>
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
          </div>

          <section style={panelStyle}>
            <h2 style={{ margin: "0 0 10px", fontSize: 16, fontWeight: 700, color: "#0F172A" }}>
              Compliance &amp; Status Overview
            </h2>
            <p style={{ margin: 0, fontSize: 13.5, color: "#475569", lineHeight: 1.6 }}>
              You have read-only visibility into authorized run statuses, aggregate waterfall counts, and permitted audit logs.
              Personal information remains masked.
            </p>
          </section>

          <NotificationHistoryPanel />

          <LineageInspectorPanel />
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
