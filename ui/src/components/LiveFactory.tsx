import { useState } from "react";
import { Loader2, Play } from "lucide-react";
import { api, type Health, type Pair } from "../api";
import { PairView } from "./TwinInspector";

type Result = Pair & { ok: boolean; error?: string; elapsed_ms?: number; llm_calls?: number; rejections: Record<string, unknown>[] };
const REALISM = ["clean", "phone_capture", "scan_print", "glare_jpeg", "enterprise_mix"];

export default function LiveFactory({ health }: { health: Health }) {
  const domains = Object.keys(health.domains);
  const [domain, setDomain] = useState(domains[0]);
  const [subtype, setSubtype] = useState(health.domains[domains[0]][0]);
  const [tier, setTier] = useState("medium");
  const [realism, setRealism] = useState("clean");
  const [seed, setSeed] = useState(42);
  const [busy, setBusy] = useState(false);
  const [res, setRes] = useState<Result | null>(null);
  const [err, setErr] = useState("");
  const [showLabels, setShowLabels] = useState(true);

  const run = async () => {
    setBusy(true);
    setErr("");
    try {
      setRes(await api.generate({ domain, subtype, tier, seed, realism }));
    } catch (e) {
      setErr(String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="card grid gap-3 p-4 sm:grid-cols-2 lg:grid-cols-6">
        <div>
          <label className="lbl" htmlFor="lf-domain">Domain</label>
          <select id="lf-domain" className="field" value={domain} onChange={(e) => { setDomain(e.target.value); setSubtype(health.domains[e.target.value][0]); }}>
            {domains.map((d) => <option key={d}>{d}</option>)}
          </select>
        </div>
        <div>
          <label className="lbl" htmlFor="lf-sub">Subtype</label>
          <select id="lf-sub" className="field" value={subtype} onChange={(e) => setSubtype(e.target.value)}>
            {health.domains[domain].map((s) => <option key={s}>{s}</option>)}
          </select>
        </div>
        <div>
          <label className="lbl" htmlFor="lf-tier">Difficulty</label>
          <select id="lf-tier" className="field" value={tier} onChange={(e) => setTier(e.target.value)}>
            {health.tiers.map((t) => <option key={t}>{t}</option>)}
          </select>
        </div>
        <div>
          <label className="lbl" htmlFor="lf-real">Photometric realism</label>
          <select id="lf-real" className="field" value={realism} onChange={(e) => setRealism(e.target.value)}>
            {REALISM.map((t) => <option key={t}>{t}</option>)}
          </select>
        </div>
        <div>
          <label className="lbl" htmlFor="lf-seed">Seed</label>
          <input id="lf-seed" className="field font-mono" type="number" min={0} value={seed} onChange={(e) => setSeed(Number(e.target.value) || 0)} />
        </div>
        <div className="flex items-end">
          <button className="btn w-full justify-center" onClick={run} disabled={busy}>
            {busy ? <Loader2 className="h-4 w-4 animate-spin" /> : <Play className="h-4 w-4" />} Compile twins
          </button>
        </div>
      </div>
      {err && <p className="card p-3 text-sm text-rose-600">{err}</p>}
      {res && !res.ok && (
        <div className="card p-4 text-sm">
          <b className="text-rose-600">The pixel auditor refused every attempt for this seed.</b> {res.error}
          <pre className="mt-2 max-h-60 overflow-auto font-mono text-xs">{JSON.stringify(res.rejections, null, 1)}</pre>
        </div>
      )}
      {res?.ok && (
        <div className="card space-y-3 p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
            <span>
              Compiled in <b>{res.elapsed_ms} ms</b> with <b>{res.llm_calls} LLM calls</b> · same seed → same bytes ·{" "}
              {res.rejections.filter((r) => r.stage === "audit").length} auditor rejections before acceptance
            </span>
            <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} /> label boxes</label>
          </div>
          <PairView pair={res} showLabels={showLabels} />
          {res.rejections.length > 0 && (
            <details className="text-xs">
              <summary className="cursor-pointer font-medium">Rejection log ({res.rejections.length})</summary>
              <pre className="mt-1 max-h-48 overflow-auto font-mono">{res.rejections.map((r) => `${r.stage} #${r.attempt ?? r.try}: ${(r.reasons as string[]).join(", ")} - ${r.detail}`).join("\n")}</pre>
            </details>
          )}
          <details className="text-xs">
            <summary className="cursor-pointer font-medium">Exact homography H shared by both twins</summary>
            <pre className="mt-1 font-mono">{JSON.stringify(res.tasks[0].homography)}</pre>
          </details>
        </div>
      )}
      {!res && !err && <p className="muted text-sm">Pick a scene family and compile: the factory samples a symbolic scene, applies one semantic edit, renders both twins, audits the pixels and seals the receipts.</p>}
    </div>
  );
}
