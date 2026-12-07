import { useEffect, useState } from "react";
import { fetchMe, logout } from "./api.js";
import MapView from "./components/MapView.jsx";
import ModConsole from "./components/ModConsole.jsx";
import Rules from "./components/Rules.jsx";

export default function App() {
  const [user, setUser] = useState(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [route, setRoute] = useState(() => window.location.hash);

  useEffect(() => {
    fetchMe()
      .then((data) => {
        if (data) setUser(data);
      })
      .catch(() => {})
      .finally(() => setAuthChecked(true));
  }, []);

  useEffect(() => {
    const onHash = () => setRoute(window.location.hash);
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  const handleLogout = async () => {
    try {
      await logout();
    } finally {
      setUser(null);
    }
  };

  const handleAuth = () => {
    fetchMe()
      .then((data) => {
        if (data) setUser(data);
      })
      .catch(() => {});
  };

  if (route.startsWith("#/rules")) {
    return <Rules />;
  }

  if (route.startsWith("#/mod")) {
    return <ModConsole user={user} authChecked={authChecked} />;
  }

  return (
    <MapView user={user} onAuth={handleAuth} onLogout={handleLogout} />
  );
}
