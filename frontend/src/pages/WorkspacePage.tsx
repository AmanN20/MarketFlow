import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Check, Database, LogOut, ShieldCheck } from "lucide-react";
import { AuthUser, ROLE_PORTALS } from "../types/auth";
import { clearAuthSession } from "../lib/authSession";

export default function WorkspacePage() {
  const navigate = useNavigate();
  const [user, setUser] = useState<AuthUser | null>(null);

  useEffect(() => {
    const token = sessionStorage.getItem("mf_token");
    if (!token) {
      navigate("/");
      return;
    }
    fetch("/api/v1/auth/me", {
      headers: { Authorization: `Bearer ${token}` },
    })
      .then((res) => {
        if (res.status === 401) {
          clearAuthSession();
          navigate("/");
          return null;
        }
        if (!res.ok) throw new Error("Session verification is temporarily unavailable");
        return res.json();
      })
      .then((data: AuthUser | null) => { if (data) setUser(data); })
      .catch(() => {
        // Preserve the token through transient service failures.
      });
  }, [navigate]);

  function handleLogout() {
    clearAuthSession();
    navigate("/");
  }

  if (!user) {
    return (
      <div style={{ minHeight: "100vh", background: "#F6F4E8", padding: 40, color: "#334155" }}>
        Loading workspace...
      </div>
    );
  }

  const portal = ROLE_PORTALS.find((p) => p.role === user.role);

  return (
    <div style={{ minHeight: "100vh", background: "#F6F4E8" }}>
      <header
        style={{
          background: "#162623",
          color: "#F6F4E8",
          padding: "14px 24px",
          borderBottom: "3px solid #C0E1D2",
        }}
      >
        <div
          style={{
            maxWidth: 1120,
            margin: "0 auto",
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <Database size={18} style={{ color: "#C0E1D2" }} />
            <span style={{ fontWeight: 700, fontSize: 15 }}>MarketFlow Workspace</span>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <span style={{ fontSize: 13, color: "#CBD5E1" }}>
              {user.full_name} ({user.email})
            </span>
            <span
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 5,
                background: "rgba(192, 225, 210, 0.15)",
                border: "1px solid rgba(192, 225, 210, 0.4)",
                color: "#C0E1D2",
                borderRadius: 4,
                padding: "4px 10px",
                fontSize: 11.5,
                fontWeight: 600,
              }}
            >
              <ShieldCheck size={13} /> {user.role}
              {user.partner_id ? ` • Partner #${user.partner_id}` : " • Global"}
            </span>
            <button
              type="button"
              onClick={handleLogout}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 5,
                padding: "6px 12px",
                borderRadius: 4,
                border: "1px solid #DC9B9B",
                background: "transparent",
                color: "#DC9B9B",
                fontSize: 12,
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              <LogOut size={13} /> Sign Out
            </button>
          </div>
        </div>
      </header>

      <main style={{ maxWidth: 1120, margin: "0 auto", padding: "32px 24px" }}>
        <section
          style={{
            background: "#FFFFFF",
            border: "1px solid #D5DDD6",
            borderTop: `3px solid ${portal?.accentColor || "#C0E1D2"}`,
            borderRadius: 8,
            padding: 24,
            boxShadow: "0 1px 3px rgba(15, 23, 42, 0.05)",
          }}
        >
          <h2 style={{ fontSize: 17, fontWeight: 700, margin: "0 0 14px", color: "#0F172A" }}>
            Authorized Scope — {portal?.title || user.role}
          </h2>
          <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "grid", gap: 10 }}>
            {(portal?.permissions || []).map((perm) => (
              <li key={perm} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13.5, color: "#334155" }}>
                <Check size={14} style={{ color: "#162623" }} />
                <span>{perm}</span>
              </li>
            ))}
          </ul>
        </section>
      </main>
    </div>
  );
}
