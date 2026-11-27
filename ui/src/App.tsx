import { NavLink, Route, Routes, Navigate } from "react-router-dom";
import { useAuth } from "./auth/AuthContext";
import LoginPage from "./pages/LoginPage";
import DashboardPage from "./pages/DashboardPage";
import DocumentsPage from "./pages/DocumentsPage";
import LibraryPage from "./pages/LibraryPage";
import ProjectsPage from "./pages/ProjectsPage";
import ProjectDetailPage from "./pages/ProjectDetailPage";
import QueryPage from "./pages/QueryPage";
import SearchPage from "./pages/SearchPage";
import AuditPage from "./pages/AuditPage";
import KnowledgePage from "./pages/KnowledgePage";

const NAV = [
  ["/", "Dashboard"],
  ["/projects", "Projects"],
  ["/documents", "Documents"],
  ["/library", "Answer Library"],
  ["/knowledge", "Knowledge"],
  ["/query", "Ask / Review"],
  ["/search", "Search"],
  ["/audit", "Audit"],
] as const;

export default function App() {
  const { apiKey, logout } = useAuth();
  if (!apiKey) return <LoginPage />;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">RFPilot<span>RFP / RFI RESPONSE</span></div>
        <nav>
          {NAV.map(([to, label]) => (
            <NavLink key={to} to={to} end={to === "/"}>{label}</NavLink>
          ))}
        </nav>
        <button className="ghost signout" onClick={logout}>Sign out</button>
      </aside>
      <main className="content">
        <Routes>
          <Route path="/" element={<DashboardPage />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/projects/:id" element={<ProjectDetailPage />} />
          <Route path="/documents" element={<DocumentsPage />} />
          <Route path="/library" element={<LibraryPage />} />
          <Route path="/knowledge" element={<KnowledgePage />} />
          <Route path="/knowledge/lineage/:kind/:id" element={<KnowledgePage />} />
          <Route path="/query" element={<QueryPage />} />
          <Route path="/search" element={<SearchPage />} />
          <Route path="/audit" element={<AuditPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </main>
    </div>
  );
}
