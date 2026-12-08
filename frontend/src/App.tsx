import { useEffect, useState } from "react";

interface HealthResponse {
  status: string;
  environment: string;
  services: {
    postgres: string;
    redis: string;
  };
}

export default function App() {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/health")
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json();
      })
      .then((data: HealthResponse) => setHealth(data))
      .catch((err: Error) => setError(err.message));
  }, []);

  return (
    <main style={{ maxWidth: 880, margin: "48px auto", padding: "0 24px" }}>
      <h1 style={{ fontSize: 32, marginBottom: 8 }}>MarketFlow Platform</h1>
      <p style={{ color: "#94a3b8", marginBottom: 32 }}>
        LBG Direct Mail Data Hygiene, Postal Processing &amp; Tolerance Control
      </p>

      <section
        style={{
          background: "#1e293b",
          border: "1px solid #334155",
          borderRadius: 12,
          padding: 24,
        }}
      >
        <h2 style={{ fontSize: 18, marginTop: 0 }}>Platform Health</h2>
        {error && <p style={{ color: "#f87171" }}>API unreachable: {error}</p>}
        {!health && !error && <p style={{ color: "#94a3b8" }}>Checking backend services...</p>}
        {health && (
          <ul style={{ listStyle: "none", padding: 0, lineHeight: 1.9 }}>
            <li>
              Overall Status:{" "}
              <strong style={{ color: health.status === "healthy" ? "#4ade80" : "#fbbf24" }}>
                {health.status.toUpperCase()}
              </strong>
            </li>
            <li>Environment: {health.environment}</li>
            <li>PostgreSQL: {health.services.postgres}</li>
            <li>Redis (Celery Broker): {health.services.redis}</li>
          </ul>
        )}
      </section>
    </main>
  );
}
