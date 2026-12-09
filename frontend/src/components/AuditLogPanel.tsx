import { useCallback, useEffect, useState } from "react";
import { Filter, RefreshCw } from "lucide-react";

interface AuditActor {
  id: number;
  email: string;
  full_name: string;
}

interface AuditEntry {
  id: number;
  timestamp: string;
  user_id: number | null;
  user: AuditActor | null;
  action: string;
  entity_type: string;
  entity_id: string;
  old_value: Record<string, unknown> | null;
  new_value: Record<string, unknown> | null;
}

interface AuditLogPanelProps {
  currentUserId: number;
}

interface AuditUser {
  id: number;
  full_name: string;
  email: string;
}

export default function AuditLogPanel({ currentUserId }: AuditLogPanelProps) {
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [users, setUsers] = useState<AuditUser[]>([]);
  const [action, setAction] = useState("");
  const [userId, setUserId] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const loadEntries = useCallback(async () => {
    const token = sessionStorage.getItem("mf_token");
    if (!token) return;
    setLoading(true);
    setError("");
    const params = new URLSearchParams({ limit: "500" });
    if (action) params.set("action", action);
    if (userId) params.set("user_id", userId);
    if (dateFrom) params.set("date_from", dateFrom);
    if (dateTo) params.set("date_to", dateTo);

    try {
      const response = await fetch(`/api/v1/audit-logs?${params.toString()}`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) throw new Error("Unable to load audit records");
      setEntries(await response.json());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to load audit records");
    } finally {
      setLoading(false);
    }
  }, [action, dateFrom, dateTo, userId]);

  useEffect(() => {
    void loadEntries();
  }, [loadEntries]);

  useEffect(() => {
    const token = sessionStorage.getItem("mf_token");
    if (!token) return;
    fetch("/api/v1/users", { headers: { Authorization: `Bearer ${token}` } })
      .then((response) => (response.ok ? response.json() : []))
      .then((data: AuditUser[]) => setUsers(data))
      .catch(() => setUsers([]));
  }, []);

  return (
    <section style={panelStyle}>
      <div style={{ display: "flex", justifyContent: "space-between", gap: 12, alignItems: "flex-start", flexWrap: "wrap" }}>
        <div>
          <h2 style={h2Style}>Audit Log</h2>
          <p style={descriptionStyle}>Immutable administrative activity and configuration history.</p>
        </div>
        <button type="button" onClick={() => void loadEntries()} style={secondaryButtonStyle} disabled={loading}>
          <RefreshCw size={14} /> Refresh
        </button>
      </div>

      <div style={filterStyle}>
        <Filter size={15} style={{ color: "#475569", marginTop: 23 }} />
        <label style={fieldLabelStyle}>User<select value={userId} onChange={(e) => setUserId(e.target.value)} style={inputStyle}><option value="">All users</option>{users.map((item) => <option key={item.id} value={item.id}>{item.full_name} (#{item.id})</option>)}</select></label>
        <label style={fieldLabelStyle}>Action<select value={action} onChange={(e) => setAction(e.target.value)} style={inputStyle}><option value="">All actions</option>{ACTION_OPTIONS.map((item) => <option key={item} value={item}>{item}</option>)}</select></label>
        <label style={fieldLabelStyle}>From<input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} style={inputStyle} /></label>
        <label style={fieldLabelStyle}>To<input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} style={inputStyle} /></label>
      </div>

      {error && <div style={errorStyle}>{error}</div>}
      <div style={{ overflowX: "auto", marginTop: 16 }}>
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 12.5 }}>
          <thead><tr style={{ background: "#E5EEE4", textAlign: "left" }}><th style={thStyle}>Date &amp; time</th><th style={thStyle}>User</th><th style={thStyle}>Action</th><th style={thStyle}>Entity</th><th style={thStyle}>Changes</th></tr></thead>
          <tbody>
            {entries.map((entry) => <tr key={entry.id} style={{ borderTop: "1px solid #E2E8F0", verticalAlign: "top" }}>
              <td style={tdStyle}>{formatTimestamp(entry.timestamp)}</td>
              <td style={tdStyle}>{entry.user ? <><div style={{ fontWeight: 600 }}>{entry.user.full_name}</div><div style={{ color: "#64748B" }}>{entry.user.email}</div></> : `User #${entry.user_id ?? "system"}`}</td>
              <td style={tdStyle}><code>{entry.action}</code></td>
              <td style={tdStyle}><code>{entry.entity_type} #{entry.entity_id}</code></td>
              <td style={tdStyle}><div><strong>Old:</strong> {formatChange(entry.old_value)}</div><div style={{ marginTop: 4 }}><strong>New:</strong> {formatChange(entry.new_value)}</div></td>
            </tr>)}
            {!loading && entries.length === 0 && <tr><td colSpan={5} style={{ ...tdStyle, color: "#64748B", textAlign: "center", padding: 24 }}>No audit records match the selected filters.</td></tr>}
          </tbody>
        </table>
      </div>
      <div style={{ marginTop: 12, color: "#64748B", fontSize: 11.5 }}>Showing {entries.length} record(s) · Viewing as Admin user #{currentUserId}</div>
    </section>
  );
}

const ACTION_OPTIONS = ["USER_CREATED", "USER_UPDATED", "USER_ROLE_CHANGED", "USER_PARTNERS_UPDATED", "USER_ACTIVATED", "USER_DEACTIVATED", "PARTNER_CREATED", "PARTNER_UPDATED", "LAYOUT_UPDATED"];
const formatChange = (value: Record<string, unknown> | null) => value ? JSON.stringify(value) : "—";
const formatTimestamp = (value: string) => new Date(value).toLocaleString();
const panelStyle: React.CSSProperties = { background: "#FFFFFF", border: "1px solid #D5DDD6", borderRadius: 8, padding: 20, boxShadow: "0 1px 2px rgba(15,23,42,0.04)" };
const h2Style: React.CSSProperties = { margin: "0 0 6px", fontSize: 16, fontWeight: 700, color: "#0F172A" };
const descriptionStyle: React.CSSProperties = { margin: 0, color: "#475569", fontSize: 13 };
const filterStyle: React.CSSProperties = { display: "flex", alignItems: "flex-end", gap: 10, flexWrap: "wrap", marginTop: 18, padding: 12, background: "#F6F4E8", border: "1px solid #E2E8F0", borderRadius: 6 };
const fieldLabelStyle: React.CSSProperties = { display: "grid", gap: 4, color: "#334155", fontSize: 11.5, fontWeight: 600 };
const inputStyle: React.CSSProperties = { minWidth: 125, padding: "7px 8px", border: "1px solid #CBD5E1", borderRadius: 4, background: "#FFFFFF", color: "#0F172A", fontSize: 12 };
const secondaryButtonStyle: React.CSSProperties = { display: "inline-flex", alignItems: "center", gap: 6, padding: "7px 11px", border: "1px solid #C0E1D2", borderRadius: 5, background: "#E5EEE4", color: "#162623", fontSize: 12, fontWeight: 600, cursor: "pointer" };
const thStyle: React.CSSProperties = { padding: "10px 12px", fontWeight: 600, color: "#334155", whiteSpace: "nowrap" };
const tdStyle: React.CSSProperties = { padding: "10px 12px", color: "#1E293B", lineHeight: 1.45 };
const errorStyle: React.CSSProperties = { marginTop: 14, padding: 10, borderRadius: 5, background: "#FDECEC", border: "1px solid #DC9B9B", color: "#8B2C2C", fontSize: 12.5 };
