import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import RoleAuthPage from "./components/RoleAuthPage";
import AdminPage from "./pages/AdminPage";
import AnalystPage from "./pages/AnalystPage";
import OperationsPage from "./pages/OperationsPage";
import ReadOnlyPage from "./pages/ReadOnlyPage";
import CampaignPage from "./pages/CampaignPage";
import { AuthUser, ROLE_PORTALS } from "./types/auth";
import { initializeAuthSession } from "./lib/authSession";

initializeAuthSession();

function WorkspaceRedirect() {
  try {
    const raw = sessionStorage.getItem("mf_user");
    if (raw) {
      const user = JSON.parse(raw) as AuthUser;
      const portal = ROLE_PORTALS.find((p) => p.role === user.role);
      if (portal) return <Navigate to={`/${portal.slug}`} replace />;
    }
  } catch {
    // ignore invalid JSON
  }
  return <Navigate to="/login/operations" replace />;
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Navigate to="/login/operations" replace />} />
        {ROLE_PORTALS.map((portal) => (
          <Route
            key={portal.slug}
            path={`/login/${portal.slug}`}
            element={<RoleAuthPage portal={portal} />}
          />
        ))}
        <Route path="/admin" element={<AdminPage />} />
        <Route path="/operations" element={<OperationsPage />} />
        <Route path="/analyst" element={<AnalystPage />} />
        <Route path="/readonly" element={<ReadOnlyPage />} />
        <Route path="/campaigns" element={<CampaignPage />} />
        <Route path="/workspace" element={<WorkspaceRedirect />} />
        <Route path="*" element={<Navigate to="/login/operations" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
