import { useEffect, useState } from "react";
import { Building2, ClipboardList, Users } from "lucide-react";
import RoleLayout from "../components/RoleLayout";
import UserManagementPanel from "../components/UserManagementPanel";
import AuditLogPanel from "../components/AuditLogPanel";

interface PartnerSummary {
  id: number;
  code: string;
  name: string;
  delivery_schedule_cron: string;
}

export default function AdminPage() {
  const [partners, setPartners] = useState<PartnerSummary[]>([]);
  const [tab, setTab] = useState<"users" | "partners" | "audit">("users");

  useEffect(() => {
    const token = localStorage.getItem("mf_token");
    if (!token) return;
    fetch("/api/v1/partners", { headers: { Authorization: `Bearer ${token}` } })
      .then((r) => (r.ok ? r.json() : []))
      .then((data) => setPartners(data))
      .catch(() => {});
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
          </div>

          {tab === "users" ? (
            <UserManagementPanel currentUser={user} partners={partners} />
          ) : tab === "partners" ? (
            <section style={panelStyle}>
              <h2 style={h2Style}>Onboarded Partners</h2>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
                <thead>
                  <tr style={{ background: "#E5EEE4", textAlign: "left" }}>
                    <th style={thStyle}>Code</th>
                    <th style={thStyle}>Partner Name</th>
                    <th style={thStyle}>Schedule (Cron)</th>
                  </tr>
                </thead>
                <tbody>
                  {partners.map((p) => (
                    <tr key={p.id} style={{ borderTop: "1px solid #E2E8F0" }}>
                      <td style={tdStyle}>
                        <code>{p.code}</code>
                      </td>
                      <td style={tdStyle}>{p.name}</td>
                      <td style={tdStyle}>
                        <code>{p.delivery_schedule_cron}</code>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </section>
          ) : (
            <AuditLogPanel currentUserId={user.id} />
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

const panelStyle: React.CSSProperties = {
  background: "#FFFFFF",
  border: "1px solid #D5DDD6",
  borderRadius: 8,
  padding: 20,
  boxShadow: "0 1px 2px rgba(15,23,42,0.04)",
};

const h2Style: React.CSSProperties = { margin: "0 0 14px", fontSize: 16, fontWeight: 700, color: "#0F172A" };
const thStyle: React.CSSProperties = { padding: "10px 12px", fontWeight: 600, color: "#334155" };
const tdStyle: React.CSSProperties = { padding: "10px 12px", color: "#1E293B" };
