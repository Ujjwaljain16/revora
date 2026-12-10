import { useCallback, useEffect, useState } from "react";
import { CockpitPage } from "./pages/CockpitPage";
import { LandingPage } from "./pages/LandingPage";

function readRoute(): { pathname: string; threadId: string | null } {
  const pathname = window.location.pathname || "/";
  const params = new URLSearchParams(window.location.search);
  return {
    pathname,
    threadId: params.get("thread"),
  };
}

export function App() {
  const [route, setRoute] = useState(readRoute);

  useEffect(() => {
    function onPopState() {
      setRoute(readRoute());
    }
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const navigate = useCallback((to: string) => {
    const nextUrl = new URL(to, window.location.origin);
    if (nextUrl.pathname + nextUrl.search !== window.location.pathname + window.location.search) {
      window.history.pushState({}, "", nextUrl.pathname + nextUrl.search + nextUrl.hash);
    }
    setRoute(readRoute());
    if (!nextUrl.hash) {
      window.scrollTo({ top: 0, behavior: "auto" });
    }
  }, []);

  const isAppRoute = route.pathname === "/app" || route.pathname.startsWith("/app/");

  if (isAppRoute) {
    return <CockpitPage initialThreadId={route.threadId} onNavigate={navigate} />;
  }

  return <LandingPage onNavigate={navigate} />;
}

export default App;
