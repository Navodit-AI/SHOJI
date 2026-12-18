import { useState } from "react";
import Dashboard from "./components/Dashboard";
import Playground from "./components/Playground";

type Tab = "dashboard" | "playground";

export default function App() {
  const [tab, setTab] = useState<Tab>(
    window.location.hash === "#playground" ? "playground" : "dashboard",
  );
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
      <main>{tab === "dashboard" ? <Dashboard /> : <Playground />}</main>
    </div>
  );
}
