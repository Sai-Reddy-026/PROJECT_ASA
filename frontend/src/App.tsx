import { useEffect, useState } from "react";
import {
  BrowserRouter,
  Route,
  Routes,
  Navigate,
  Outlet,
  useLocation,
} from "react-router-dom";
import Access from "./pages/Access";
import Projects from "./pages/Projects";
import Shell from "./layouts/Shell";
import { Working } from "./components/UI";
import { Overview, Monitor } from "./pages/Monitoring";
import CodeSecurity from "./pages/CodeSecurity";
import Assistant from "./pages/Assistant";
import { History, Terminal } from "./pages/Operations";
import Settings from "./pages/Settings";
import type { User } from "./types";
import { api } from "./services/api";

function Private({ workspace = false }: { workspace?: boolean }) {
  const [user, U] = useState<User | null | undefined>(undefined);
  useEffect(() => {
    let alive = true;
    const load = () =>
      api<User>("/me")
        .then((v) => {
          if (alive) U(v);
        })
        .catch(() => {
          if (alive) U(null);
        });
    load();
    window.addEventListener("asa-profile", load);
    return () => {
      alive = false;
      window.removeEventListener("asa-profile", load);
    };
  }, []);
  if (user === undefined) return <Working />;
  if (!user) return <Navigate replace to="/auth/login" />;
  return workspace ? <Shell user={user} /> : <Outlet />;
}

function AccessPage() {
  const l = useLocation();
  return <Access key={l.pathname} />;
}

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/auth" element={<Navigate replace to="/auth/login" />} />
        <Route path="/auth/:mode" element={<AccessPage />} />
        <Route element={<Private />}>
          <Route path="/projects" element={<Projects />} />
        </Route>
        <Route path="/p/:id" element={<Private workspace />}>
          <Route index element={<Navigate to="overview" replace />} />
          <Route path="overview" element={<Overview />} />
          <Route path="code" element={<CodeSecurity />} />
          <Route path="monitor" element={<Monitor key="events" />} />
          <Route path="map" element={<Monitor key="map" mapOnly />} />
          <Route path="assistant" element={<Assistant />} />
          <Route path="terminal" element={<Terminal />} />
          <Route path="history" element={<History />} />
          <Route path="settings" element={<Settings />} />
        </Route>
        <Route path="*" element={<Navigate to="/projects" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
