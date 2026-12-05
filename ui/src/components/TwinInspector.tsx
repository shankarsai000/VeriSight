import { useEffect, useMemo, useState } from "react";
import { api, shortModel, type Pair, type PairRow, type Task } from "../api";
import { Flag, Overlay, type Marker } from "./Overlay";

export function TaskCard({ task, model, showLabels }: { task: Task; model?: string; showLabels: boolean }) {
  const q = task.question;
  const resp = task.responses.find((r) => r.model === model);
  const markers: Marker[] = [];
  if (resp?.verdict.evidence_point) {
    const [x, y] = resp.verdict.evidence_point;
    if (x >= 0 && x <= 1000 && y >= 0 && y <= 1000) markers.push({ x, y, color: resp.verdict.ga_strict ? "#059669" : "#e11d48", label: `[${Math.round(x)}, ${Math.round(y)}]` });
  }
  const m = task.audit_receipt.measurements as Record<string, number | null>;
  return (
    <div className="space-y-2">
      <Overlay src={task.image_url} width={task.width} height={task.height} target={q.target_polygon_norm} labels={showLabels ? task.labels : undefined} markers={markers} />
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="chip font-semibold">{task.twin_role}</span>
        <span>
          ground truth <code className="rounded bg-emerald-100 px-1.5 py-0.5 font-mono text-emerald-900 dark:bg-emerald-900/50 dark:text-emerald-200">{q.expected_answer}</code>
          {q.numeric_tolerance ? <span className="muted"> ± {q.numeric_tolerance}</span> : null}
        </span>
        <span className="muted text-xs">target {q.target_entity_id} · P(random point grounded) {((q.chance_grounding ?? 0) * 100).toFixed(2)}%</span>
      </div>
      {resp ? (
        <div className="rounded-md border border-slate-200 p-2 text-sm dark:border-slate-800">
          <div className="mb-1 flex flex-wrap items-center gap-1.5">
            <span className="font-medium">{shortModel(resp.model)}</span>
            <span>answered <code className="font-mono">{resp.verdict.answer_raw ?? "∅"}</code></span>
            <Flag ok={resp.verdict.aa}>AA</Flag><Flag ok={resp.verdict.ga_strict}>GA</Flag><Flag ok={resp.verdict.jga}>JGA</Flag>
            {resp.verdict.flags.map((f) => <span key={f} className="chip">{f}</span>)}
          </div>
          <pre className="max-h-28 overflow-auto whitespace-pre-wrap break-words font-mono text-[11px] text-slate-600 dark:text-slate-400">{resp.raw}</pre>
        </div>
      ) : model ? <p className="muted text-sm">No cached response from {shortModel(model)} for this task.</p> : null}
      <details className="text-xs">
        <summary className="cursor-pointer select-none font-medium">Audit receipt · {task.audit_receipt.passed ? "PASS" : "FAIL"} · attempt {task.audit_receipt.attempt}</summary>
        <div className="mt-1 grid grid-cols-2 gap-x-4 gap-y-0.5 font-mono">
          <span>text contrast ≥ {m.min_text_contrast}</span><span>mark contrast ≥ {m.min_mark_contrast ?? "–"}</span>
          <span>max label IoU {task.audit_receipt.max_label_iou}</span><span>twin Δ {m.twin_delta_px}px</span>
          <span>post-realism text ≥ {m.min_post_realism_contrast ?? "–"}</span><span>entities {task.n_entities}</span>
          <span className="col-span-2 truncate">image sha256 {task.audit_receipt.image_sha256}</span>
          <span className="col-span-2 truncate">receipt sha256 {task.audit_receipt.receipt_sha256}</span>
        </div>
        <div className="mt-1 flex flex-wrap gap-1">
          {Object.entries(task.audit_receipt.checks).map(([k, v]) => <Flag key={k} ok={v}>{k}</Flag>)}
        </div>
      </details>
    </div>
  );
}

export function PairView({ pair, model, showLabels }: { pair: Pair; model?: string; showLabels: boolean }) {
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-1.5 text-sm">
        <span className="chip">{pair.domain}</span><span className="chip">{pair.subtype}</span><span className="chip">{pair.tier}</span>
        <span className="chip">realism: {String(pair.tasks[0].realism.preset)}</span>
        <span className="muted">edit distance {pair.edit_distance}: {pair.edit_description}</span>
      </div>
      <p className="rounded-md bg-slate-100 p-2.5 text-sm dark:bg-slate-800/60">{pair.tasks[0].question.prompt_text}</p>
      <div className="grid gap-4 xl:grid-cols-2">
        {pair.tasks.map((t) => <TaskCard key={t.task_id} task={t} model={model} showLabels={showLabels} />)}
      </div>
    </div>
  );
}

export default function TwinInspector({ rows, models }: { rows: PairRow[]; models: string[] }) {
  const [domain, setDomain] = useState("all");
  const [outcome, setOutcome] = useState<"all" | "cpc" | "fail">("all");
  const [model, setModel] = useState<string | undefined>(models[0]);
  const [sel, setSel] = useState<string | undefined>(rows[0]?.pair_id);
  const [pair, setPair] = useState<Pair | null>(null);
  const [showLabels, setShowLabels] = useState(false);
  const [err, setErr] = useState("");

  const filtered = useMemo(() => rows.filter((r) => {
    if (domain !== "all" && r.domain !== domain) return false;
    if (outcome === "all" || !model) return true;
    const m = r.models[model];
    return m ? (outcome === "cpc" ? m.cpc : !m.cpc) : false;
  }), [rows, domain, outcome, model]);

  useEffect(() => {
    if (!sel) return;
    setErr("");
    api.pair(sel).then(setPair).catch((e) => setErr(String(e)));
  }, [sel]);

  return (
    <div className="grid gap-4 lg:grid-cols-[300px_1fr]">
      <aside className="card flex max-h-[80vh] flex-col overflow-hidden">
        <div className="space-y-2 border-b border-slate-200 p-3 dark:border-slate-800">
          <select className="field" value={domain} onChange={(e) => setDomain(e.target.value)} aria-label="Domain filter">
            <option value="all">All domains</option>
            {Array.from(new Set(rows.map((r) => r.domain))).map((d) => <option key={d}>{d}</option>)}
          </select>
          {models.length > 0 && (
            <>
              <select className="field" value={model} onChange={(e) => setModel(e.target.value)} aria-label="Model">
                {models.map((m) => <option key={m} value={m}>{shortModel(m)}</option>)}
              </select>
              <div className="flex gap-1">
                {(["all", "cpc", "fail"] as const).map((o) => (
                  <button key={o} onClick={() => setOutcome(o)} className={`flex-1 rounded px-2 py-1 text-xs font-medium ${outcome === o ? "bg-indigo-600 text-white" : "bg-slate-100 dark:bg-slate-800"}`}>
                    {o === "all" ? "All" : o === "cpc" ? "Pair solved" : "Pair failed"}
                  </button>
                ))}
              </div>
            </>
          )}
          <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={showLabels} onChange={(e) => setShowLabels(e.target.checked)} /> show audited label boxes</label>
        </div>
        <ul className="overflow-y-auto">
          {filtered.map((r) => {
            const m = model ? r.models[model] : undefined;
            return (
              <li key={r.pair_id}>
                <button onClick={() => setSel(r.pair_id)} className={`block w-full border-b border-slate-100 px-3 py-2 text-left text-sm dark:border-slate-800 ${sel === r.pair_id ? "bg-indigo-50 dark:bg-indigo-950/50" : "hover:bg-slate-50 dark:hover:bg-slate-800/50"}`}>
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate font-medium">{r.subtype}</span>
                    {m && <Flag ok={m.cpc}>{m.cpc ? "CPC" : `${m.jga.filter(Boolean).length}/2`}</Flag>}
                  </div>
                  <div className="muted truncate text-xs">{r.tier} · {r.realism} · {r.answers[0]} → {r.answers[1]}</div>
                </button>
              </li>
            );
          })}
          {filtered.length === 0 && <li className="muted p-3 text-sm">No pairs match.</li>}
        </ul>
      </aside>
      <section className="card p-4">
        {err && <p className="text-sm text-rose-600">{err}</p>}
        {pair ? <PairView pair={pair} model={model} showLabels={showLabels} /> : <p className="muted text-sm">Select a pair.</p>}
        <p className="muted mt-3 text-xs">Green polygon = ground-truth evidence region in normalized [0, 1000] space. Crosshair = the model's evidence point (green inside, red outside).</p>
      </section>
    </div>
  );
}
