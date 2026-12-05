import { useState } from "react";
import { AlertTriangle, ShieldCheck } from "lucide-react";
import { ci, pct, shortModel, type CliffRow, type Rate, type Results } from "../api";

const METRICS = ["AA", "GA", "JGA", "CPC", "PFR"] as const;
const HELP: Record<string, string> = {
  AA: "Answer accuracy",
  GA: "Evidence point inside the target polygon",
  JGA: "Answer correct AND grounded",
  CPC: "Both counterfactual twins solved (pairs)",
  PFR: "Right on I, repeats I's answer on I' (pairs)",
};

function Bar({ r, bad }: { r?: Rate; bad?: boolean }) {
  if (!r || r.rate === null) return <span className="muted">–</span>;
  return (
    <div className="flex items-center gap-2">
      <div className="relative h-2 w-24 rounded bg-slate-200 dark:bg-slate-800">
        <div className={`absolute inset-y-0 left-0 rounded ${bad ? "bg-rose-500" : "bg-indigo-500"}`} style={{ width: `${r.rate * 100}%` }} />
        <div
          className="absolute top-1/2 h-[3px] -translate-y-1/2 bg-slate-900/60 dark:bg-white/70"
          style={{ left: `${r.ci95[0] * 100}%`, width: `${Math.max(1, (r.ci95[1] - r.ci95[0]) * 100)}%` }}
          title={`95% CI ${ci(r)}`}
        />
      </div>
      <span className="font-mono text-xs tabular-nums">{pct(r)}</span>
      <span className="muted font-mono text-[11px]">[{ci(r)}]</span>
    </div>
  );
}

function CliffChart({ curve }: { curve: CliffRow[] }) {
  const rows = curve.filter((r) => r.JGA && r.JGA.rate !== null);
  if (rows.length < 2) return <p className="muted text-sm">Not enough evaluated levels to draw a curve.</p>;
  const W = 420, H = 150, L = 34, B = 24;
  const x = (i: number) => L + (i * (W - L - 10)) / (rows.length - 1);
  const y = (v: number) => 8 + (1 - v) * (H - B - 8);
  const line = rows.map((r, i) => `${x(i)},${y(r.JGA!.rate!)}`).join(" ");
  const band = rows.map((r, i) => `${x(i)},${y(r.JGA!.ci95[1])}`).concat(rows.map((r, i) => `${x(i)},${y(r.JGA!.ci95[0])}`).reverse()).join(" ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full max-w-md" role="img" aria-label="JGA by difficulty level">
      {[0, 0.5, 1].map((v) => (
        <g key={v}>
          <line x1={L} x2={W - 10} y1={y(v)} y2={y(v)} className="stroke-slate-200 dark:stroke-slate-800" />
          <text x={L - 6} y={y(v) + 4} textAnchor="end" className="fill-slate-500 text-[10px]">{v * 100}%</text>
        </g>
      ))}
      <polygon points={band} className="fill-indigo-500/15" />
      <polyline points={line} fill="none" className="stroke-indigo-500" strokeWidth={2} />
      {rows.map((r, i) => (
        <g key={r.level}>
          <circle cx={x(i)} cy={y(r.JGA!.rate!)} r={3.5} className="fill-indigo-500" />
          <text x={x(i)} y={H - 6} textAnchor="middle" className="fill-slate-500 text-[10px]">{r.level}</text>
        </g>
      ))}
    </svg>
  );
}

export default function ArenaLeaderboard({ results }: { results: Results }) {
  const [by, setBy] = useState<"domain" | "tier" | "realism" | "subtype">("domain");
  const models = Object.keys(results.models).sort((a, b) => (results.models[b].scopes.overall?.JGA.rate ?? 0) - (results.models[a].scopes.overall?.JGA.rate ?? 0));
  const ds = results.dataset;
  const cov = results.diversity.coverage;
  const ph = results.diversity.perceptual_dhash64;
  const scopes = Array.from(new Set(models.flatMap((m) => Object.keys(results.models[m].scopes).filter((k) => k.startsWith(by + ":"))))).sort();
  const stats: [string, string, string][] = [
    ["Twin pairs", String(ds.n_pairs), `${ds.n_tasks} audited images`],
    ["Coverage", `${cov.subtypes} subtypes`, `${cov.domains} domains · ${cov.tiers} tiers · ${cov.realism_presets} realism presets`],
    ["Auditor rejections", String(ds.audit_rejections), "renders refused and resampled"],
    ["dHash dispersion", `${ph.stranger_hamming?.mean ?? "–"} bits`, `twins differ by ${ph.twin_hamming?.mean ?? "–"} bits`],
  ];
  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {stats.map(([k, v, s]) => (
          <div key={k} className="card p-4">
            <div className="lbl">{k}</div>
            <div className="text-2xl font-semibold tabular-nums">{v}</div>
            <div className="muted text-xs">{s}</div>
          </div>
        ))}
      </div>
      <div className="card flex items-start gap-3 p-4 text-sm">
        <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-emerald-600" />
        <p>
          <b>Static blind bound {results.static_blind.ok ? "holds" : "is violated"}</b> for all {results.static_blind.n_pairs} pairs: twins share one
          prompt and differ in answer, so a policy that ignores the image scores CPC = 0 and AA ≤ 50%. Ground truth and grading use zero LLM calls.
          <span className="muted"> Merkle root {ds.merkle_root.slice(0, 16)}…</span>
        </p>
      </div>

      <section className="card overflow-hidden">
        <header className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <h2 className="font-semibold">Model arena</h2>
          <span className="muted text-xs">95% Wilson intervals · recomputed from cached raw responses</span>
        </header>
        {models.length === 0 ? (
          <div className="flex items-start gap-3 p-4 text-sm">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-500" />
            <p>
              No real model responses are cached for this bundle yet, so there is nothing to rank. Add a free-tier key to <code>.env</code> and run{" "}
              <code className="font-mono">verisight benchmark --input data/golden_bundle --models &lt;id&gt;</code>. Numbers are never simulated.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr>
                  <th className="th">Model</th>
                  <th className="th">Tasks</th>
                  {METRICS.map((m) => <th key={m} className="th" title={HELP[m]}>{m}</th>)}
                  <th className="th">Ungrounded</th>
                </tr>
              </thead>
              <tbody>
                {models.map((m) => {
                  const o = results.models[m].scopes.overall;
                  return (
                    <tr key={m}>
                      <td className="td font-medium" title={m}>{shortModel(m)}</td>
                      <td className="td font-mono text-xs">{o.n_tasks}{results.models[m].pairs_missing ? ` (+${results.models[m].pairs_missing} pairs pending)` : ""}</td>
                      {METRICS.map((k) => <td key={k} className="td"><Bar r={o[k]} bad={k === "PFR"} /></td>)}
                      <td className="td"><Bar r={o.ungrounded_guess} bad /></td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="muted px-4 py-2 text-xs">{METRICS.map((m) => `${m}: ${HELP[m]}`).join(" · ")}</p>
          </div>
        )}
      </section>

      {models.length > 0 && (
        <section className="card overflow-hidden">
          <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-3 dark:border-slate-800">
            <h2 className="font-semibold">JGA breakdown</h2>
            <div className="flex gap-1">
              {(["domain", "tier", "realism", "subtype"] as const).map((k) => (
                <button key={k} onClick={() => setBy(k)} className={`rounded px-2.5 py-1 text-xs font-medium ${by === k ? "bg-indigo-600 text-white" : "hover:bg-slate-100 dark:hover:bg-slate-800"}`}>
                  {k}
                </button>
              ))}
            </div>
          </header>
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead>
                <tr><th className="th">Model</th>{scopes.map((s) => <th key={s} className="th">{s.split(":")[1]}</th>)}</tr>
              </thead>
              <tbody>
                {models.map((m) => (
                  <tr key={m}>
                    <td className="td font-medium">{shortModel(m)}</td>
                    {scopes.map((s) => {
                      const r = results.models[m].scopes[s]?.JGA;
                      const v = r?.rate ?? null;
                      return (
                        <td key={s} className="td font-mono text-xs" title={r ? `n=${r.n}, CI ${ci(r)}` : ""}
                          style={v === null ? {} : { background: `rgba(99,102,241,${0.08 + v * 0.5})` }}>
                          {pct(r)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="card p-4">
          <h2 className="mb-2 font-semibold">Failure cliffs</h2>
          {results.cliffs.length === 0 ? (
            <p className="muted text-sm">No sweep evaluated yet (<code className="font-mono">verisight seek-cliffs --knob edge_crossings --model &lt;id&gt;</code>).</p>
          ) : (
            results.cliffs.map((c) => (
              <div key={c.knob + c.model} className="mb-4">
                <div className="mb-1 text-sm">
                  <b>{c.knob}</b> · {shortModel(c.model)} · cliff at <b>{c.cliff_level ?? "none detected"}</b>
                </div>
                <CliffChart curve={c.curve} />
              </div>
            ))
          )}
        </section>
        <section className="card space-y-3 p-4 text-sm">
          <h2 className="font-semibold">Remediation, blind gate, human baseline</h2>
          {results.remediation.length === 0 ? <p className="muted">Crop-on-zoom not run yet.</p> : results.remediation.map((r) => (
            <p key={r.model + r.mode}>
              <b>Crop-on-zoom</b> ({r.mode}) · {shortModel(r.model)}: JGA {pct(r.turn1_JGA)} → {pct(r.turn2_JGA)} on {r.n} tasks (Δ {(r.delta_zoom_JGA * 100).toFixed(1)} pts, {r.recovered} recovered, {r.regressed} regressed)
            </p>
          ))}
          {!results.blind_gate ? <p className="muted">Empirical blind gate not run yet.</p> : results.blind_gate.map((b) => (
            <p key={b.model + b.mode}>
              <b>Blind gate</b> · {shortModel(b.model)} on a {b.mode} image: {(b.blind_aa * 100).toFixed(1)}% vs chance ceiling {(b.chance_ceiling * 100).toFixed(1)}% (n={b.n}) → {b.passed ? "pass" : "LEAK"}
            </p>
          ))}
          {!results.human_baseline?.sessions?.length ? <p className="muted">No human quiz session logged yet.</p> : results.human_baseline.sessions.map((s, i) => (
            <p key={i}><b>Human</b> · {s.participant}: JGA {(s.jga * 100).toFixed(1)}% (AA {(s.aa * 100).toFixed(1)}%, GA {(s.ga * 100).toFixed(1)}%) on {s.n} tasks</p>
          ))}
          {results.significance.length > 0 && (
            <div>
              <div className="lbl mt-2">Exact McNemar on per-task JGA</div>
              {results.significance.map((s) => (
                <div key={s.a + s.b} className="font-mono text-xs">{shortModel(s.a)} vs {shortModel(s.b)}: {s.a_only}/{s.b_only} discordant, p = {s.mcnemar_p}</div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
