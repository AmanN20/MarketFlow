import { ReactNode, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Database, LogOut, ShieldCheck } from "lucide-react";
import { AuthUser, ROLE_PORTALS, UserRole } from "../types/auth";
import { clearAuthSession } from "../lib/authSession";

interface RoleLayoutProps {
  expectedRole: UserRole;
  title: string;
  subtitle: string;
  accentColor: string;
  children: (user: AuthUser) => ReactNode;
}

export default function RoleLayout({
  expectedRole,
  title,
  subtitle,
  accentColor,
  children,
}: RoleLayoutProps) {
  const navigate = useNavigate();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [mismatchRole, setMismatchRole] = useState<UserRole | null>(null);
  const [authWarning, setAuthWarning] = useState("");
  const [verificationAttempt, setVerificationAttempt] = useState(0);

  const portal = ROLE_PORTALS.find((p) => p.role === expectedRole)!;

  useEffect(() => {
    const token = sessionStorage.getItem("mf_token");
    if (!token) {
      navigate(`/login/${portal.slug}`);
      return;
    }

    const cachedUser = sessionStorage.getItem("mf_user");
    if (cachedUser) {
      try {
        const parsed = JSON.parse(cachedUser) as AuthUser;
        if (parsed.role === expectedRole) setUser(parsed);
      } catch {
        // The API response below remains the source of truth.
      }
    }

    const controller = new AbortController();
    const timeout = window.setTimeout(() => controller.abort(), 10000);
    let active = true;
    fetch("/api/v1/auth/me", {
      headers: { Authorization: `Bearer ${token}` },
      signal: controller.signal,
    })
      .then((res) => {
        if (!active) return null;
        if (res.status === 401) {
          clearAuthSession();
          navigate(`/login/${portal.slug}`);
          return null;
        }
        if (!res.ok) {
          setAuthWarning("The server could not verify your session. Your sign-in is saved; retry when the service is available.");
          return null;
        }
        return res.json();
      })
      .then((data: AuthUser | null) => {
        if (!active || !data) return;
        if (data.role !== expectedRole) {
          setMismatchRole(data.role);
        } else {
          setUser(data);
          sessionStorage.setItem("mf_user", JSON.stringify(data));
          localStorage.setItem("mf_user", JSON.stringify(data));
          setAuthWarning("");
        }
      })
      .catch(() => {
        if (active) setAuthWarning("The server is temporarily unavailable. Your sign-in is saved; retry when the service is available.");
      })
      .finally(() => window.clearTimeout(timeout));
    return () => { active = false; window.clearTimeout(timeout); controller.abort(); };
  }, [expectedRole, navigate, portal.slug, verificationAttempt]);

  function handleLogout() {
    clearAuthSession();
    navigate(`/login/${portal.slug}`);
  }

  if (mismatchRole) {
    const actualPortal = ROLE_PORTALS.find((p) => p.role === mismatchRole);
    return (
      <div style={{ minHeight: "100vh", background: "#F6F4E8", padding: 40 }}>
        <div
          style={{
            maxWidth: 540,
            margin: "60px auto",
            background: "#FFFFFF",
            border: "1px solid #DC9B9B",
            borderTop: "4px solid #DC9B9B",
            borderRadius: 8,
            padding: 28,
          }}
        >
          <h2 style={{ margin: "0 0 8px", fontSize: 18, color: "#0F172A" }}>Role Access Restricted</h2>
          <p style={{ margin: "0 0 20px", fontSize: 13.5, color: "#475569", lineHeight: 1.5 }}>
            You are currently signed in as <strong>{mismatchRole}</strong>, which does not have access to{" "}
            <code>/{portal.slug}</code> ({expectedRole}).
          </p>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            {actualPortal && (
              <Link
                to={`/${actualPortal.slug}`}
                style={{
                  padding: "9px 14px",
                  borderRadius: 6,
                  background: "#162623",
                  color: "#F6F4E8",
                  textDecoration: "none",
                  fontSize: 13,
                  fontWeight: 600,
                }}
              >
                Go to /{actualPortal.slug}
              </Link>
            )}
            <button
              type="button"
              onClick={handleLogout}
              style={{
                padding: "9px 14px",
                borderRadius: 6,
                background: "#E5EEE4",
                border: "1px solid #C0E1D2",
                color: "#0F172A",
                fontSize: 13,
                fontWeight: 600,
                cursor: "pointer",
              }}
            >
              Sign in as {expectedRole}
            </button>
          </div>
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <div style={{ minHeight: "100vh", background: "#F6F4E8", padding: 40, color: "#334155" }}>
        {authWarning ? <div role="alert"><p>{authWarning}</p><button type="button" onClick={() => { setAuthWarning(""); setVerificationAttempt(value => value + 1); }}>Retry</button> <button type="button" onClick={handleLogout}>Sign in again</button></div> : `Verifying ${expectedRole} session...`}
      </div>
    );
  }

  return (
    <div style={{ minHeight: "100vh", background: "#F6F4E8" }}>
      <header
        style={{
          background: "#162623",
          color: "#F6F4E8",
          padding: "14px 24px",
          borderBottom: `3px solid ${accentColor}`,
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
          <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
            <Database size={18} style={{ color: "#C0E1D2" }} />
            <div>
              <div style={{ fontWeight: 700, fontSize: 15 }}>MarketFlow — {title}</div>
              <div style={{ fontSize: 11.5, color: "#CBD5E1" }}>{subtitle}</div>
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <span style={{ fontSize: 12.5, color: "#CBD5E1" }}>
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

      <main style={{ maxWidth: 1120, margin: "0 auto", padding: "28px 24px" }}>
        {authWarning && <div role="status" style={{ marginBottom: 14, padding: "10px 12px", borderRadius: 6, background: "#FFF7ED", border: "1px solid #FDBA74", color: "#9A3412", fontSize: 13 }}>{authWarning} <button type="button" onClick={() => { setAuthWarning(""); setVerificationAttempt(value => value + 1); }}>Retry</button></div>}
        {children(user)}
      </main>
    </div>
  );
}
