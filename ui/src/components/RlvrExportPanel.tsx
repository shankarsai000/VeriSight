import { useEffect, useState } from "react";
import { Download, FlaskConical } from "lucide-react";
import { api } from "../api";
import { Flag } from "./Overlay";

type Preview = Awaited<ReturnType<typeof api.rlvrPreview>>;
type Reward = Awaited<ReturnType<typeof api.verify>>;

const centroid = (poly: number[][]) => [Math.round(poly.reduce((s, p) => s + p[0], 0) / poly.length), Math.round(poly.reduce((s, p) => s + p[1], 0) / poly.length)];

export default function RlvrExportPanel() {
  const [pv, setPv] = useState<Preview | null>(null);
  const [row, setRow] = useState(0);
  const [text, setText] = useState("");
  const [reward, setReward] = useState<Reward | null>(null);
  const [err, setErr] = useState("");

  const fill = (p: Preview, i: number, kind: "correct" | "ungrounded" | "wrong" | "malformed") => {
    const gt = p.rows[i].ground_truth as { expected_answer: string; target_polygon_norm: number[][] };
    const c = centroid(gt.target_polygon_norm);
    const far = [c[0] > 500 ? 20 : 980, c[1] > 500 ? 20 : 980];
    setReward(null);
    if (kind === "malformed") return setText("The answer is clearly visible in the picture, trust me.");
    setText(JSON.stringify({ answer: kind === "wrong" ? "not-the-answer" : gt.expected_answer, evidence_point: kind === "ungrounded" ? far : c, confidence: 0.9 }, null, 1));
  };

  useEffect(() => {
    api.rlvrPreview().then((p) => { setPv(p); if (p.rows.length) fill(p, 0, "correct"); }).catch((e) => setErr(String(e)));
  }, []);

  if (err) return <p className="card p-3 text-sm text-rose-600">{err}</p>;
  if (!pv) return <p className="muted text-sm">Loading…</p>;
  const r = pv.rows[row];

  return (
    <div className="grid gap-4 lg:grid-cols-2">
      <section className="card space-y-3 p-4">
        <h2 className="font-semibold">RLVR training bundle</h2>
        <p className="text-sm">
          {pv.n_tasks} tasks in {pv.n_pairs} counterfactual pairs, exported as chat-format JSONL with a standalone, zero-dependency{" "}
          <code className="font-mono">compute_reward()</code>. The verifier file in the bundle is byte-identical to the one this studio grades with.
        </p>
        <ul className="grid grid-cols-2 gap-1 font-mono text-xs">{pv.files.map((f) => <li key={f} className="rounded bg-slate-100 px-2 py-1 dark:bg-slate-800">{f}</li>)}</ul>
        <a className="btn" href="/api/rlvr/bundle.zip"><Download className="h-4 w-4" /> Download bundle (.zip)</a>
        <p className="muted text-xs">After unzipping: <code className="font-mono">python verify_bundle.py</code> checks every image hash and 20+ synthetic reward cases offline.</p>
        <div>
          <div className="lbl">train.jsonl row</div>
          <pre className="max-h-72 overflow-auto rounded-md bg-slate-100 p-2 font-mono text-[11px] dark:bg-slate-950">{JSON.stringify(r, null, 1)}</pre>
        </div>
      </section>
      <section className="card space-y-3 p-4">
        <h2 className="flex items-center gap-2 font-semibold"><FlaskConical className="h-4 w-4" /> Verifier tester</h2>
        <div>
          <label className="lbl" htmlFor="rx-row">Task</label>
          <select id="rx-row" className="field" value={row} onChange={(e) => { const i = Number(e.target.value); setRow(i); fill(pv, i, "correct"); }}>
            {pv.rows.map((x, i) => <option key={x.id} value={i}>{x.id}</option>)}
          </select>
        </div>
        <p className="rounded-md bg-slate-100 p-2 text-sm dark:bg-slate-800/60">{r.prompt}</p>
        <div className="flex flex-wrap gap-1.5">
          {(["correct", "ungrounded", "wrong", "malformed"] as const).map((k) => <button key={k} className="btn-ghost !py-1 text-xs" onClick={() => fill(pv, row, k)}>{k}</button>)}
        </div>
        <div>
          <label className="lbl" htmlFor="rx-text">Model response (edit freely)</label>
          <textarea id="rx-text" className="field h-36 font-mono text-xs" value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} />
        </div>
        <button className="btn" onClick={() => api.verify(r.id, text).then(setReward).catch((e) => setErr(String(e)))}>Run compute_reward</button>
        {reward && (
          <div className="rounded-md border border-slate-200 p-3 text-sm dark:border-slate-800">
            <div className="mb-1 text-2xl font-semibold tabular-nums">reward = {reward.reward.toFixed(1)}</div>
            <div className="flex flex-wrap gap-1.5">
              <Flag ok={reward.answer_correct}>answer</Flag><Flag ok={reward.grounded}>grounded</Flag><Flag ok={reward.jga}>JGA</Flag>
              {reward.flags.map((f) => <span key={f} className="chip">{f}</span>)}
            </div>
            <p className="muted mt-1 text-xs">Distance to target: {reward.verdict.grounding_distance_norm ?? "n/a"} normalized units.</p>
          </div>
        )}
      </section>
    </div>
  );
}
