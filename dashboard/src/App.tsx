import { useEffect, useState } from "react";
import { getConfig, type AppConfig } from "./api";
import Dashboard from "./components/Dashboard";
import Playground from "./components/Playground";

type Tab = "dashboard" | "playground";

export default function App() {
  const [tab, setTab] = useState<Tab>(
    window.location.hash === "#playground" ? "playground" : "dashboard",
  );
  const [config, setConfig] = useState<AppConfig | null>(null);
  useEffect(() => {
    getConfig()
      .then(setConfig)
      .catch(() => setConfig(null));
  }, []);
  const choose = (t: Tab) => {
    setTab(t);
    window.history.replaceState(null, "", `#${t}`);
  };
  return (
    <div className="app">
      <header className="top">
        <h1>SHOJI</h1>
        <p>Privacy firewall for LLM apps: personal data is replaced before it leaves.</p>
        <nav className="tabs" role="tablist" aria-label="Views">
          {(["dashboard", "playground"] as const).map((t) => (
            <button key={t} role="tab" aria-selected={tab === t} onClick={() => choose(t)}>
              {t === "dashboard" ? "Dashboard" : "Playground"}
            </button>
          ))}
        </nav>
      </header>
      {config?.demo && (
        <p className="demo-banner" role="note">
          Public demo. Never paste real personal data: text is processed on a shared server.
          Only the built-in synthetic samples can be sent to the LLM.
          {!config.ml && (
            <>
              {" "}
              This hosted copy runs the rules only: names and organisations need the NER model,
              which is in the full Docker image you can run locally.
            </>
          )}
        </p>
      )}
      <main>
        {tab === "dashboard" ? <Dashboard /> : <Playground demo={config?.demo ?? false} />}
      </main>
    </div>
  );
}
