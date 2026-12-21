"use client";
import { useEffect, useState } from "react";

type State = "loading" | "ready" | "unavailable";
export default function Home() {
  const [state, setState] = useState<State>("loading");
  const [mode, setMode] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 5000);
    async function check() {
      try {
        const [health, system] = await Promise.all([fetch("/api/v1/health/ready", { signal: controller.signal }), fetch("/api/v1/system/mode", { signal: controller.signal })]);
        if (!health.ok || !system.ok) throw new Error("unavailable");
        const data: unknown = await system.json();
        if (!data || typeof data !== "object" || !("provider" in data) || data.provider !== "simulation" || !("delivery" in data) || data.delivery !== "mock_outbox_only") throw new Error("invalid mode");
        setMode("Simulation"); setState("ready");
      } catch { if (!controller.signal.aborted || document.visibilityState === "visible") setState("unavailable"); }
      finally { clearTimeout(timer); }
    }
    void check();
    return () => { clearTimeout(timer); controller.abort(); };
  }, []);
  return <div className="shell"><aside><strong>IntentLock</strong><nav aria-label="Navigation"><span>Overview</span><span>Cases · coming later</span><span>Reviews · coming later</span><span>Activity · coming later</span></nav></aside><main><header><span>Workspace</span><span>Mock outbox only</span></header><section><h1>System overview</h1><p>Review and dispatch workflows are not available yet.</p><div className="card" role="status" aria-live="polite"><h2>Backend connection</h2>{state === "loading" && <p>Checking connection…</p>}{state === "ready" && <p>Ready · {mode}</p>}{state === "unavailable" && <><p>Backend or database unavailable.</p><p>Start the API, check the PostgreSQL connection and run migrations, then reload this page.</p></>}</div></section></main></div>;
}
