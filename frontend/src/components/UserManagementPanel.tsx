import { FormEvent, useEffect, useState } from "react";
import { Edit2, Plus, Search, Shield, UserCheck, UserX, X } from "lucide-react";
import { AuthUser, PartnerOption, UserRole } from "../types/auth";

export interface ManagedUser {
  id: number;
  email: string;
  full_name: string;
  role: UserRole;
  is_active: boolean;
  partner_id: number | null;
  partner_ids: number[];
  partners: PartnerOption[];
  created_at: string;
}

interface UserManagementPanelProps {
  currentUser: AuthUser;
  partners: PartnerOption[];
}

const ROLE_OPTIONS: { value: UserRole; label: string }[] = [
  { value: "ADMIN", label: "Admin" },
  { value: "DATA_OPS", label: "Data Operations" },
  { value: "ANALYST", label: "Analyst" },
  { value: "READ_ONLY", label: "Read-only" },
  { value: "CAMPAIGN_CREATOR", label: "Campaign Creator" },
];

export default function UserManagementPanel({ currentUser, partners }: UserManagementPanelProps) {
  const [users, setUsers] = useState<ManagedUser[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [search, setSearch] = useState("");
  const [roleFilter, setRoleFilter] = useState<string>("ALL");

  // Modal state
  const [modalOpen, setModalOpen] = useState(false);
  const [editingUser, setEditingUser] = useState<ManagedUser | null>(null);
  const [formName, setFormName] = useState("");
  const [formEmail, setFormEmail] = useState("");
  const [formPassword, setFormPassword] = useState("");
  const [formRole, setFormRole] = useState<UserRole>("ANALYST");
  const [formPartnerIds, setFormPartnerIds] = useState<number[]>([]);
  const [formActive, setFormActive] = useState(true);
  const [saving, setSaving] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  function getToken(): string {
    return sessionStorage.getItem("mf_token") || "";
  }

  async function loadUsers() {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch("/api/v1/users", {
        headers: { Authorization: `Bearer ${getToken()}` },
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to load users");
      setUsers(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Error loading users");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    loadUsers();
  }, []);

  function openCreateModal() {
    setEditingUser(null);
    setFormName("");
    setFormEmail("");
    setFormPassword("");
    setFormRole("ANALYST");
    setFormPartnerIds(partners.length > 0 ? [partners[0].id] : []);
    setFormActive(true);
    setFormError(null);
    setModalOpen(true);
  }

  function openEditModal(u: ManagedUser) {
    setEditingUser(u);
    setFormName(u.full_name);
    setFormEmail(u.email);
    setFormPassword("");
    setFormRole(u.role);
    setFormPartnerIds(u.partner_ids || []);
    setFormActive(u.is_active);
    setFormError(null);
    setModalOpen(true);
  }

  function togglePartner(pid: number) {
    setFormPartnerIds((prev) =>
      prev.includes(pid) ? prev.filter((id) => id !== pid) : [...prev, pid]
    );
  }

  async function handleSaveUser(e: FormEvent) {
    e.preventDefault();
    setFormError(null);
    setSaving(true);

    try {
      const url = editingUser ? `/api/v1/users/${editingUser.id}` : "/api/v1/users";
      const method = editingUser ? "PUT" : "POST";
      const payload: Record<string, unknown> = {
        full_name: formName,
        email: formEmail,
        role: formRole,
        partner_ids: formPartnerIds,
        is_active: formActive,
      };
      if (!editingUser || formPassword.trim().length > 0) {
        payload.password = formPassword;
      }

      const res = await fetch(url, {
        method,
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${getToken()}`,
        },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to save user");

      setModalOpen(false);
      await loadUsers();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Save failed");
    } finally {
      setSaving(false);
    }
  }

  async function handleToggleStatus(u: ManagedUser) {
    setError(null);
    try {
      const res = await fetch(`/api/v1/users/${u.id}/status`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${getToken()}`,
        },
        body: JSON.stringify({ is_active: !u.is_active }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Status update failed");
      await loadUsers();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Status update failed");
    }
  }

  const filteredUsers = users.filter((u) => {
    const matchesSearch =
      u.full_name.toLowerCase().includes(search.toLowerCase()) ||
      u.email.toLowerCase().includes(search.toLowerCase());
    const matchesRole = roleFilter === "ALL" || u.role === roleFilter;
    return matchesSearch && matchesRole;
  });

  const activeCount = users.filter((u) => u.is_active).length;
  const inactiveCount = users.length - activeCount;

  return (
    <div style={{ display: "grid", gap: 18 }}>
      {/* Summary Cards */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))", gap: 14 }}>
        <div style={cardStyle}>
          <div style={statLabel}>Total Users</div>
          <div style={statValue}>{users.length}</div>
          <div style={statNote}>Registered across 4 RBAC roles</div>
        </div>
        <div style={cardStyle}>
          <div style={statLabel}>Active Accounts</div>
          <div style={statValue}>{activeCount}</div>
          <div style={statNote}>Permitted to authenticate</div>
        </div>
        <div style={cardStyle}>
          <div style={statLabel}>Deactivated</div>
          <div style={{ ...statValue, color: inactiveCount > 0 ? "#991B1B" : "#0F172A" }}>{inactiveCount}</div>
          <div style={statNote}>Blocked at login &amp; API level</div>
        </div>
      </div>

      {/* Main Users Table Card */}
      <section style={cardStyle}>
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            marginBottom: 16,
          }}
        >
          <div>
            <h2 style={{ margin: 0, fontSize: 16, fontWeight: 700, color: "#0F172A" }}>
              User Directory &amp; Partner Access Control
            </h2>
            <p style={{ margin: "4px 0 0", fontSize: 12.5, color: "#64748B" }}>
              Assign roles and one or more authorized partners per user. All changes are audited.
            </p>
          </div>

          <button
            type="button"
            onClick={openCreateModal}
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              padding: "9px 14px",
              borderRadius: 6,
              border: "1px solid #162623",
              background: "#162623",
              color: "#F6F4E8",
              fontSize: 13,
              fontWeight: 600,
              cursor: "pointer",
            }}
          >
            <Plus size={15} /> Add User
          </button>
        </div>

        {/* Filter Bar */}
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10, marginBottom: 16 }}>
          <div style={{ position: "relative", flex: "1 1 240px" }}>
            <Search size={14} style={{ position: "absolute", left: 10, top: 10, color: "#64748B" }} />
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search by name or email..."
              style={{ ...inputStyle, paddingLeft: 32 }}
            />
          </div>
          <select
            value={roleFilter}
            onChange={(e) => setRoleFilter(e.target.value)}
            style={{ ...inputStyle, width: "auto", minWidth: 170 }}
          >
            <option value="ALL">All Roles</option>
            {ROLE_OPTIONS.map((r) => (
              <option key={r.value} value={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </div>

        {error && (
          <div style={errorBannerStyle} role="alert">
            {error}
          </div>
        )}

        {loading ? (
          <p style={{ fontSize: 13, color: "#64748B" }}>Loading users...</p>
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
              <thead>
                <tr style={{ background: "#E5EEE4", textAlign: "left" }}>
                  <th style={thStyle}>User</th>
                  <th style={thStyle}>Role</th>
                  <th style={thStyle}>Partner Access</th>
                  <th style={thStyle}>Status</th>
                  <th style={{ ...thStyle, textAlign: "right" }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredUsers.map((u) => {
                  const isSelf = u.id === currentUser.id;
                  return (
                    <tr key={u.id} style={{ borderTop: "1px solid #E2E8F0" }}>
                      <td style={tdStyle}>
                        <div style={{ fontWeight: 600, color: "#0F172A" }}>{u.full_name}</div>
                        <div style={{ fontSize: 12, color: "#64748B" }}>{u.email}</div>
                      </td>
                      <td style={tdStyle}>
                        <span
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: 4,
                            padding: "3px 8px",
                            borderRadius: 4,
                            fontSize: 11.5,
                            fontWeight: 700,
                            background: u.role === "ADMIN" ? "rgba(220,155,155,0.28)" : "#E5EEE4",
                            border: "1px solid #CBD5E1",
                            color: "#0F172A",
                          }}
                        >
                          <Shield size={11} /> {u.role}
                        </span>
                      </td>
                      <td style={tdStyle}>
                        {u.partners.length > 0 ? (
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 4 }}>
                            {u.partners.map((p) => (
                              <span key={p.id} style={partnerChipStyle}>
                                {p.name}
                              </span>
                            ))}
                          </div>
                        ) : u.role === "ADMIN" || u.role === "DATA_OPS" ? (
                          <span style={{ fontSize: 12, color: "#334155", fontWeight: 500 }}>Global Access</span>
                        ) : (
                          <span style={{ fontSize: 12, color: "#991B1B" }}>No partners assigned</span>
                        )}
                      </td>
                      <td style={tdStyle}>
                        <span
                          style={{
                            padding: "3px 8px",
                            borderRadius: 4,
                            fontSize: 11.5,
                            fontWeight: 600,
                            background: u.is_active ? "#C0E1D2" : "rgba(220,155,155,0.3)",
                            color: u.is_active ? "#0F2922" : "#7F1D1D",
                          }}
                        >
                          {u.is_active ? "Active" : "Deactivated"}
                        </span>
                      </td>
                      <td style={{ ...tdStyle, textAlign: "right" }}>
                        <div style={{ display: "inline-flex", gap: 6 }}>
                          <button
                            type="button"
                            onClick={() => openEditModal(u)}
                            style={actionBtnStyle}
                            title="Edit user, role & partner access"
                          >
                            <Edit2 size={13} /> Edit
                          </button>
                          <button
                            type="button"
                            disabled={isSelf}
                            onClick={() => handleToggleStatus(u)}
                            style={{
                              ...actionBtnStyle,
                              opacity: isSelf ? 0.45 : 1,
                              cursor: isSelf ? "not-allowed" : "pointer",
                              borderColor: u.is_active ? "#DC9B9B" : "#C0E1D2",
                              color: u.is_active ? "#7F1D1D" : "#0F2922",
                            }}
                            title={isSelf ? "Cannot deactivate your own account" : "Toggle user active status"}
                          >
                            {u.is_active ? <UserX size={13} /> : <UserCheck size={13} />}
                            {u.is_active ? "Deactivate" : "Activate"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {/* Add / Edit User Modal */}
      {modalOpen && (
        <div
          style={{
            position: "fixed",
            inset: 0,
            background: "rgba(15, 23, 42, 0.45)",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            padding: 16,
            zIndex: 50,
          }}
        >
          <div
            style={{
              width: "100%",
              maxWidth: 520,
              background: "#FFFFFF",
              border: "1px solid #D5DDD6",
              borderTop: "4px solid #162623",
              borderRadius: 8,
              padding: 24,
              maxHeight: "90vh",
              overflowY: "auto",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 16 }}>
              <h3 style={{ margin: 0, fontSize: 17, fontWeight: 700, color: "#0F172A" }}>
                {editingUser ? `Edit User — ${editingUser.full_name}` : "Create New User"}
              </h3>
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                style={{ background: "none", border: "none", cursor: "pointer", color: "#64748B" }}
              >
                <X size={18} />
              </button>
            </div>

            <form onSubmit={handleSaveUser} style={{ display: "grid", gap: 14 }}>
              <div>
                <label style={fieldLabel}>Full Name</label>
                <input
                  type="text"
                  required
                  value={formName}
                  onChange={(e) => setFormName(e.target.value)}
                  style={inputStyle}
                />
              </div>

              <div>
                <label style={fieldLabel}>Work Email</label>
                <input
                  type="email"
                  required
                  value={formEmail}
                  onChange={(e) => setFormEmail(e.target.value)}
                  style={inputStyle}
                />
              </div>

              <div>
                <label style={fieldLabel}>
                  {editingUser ? "Reset Password (leave blank to keep current)" : "Password"}
                </label>
                <input
                  type="password"
                  required={!editingUser}
                  minLength={editingUser && !formPassword ? undefined : 8}
                  value={formPassword}
                  onChange={(e) => setFormPassword(e.target.value)}
                  placeholder="Minimum 8 characters"
                  style={inputStyle}
                />
              </div>

              <div>
                <label style={fieldLabel}>Assigned Role</label>
                <select
                  value={formRole}
                  onChange={(e) => setFormRole(e.target.value as UserRole)}
                  disabled={editingUser?.id === currentUser.id}
                  style={inputStyle}
                >
                  {ROLE_OPTIONS.map((r) => (
                    <option key={r.value} value={r.value}>
                      {r.label} ({r.value})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                  <label style={{ ...fieldLabel, marginBottom: 0 }}>Authorized Partner Access</label>
                  <div style={{ display: "flex", gap: 8, fontSize: 11.5 }}>
                    <button
                      type="button"
                      onClick={() => setFormPartnerIds(partners.map((p) => p.id))}
                      style={linkBtnStyle}
                    >
                      Select All
                    </button>
                    <button type="button" onClick={() => setFormPartnerIds([])} style={linkBtnStyle}>
                      Clear
                    </button>
                  </div>
                </div>
                <div
                  style={{
                    border: "1px solid #CBD5E1",
                    borderRadius: 6,
                    background: "#F6F4E8",
                    padding: 10,
                    display: "grid",
                    gap: 6,
                    maxHeight: 150,
                    overflowY: "auto",
                  }}
                >
                  {partners.map((p) => (
                    <label
                      key={p.id}
                      style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, cursor: "pointer" }}
                    >
                      <input
                        type="checkbox"
                        checked={formPartnerIds.includes(p.id)}
                        onChange={() => togglePartner(p.id)}
                      />
                      <span>
                        {p.name} <code style={{ fontSize: 11, color: "#64748B" }}>({p.code})</code>
                      </span>
                    </label>
                  ))}
                </div>
                <div style={{ fontSize: 11.5, color: "#64748B", marginTop: 4 }}>
                  {formRole === "ADMIN" || formRole === "DATA_OPS"
                    ? "Leave empty for global access, or select specific partners to restrict."
                    : "Analyst and Read-only users can only view selected partners."}
                </div>
              </div>

              <label style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13, fontWeight: 600 }}>
                <input
                  type="checkbox"
                  checked={formActive}
                  disabled={editingUser?.id === currentUser.id}
                  onChange={(e) => setFormActive(e.target.checked)}
                />
                Account Active (uncheck to deactivate user)
              </label>

              {formError && (
                <div style={errorBannerStyle} role="alert">
                  {formError}
                </div>
              )}

              <div style={{ display: "flex", justifyContent: "flex-end", gap: 10, marginTop: 6 }}>
                <button
                  type="button"
                  onClick={() => setModalOpen(false)}
                  style={{
                    padding: "9px 14px",
                    borderRadius: 6,
                    border: "1px solid #CBD5E1",
                    background: "#FFFFFF",
                    fontSize: 13,
                    fontWeight: 600,
                    cursor: "pointer",
                  }}
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={saving}
                  style={{
                    padding: "9px 16px",
                    borderRadius: 6,
                    border: "1px solid #162623",
                    background: "#162623",
                    color: "#F6F4E8",
                    fontSize: 13,
                    fontWeight: 600,
                    cursor: saving ? "wait" : "pointer",
                  }}
                >
                  {saving ? "Saving..." : editingUser ? "Save Changes" : "Create User"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}

const cardStyle: React.CSSProperties = {
  background: "#FFFFFF",
  border: "1px solid #D5DDD6",
  borderRadius: 8,
  padding: 20,
  boxShadow: "0 1px 2px rgba(15,23,42,0.04)",
};
const statLabel: React.CSSProperties = { fontSize: 12, color: "#64748B", fontWeight: 600 };
const statValue: React.CSSProperties = { fontSize: 24, fontWeight: 700, color: "#0F172A", margin: "6px 0 4px" };
const statNote: React.CSSProperties = { fontSize: 12, color: "#475569" };
const thStyle: React.CSSProperties = { padding: "10px 12px", fontWeight: 600, color: "#334155" };
const tdStyle: React.CSSProperties = { padding: "10px 12px", color: "#1E293B", verticalAlign: "middle" };
const inputStyle: React.CSSProperties = {
  width: "100%",
  boxSizing: "border-box",
  padding: "8px 11px",
  borderRadius: 6,
  border: "1px solid #CBD5E1",
  background: "#F6F4E8",
  color: "#0F172A",
  fontSize: 13,
};
const fieldLabel: React.CSSProperties = { display: "block", fontSize: 12, fontWeight: 600, color: "#334155", marginBottom: 4 };
const partnerChipStyle: React.CSSProperties = {
  background: "#F6F4E8",
  border: "1px solid #D5DDD6",
  borderRadius: 4,
  padding: "2px 7px",
  fontSize: 11.5,
  fontWeight: 500,
};
const actionBtnStyle: React.CSSProperties = {
  display: "inline-flex",
  alignItems: "center",
  gap: 4,
  padding: "5px 9px",
  borderRadius: 5,
  border: "1px solid #CBD5E1",
  background: "#FFFFFF",
  fontSize: 12,
  fontWeight: 600,
  cursor: "pointer",
};
const linkBtnStyle: React.CSSProperties = {
  background: "none",
  border: "none",
  color: "#162623",
  fontWeight: 600,
  cursor: "pointer",
  padding: 0,
  textDecoration: "underline",
};
const errorBannerStyle: React.CSSProperties = {
  background: "rgba(220, 155, 155, 0.22)",
  border: "1px solid #DC9B9B",
  color: "#7F1D1D",
  padding: "9px 12px",
  borderRadius: 6,
  fontSize: 12.5,
  fontWeight: 500,
  marginBottom: 12,
};
