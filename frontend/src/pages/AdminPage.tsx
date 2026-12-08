import { useEffect, useState } from "react";
import RoleLayout from "../components/RoleLayout";

interface PartnerSummary {
  id: number;
  code: string;
  name: string;
  delivery_schedule_cron: string;
}

export default function AdminPage() {
  const [partners, setPartners] = useState<PartnerSummary[]>([]);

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
      subtitle="Users, partner onboarding, rulesets, tolerances & Maker-Checker approvals"
      accentColor="#DC9B9B"
    >
      {() => (
        <div style={{ display: "grid", gap: 20 }}>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 14 }}>
            <StatCard label="Onboarded Partners" value={String(partners.length)} note="Active schedules & layouts" />
            <StatCard label="Maker-Checker Queue" value="0 Pending" note="Self-approval blocked" />
            <StatCard label="Active Ruleset" value="v1" note="Config-driven tolerances" />
          </div>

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
                    <td style={tdStyle}><code>{p.code}</code></td>
                    <td style={tdStyle}>{p.name}</td>
                    <td style={tdStyle}><code>{p.delivery_schedule_cron}</code></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </div>
      )}
    </RoleLayout>
  );
}

function StatCard({ label, value, note }: { label: string; value: string; note: string }) {
  return (
    <div style={panelStyle}>
      <div style={{ fontSize: 12, color: "#64748B", fontWeight: 600 }}>{label}</div>
      <div style={{ fontSize: 24, fontWeight: 700, color: "#0F172A", margin: "6px 0 4px" }}>{value}</div>
      <div style={{ fontSize: 12, color: "#475569" }}>{note}</div>
    </div>
  );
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
