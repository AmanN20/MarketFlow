import { FormEvent, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Check, Database, Lock, Shield, UserPlus } from "lucide-react";
import { AuthUser, PartnerOption, RolePortalConfig } from "../types/auth";

interface RoleAuthPageProps {
  portal: RolePortalConfig;
}

export default function RoleAuthPage({ portal }: RoleAuthPageProps) {
  const navigate = useNavigate();
  const [mode, setMode] = useState<"login" | "signup">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [partnerId, setPartnerId] = useState<string>("");
  const [partners, setPartners] = useState<PartnerOption[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const needsPartner = portal.role === "ANALYST" || portal.role === "READ_ONLY";

  useEffect(() => {
    setError(null);
    if (needsPartner) {
      fetch("/api/v1/auth/partners")
        .then((r) => (r.ok ? r.json() : []))
        .then((data: PartnerOption[]) => {
          setPartners(data);
          if (data.length > 0 && !partnerId) {
            setPartnerId(String(data[0].id));
          }
        })
        .catch(() => {});
    }
  }, [portal.role, needsPartner]);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);

    if (mode === "signup" && password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setLoading(true);

    try {
      const endpoint = mode === "login" ? "/api/v1/auth/login" : "/api/v1/auth/register";
      const body =
        mode === "login"
          ? { email, password, expected_role: portal.role }
          : {
              email,
              full_name: fullName,
              password,
              role: portal.role,
              partner_id: needsPartner && partnerId ? Number(partnerId) : null,
            };

      const res = await fetch(endpoint, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });

      const data = await res.json();
      if (!res.ok) {
        throw new Error(data.detail || "Authentication failed");
      }

      sessionStorage.setItem("mf_token", data.access_token);
      sessionStorage.setItem("mf_user", JSON.stringify(data.user as AuthUser));
      navigate(`/${portal.slug}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed");
    } finally {
      setLoading(false);
    }
  }

  function fillDemo() {
    setMode("login");
    setEmail(portal.demoEmail);
    setPassword("MarketFlow!2026");
    setError(null);
  }

  return (
    <div style={{ minHeight: "100vh", background: "#F6F4E8", display: "flex", flexDirection: "column" }}>
      {/* Enterprise Top Bar */}
      <header
        style={{
          background: "#FFFFFF",
          borderBottom: "1px solid #D5DDD6",
          padding: "12px 24px",
        }}
      >
        <div
          style={{
            maxWidth: 1120,
            margin: "0 auto",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <Database size={18} style={{ color: "#162623" }} />
            <span style={{ fontSize: 14, fontWeight: 700, color: "#0F172A", letterSpacing: "-0.01em" }}>
              MarketFlow <span style={{ fontWeight: 400, color: "#64748B" }}>Enterprise Data Platform</span>
            </span>
          </div>

          <span style={{ fontSize: 12, fontWeight: 600, color: "#475569" }}>
            {portal.title}
          </span>
        </div>
      </header>

      {/* Main Centered Split Console */}
      <main
        style={{
          flex: 1,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          padding: "32px 20px",
        }}
      >
        <div
          style={{
            width: "100%",
            maxWidth: 980,
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))",
            background: "#FFFFFF",
            border: "1px solid #D5DDD6",
            borderRadius: 10,
            boxShadow: "0 4px 20px rgba(15, 23, 42, 0.06)",
            overflow: "hidden",
          }}
        >
          {/* Left Panel: Dark Enterprise Governance Context */}
          <section
            style={{
              background: "#162623",
              color: "#F8FAFC",
              padding: "36px 32px",
              display: "flex",
              flexDirection: "column",
              justifyContent: "space-between",
              borderTop: `4px solid ${portal.accentColor}`,
            }}
          >
            <div>
              <div
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  background: "rgba(192, 225, 210, 0.14)",
                  color: "#C0E1D2",
                  border: "1px solid rgba(192, 225, 210, 0.35)",
                  padding: "4px 10px",
                  borderRadius: 4,
                  fontSize: 11,
                  fontWeight: 600,
                  letterSpacing: "0.04em",
                  textTransform: "uppercase",
                  marginBottom: 18,
                }}
              >
                <Shield size={12} /> RBAC Scope: {portal.role}
              </div>

              <h1 style={{ fontSize: 24, fontWeight: 700, margin: "0 0 10px", letterSpacing: "-0.02em" }}>
                {portal.title}
              </h1>
              <p style={{ margin: "0 0 28px", color: "#CBD5E1", fontSize: 13.5, lineHeight: 1.6 }}>
                {portal.subtitle}
              </p>

              <div style={{ borderTop: "1px solid rgba(229, 238, 228, 0.14)", paddingTop: 20 }}>
                <div
                  style={{
                    fontSize: 11,
                    fontWeight: 600,
                    textTransform: "uppercase",
                    letterSpacing: "0.06em",
                    color: "#94A3B8",
                    marginBottom: 14,
                  }}
                >
                  Authorized Permissions
                </div>
                <ul style={{ margin: 0, padding: 0, listStyle: "none", display: "grid", gap: 11 }}>
                  {portal.permissions.map((perm) => (
                    <li
                      key={perm}
                      style={{ display: "flex", alignItems: "flex-start", gap: 10, fontSize: 13, color: "#E2E8F0" }}
                    >
                      <Check size={14} style={{ color: "#C0E1D2", flexShrink: 0, marginTop: 3 }} />
                      <span style={{ lineHeight: 1.45 }}>{perm}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>

            <div
              style={{
                marginTop: 28,
                paddingTop: 16,
                borderTop: "1px solid rgba(229, 238, 228, 0.14)",
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                gap: 8,
                fontSize: 12,
                color: "#94A3B8",
              }}
            >
              <span>
                Test account: <code style={{ color: "#E5EEE4" }}>{portal.demoEmail}</code>
              </span>
              <button
                type="button"
                onClick={fillDemo}
                style={{
                  padding: "4px 10px",
                  borderRadius: 4,
                  border: "1px solid rgba(192, 225, 210, 0.45)",
                  background: "transparent",
                  color: "#C0E1D2",
                  fontSize: 11,
                  fontWeight: 600,
                  cursor: "pointer",
                }}
              >
                Auto-fill
              </button>
            </div>
          </section>

          {/* Right Panel: Clean Authentication Form */}
          <section style={{ padding: "36px 32px", background: "#FFFFFF" }}>
            <div style={{ marginBottom: 24 }}>
              <h2 style={{ fontSize: 18, fontWeight: 700, margin: "0 0 4px", color: "#0F172A" }}>
                {mode === "login" ? "Sign in to your workspace" : "Register new role account"}
              </h2>
              <p style={{ margin: 0, fontSize: 13, color: "#64748B" }}>
                Access is logged to the immutable audit trail.
              </p>
            </div>

            {/* Segmented Control */}
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 1fr",
                background: "#E5EEE4",
                padding: 3,
                borderRadius: 6,
                marginBottom: 22,
              }}
            >
              <button
                type="button"
                onClick={() => {
                  setMode("login");
                  setError(null);
                }}
                style={{
                  padding: "8px 12px",
                  borderRadius: 5,
                  border: "none",
                  fontSize: 13,
                  fontWeight: 600,
                  cursor: "pointer",
                  background: mode === "login" ? "#FFFFFF" : "transparent",
                  color: mode === "login" ? "#0F172A" : "#475569",
                  boxShadow: mode === "login" ? "0 1px 2px rgba(15,23,42,0.08)" : "none",
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: 6,
                }}
              >
                <Lock size={13} /> Sign In
              </button>
              <button
                type="button"
                onClick={() => {
                  setMode("signup");
                  setError(null);
                }}
                style={{
                  padding: "8px 12px",
                  borderRadius: 5,
                  border: "none",
                  fontSize: 13,
                  fontWeight: 600,
                  cursor: "pointer",
                  background: mode === "signup" ? "#FFFFFF" : "transparent",
                  color: mode === "signup" ? "#0F172A" : "#475569",
                  boxShadow: mode === "signup" ? "0 1px 2px rgba(15,23,42,0.08)" : "none",
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: 6,
                }}
              >
                <UserPlus size={13} /> Sign Up
              </button>
            </div>

            <form onSubmit={handleSubmit} style={{ display: "grid", gap: 15 }}>
              {mode === "signup" && (
                <div>
                  <label style={labelStyle}>Full Name</label>
                  <input
                    type="text"
                    required
                    value={fullName}
                    onChange={(e) => setFullName(e.target.value)}
                    placeholder="Priya Sharma"
                    style={inputStyle}
                  />
                </div>
              )}

              <div>
                <label style={labelStyle}>Work Email</label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder={portal.demoEmail}
                  style={inputStyle}
                />
              </div>

              <div>
                <label style={labelStyle}>Password</label>
                <input
                  type="password"
                  required
                  minLength={8}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Minimum 8 characters"
                  style={inputStyle}
                />
              </div>

              {mode === "signup" && (
                <div>
                  <label style={labelStyle}>Confirm Password</label>
                  <input
                    type="password"
                    required
                    minLength={8}
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder="Re-enter password"
                    style={inputStyle}
                  />
                </div>
              )}

              {mode === "signup" && needsPartner && (
                <div>
                  <label style={labelStyle}>Partner Scope (Data Isolation)</label>
                  <select
                    value={partnerId}
                    onChange={(e) => setPartnerId(e.target.value)}
                    required
                    style={inputStyle}
                  >
                    {partners.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.name} ({p.code})
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {error && (
                <div
                  role="alert"
                  style={{
                    background: "rgba(220, 155, 155, 0.22)",
                    border: "1px solid #DC9B9B",
                    color: "#7F1D1D",
                    padding: "9px 12px",
                    borderRadius: 6,
                    fontSize: 12.5,
                    fontWeight: 500,
                  }}
                >
                  {error}
                </div>
              )}

              <button
                type="submit"
                disabled={loading}
                style={{
                  marginTop: 6,
                  padding: "11px 16px",
                  borderRadius: 6,
                  border: "1px solid #162623",
                  background: "#162623",
                  color: "#F6F4E8",
                  fontSize: 13.5,
                  fontWeight: 600,
                  cursor: loading ? "wait" : "pointer",
                }}
              >
                {loading
                  ? "Authenticating..."
                  : mode === "login"
                  ? `Sign In — ${portal.role}`
                  : `Create ${portal.role} Account`}
              </button>
            </form>
          </section>
        </div>
      </main>
    </div>
  );
}

const labelStyle: React.CSSProperties = {
  display: "block",
  fontSize: 12,
  fontWeight: 600,
  color: "#334155",
  marginBottom: 5,
};

const inputStyle: React.CSSProperties = {
  width: "100%",
  boxSizing: "border-box",
  padding: "9px 11px",
  borderRadius: 6,
  border: "1px solid #CBD5E1",
  background: "#F6F4E8",
  color: "#0F172A",
  fontSize: 13.5,
};
