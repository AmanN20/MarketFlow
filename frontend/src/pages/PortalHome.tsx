import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Database, Shield } from "lucide-react";
import { ROLE_PORTALS } from "../types/auth";

interface HealthResponse {
  status: string;
  environment: string;
  services: { postgres: string; redis: string };
}

export default function PortalHome() {
  const [health, setHealth] = useState<HealthResponse | null>(null);

  useEffect(() => {
    fetch("/health")
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => setHealth(data))
      .catch(() => {});
  }, []);

  return (
    <div style={{ minHeight: "100vh", background: "#F6F4E8" }}>
      {/* Top Enterprise Header */}
      <header
        style={{
          background: "#162623",
          color: "#F6F4E8",
          padding: "16px 24px",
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
            <Database size={20} style={{ color: "#C0E1D2" }} />
            <div>
              <div style={{ fontSize: 16, fontWeight: 700, letterSpacing: "-0.01em" }}>
                MarketFlow Platform
              </div>
              <div style={{ fontSize: 12, color: "#CBD5E1" }}>
                Lakeshore Benefits Group — Direct Mail Data Hygiene &amp; Tolerance Control
              </div>
            </div>
          </div>

          {health && (
            <div
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 8,
                background: "rgba(192, 225, 210, 0.12)",
                border: "1px solid rgba(192, 225, 210, 0.4)",
                color: "#C0E1D2",
                borderRadius: 4,
                padding: "5px 12px",
                fontSize: 12,
                fontWeight: 600,
              }}
            >
              <span
                style={{
                  width: 7,
                  height: 7,
                  borderRadius: "50%",
                  background: health.status === "healthy" ? "#C0E1D2" : "#DC9B9B",
                }}
              />
              {health.status.toUpperCase()} • {health.environment.toUpperCase()}
            </div>
          )}
        </div>
      </header>

      {/* Main Content */}
      <main style={{ maxWidth: 1120, margin: "0 auto", padding: "36px 24px" }}>
        <div style={{ marginBottom: 24 }}>
          <h1 style={{ fontSize: 22, fontWeight: 700, margin: "0 0 6px", color: "#0F172A" }}>
            Select Access Portal
          </h1>
          <p style={{ margin: 0, fontSize: 13.5, color: "#475569" }}>
            Role-based access control enforces strict separation of duties across administration, pipeline operations, analysis, and audit.
          </p>
        </div>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(250px, 1fr))",
            gap: 16,
          }}
        >
          {ROLE_PORTALS.map((portal) => (
            <div
              key={portal.slug}
              style={{
                background: "#FFFFFF",
                border: "1px solid #D5DDD6",
                borderTop: `3px solid ${portal.accentColor}`,
                borderRadius: 8,
                padding: 22,
                boxShadow: "0 1px 3px rgba(15, 23, 42, 0.05)",
                display: "flex",
                flexDirection: "column",
                justifyContent: "space-between",
              }}
            >
              <div>
                <div
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 5,
                    background: portal.badgeBg,
                    color: "#1E293B",
                    border: "1px solid #D5DDD6",
                    padding: "3px 8px",
                    borderRadius: 4,
                    fontSize: 11,
                    fontWeight: 700,
                    letterSpacing: "0.03em",
                    marginBottom: 12,
                  }}
                >
                  <Shield size={11} /> {portal.role}
                </div>
                <h2 style={{ fontSize: 17, fontWeight: 700, margin: "0 0 8px", color: "#0F172A" }}>
                  {portal.title}
                </h2>
                <p style={{ fontSize: 13, color: "#475569", lineHeight: 1.5, margin: "0 0 16px" }}>
                  {portal.subtitle}
                </p>
              </div>

              <Link
                to={`/login/${portal.slug}`}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "9px 12px",
                  borderRadius: 6,
                  background: "#E5EEE4",
                  border: "1px solid #C0E1D2",
                  color: "#0F172A",
                  textDecoration: "none",
                  fontWeight: 600,
                  fontSize: 13,
                }}
              >
                <span>{portal.role === "ADMIN" || portal.role === "CAMPAIGN_CREATOR" ? "Sign In / Register" : "Sign In"}</span>
                <ArrowRight size={14} />
              </Link>
            </div>
          ))}
        </div>
      </main>
    </div>
  );
}
