import { useCallback, useEffect, useState } from "react";
import { Boxes, Factory, GitCompareArrows, Trophy, UserCheck } from "lucide-react";
import { api, type Health, type PairRow, type Results } from "./api";
import ArenaLeaderboard from "./components/ArenaLeaderboard";
import HumanQuizMode from "./components/HumanQuizMode";
import LiveFactory from "./components/LiveFactory";
import RlvrExportPanel from "./components/RlvrExportPanel";
import TwinInspector from "./components/TwinInspector";

const TABS = [
  { id: "arena", label: "Arena & Failure Cliffs", icon: Trophy },
  { id: "twins", label: "Twin Inspector", icon: GitCompareArrows },
  { id: "factory", label: "Live Task Factory", icon: Factory },
  { id: "human", label: "Human Calibration", icon: UserCheck },
  { id: "rlvr", label: "RLVR Export", icon: Boxes },
] as const;
type TabId = (typeof TABS)[number]["id"];

export default function App() {
  const [tab, setTab] = useState<TabId>("arena");
  const [health, setHealth] = useState<Health | null>(null);
  const [results, setResults] = useState<Results | null>(null);
  const [rows, setRows] = useState<PairRow[]>([]);
  const [err, setErr] = useState("");

  const load = useCallback(() => {
    Promise.all([api.health(), api.results(), api.pairs()])
      .then(([h, r, p]) => { setHealth(h); setResults(r); setRows(p); setErr(""); })
      .catch((e) => setErr(String(e)));
  }, []);
  useEffect(load, [load]);

  return (
    <div className="min-h-screen">
      <header className="border-b border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <div className="mx-auto flex max-w-[1500px] flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div>
            <h1 className="text-lg font-bold tracking-tight">VeriSight <span className="font-normal text-slate-500">Diagnostic Studio</span></h1>
            <p className="muted text-xs">Scene-graph-to-pixel counterfactual task factory · zero-LLM ground truth · point-grounded verification</p>
          </div>
          {health && (
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              <span className={`chip font-semibold ${health.mode === "live" ? "!border-emerald-500 !text-emerald-600" : "!border-indigo-400 !text-indigo-500"}`}>{health.mode}</span>
              <span className="chip">bundle: {health.bundle}</span>
              <span className="chip">{health.n_pairs} pairs</span>
              <span className="chip">{health.models.length} models cached</span>
              <span className="chip">prompt {health.prompt_version}</span>
            </div>
          )}
        </div>
        <nav className="mx-auto flex max-w-[1500px] gap-1 overflow-x-auto px-4" aria-label="Sections">
          {TABS.map(({ id, label, icon: Icon }) => (
            <button key={id} onClick={() => setTab(id)} aria-current={tab === id}
              className={`flex shrink-0 items-center gap-2 border-b-2 px-3 py-2.5 text-sm font-medium ${tab === id ? "border-indigo-600 text-indigo-600 dark:text-indigo-400" : "border-transparent text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-100"}`}>
              <Icon className="h-4 w-4" /> {label}
            </button>
          ))}
        </nav>
      </header>
      <main className="mx-auto max-w-[1500px] px-4 py-5">
        {err && (
          <div className="card mb-4 p-4 text-sm">
            <b className="text-rose-600">Could not reach the VeriSight API.</b> Start it with <code className="font-mono">uvicorn verisight.api.server:app --port 8000</code>.
            <div className="muted mt-1 font-mono text-xs">{err}</div>
            <button className="btn-ghost mt-2" onClick={load}>Retry</button>
          </div>
        )}
        {health && results && (
          <>
            {tab === "arena" && <ArenaLeaderboard results={results} />}
            {tab === "twins" && <TwinInspector rows={rows} models={health.models} />}
            {tab === "factory" && <LiveFactory health={health} />}
            {tab === "human" && <HumanQuizMode results={results} onLogged={load} />}
            {tab === "rlvr" && <RlvrExportPanel />}
          </>
        )}
        {!health && !err && <p className="muted text-sm">Loading bundle…</p>}
      </main>
    </div>
  );
}
