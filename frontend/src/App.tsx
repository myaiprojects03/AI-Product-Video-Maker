import { useEffect, type ReactNode } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./auth";
import Landing from "./pages/Landing";
import { LogIn, SignUp } from "./pages/AuthPages";
import Studio from "./pages/Studio";

function Splash() {
  return (
    <div className="splash" role="status" aria-live="polite">
      <span className="spinner" aria-hidden="true" /> Loading…
    </div>
  );
}

/** Pages that need a log-in. Anyone else is sent to log in and brought back afterwards. */
function RequireUser({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const here = useLocation();
  if (user === undefined) return <Splash />;
  if (user === null) return <Navigate to="/login" replace state={{ from: here.pathname }} />;
  return <>{children}</>;
}

/** Log-in and sign-up pages. Someone already logged in goes straight to the app. */
function GuestOnly({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  if (user === undefined) return <Splash />;
  if (user) return <Navigate to="/app" replace />;
  return <>{children}</>;
}

function ScrollToTop() {
  const { pathname } = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);
  return null;
}

export default function App() {
  return (
    <>
      <ScrollToTop />
      <Routes>
        <Route path="/" element={<Landing />} />
        <Route path="/login" element={<GuestOnly><LogIn /></GuestOnly>} />
        <Route path="/signup" element={<GuestOnly><SignUp /></GuestOnly>} />
        <Route path="/app" element={<RequireUser><Studio /></RequireUser>} />
        <Route path="/app/:projectId" element={<RequireUser><Studio /></RequireUser>} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  );
}
