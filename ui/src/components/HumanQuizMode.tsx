import { useRef, useState } from "react";
import { ArrowRight, RotateCcw } from "lucide-react";
import { api, pct, shortModel, type QuizSession, type QuizTask, type Results } from "../api";
import { Flag, Overlay } from "./Overlay";

type Answer = { task_id: string; answer: string; point: number[] | null; seconds: number };

export default function HumanQuizMode({ results, onLogged }: { results: Results; onLogged: () => void }) {
  const [name, setName] = useState("");
  const [n, setN] = useState(20);
  const [tasks, setTasks] = useState<QuizTask[]>([]);
  const [i, setI] = useState(0);
  const [answer, setAnswer] = useState("");
  const [point, setPoint] = useState<number[] | null>(null);
  const [answers, setAnswers] = useState<Answer[]>([]);
  const [session, setSession] = useState<QuizSession | null>(null);
  const [err, setErr] = useState("");
  const t0 = useRef(0);
  const seed = useRef(1);

  const start = async () => {
    setErr("");
    seed.current = Math.floor(Math.random() * 1e6) + 1;
    try {
      const q = await api.quiz(n, seed.current);
      setTasks(q.tasks); setI(0); setAnswers([]); setSession(null); setAnswer(""); setPoint(null);
      t0.current = performance.now();
    } catch (e) { setErr(String(e)); }
  };

  const next = async () => {
    const all = [...answers, { task_id: tasks[i].task_id, answer, point, seconds: Math.round((performance.now() - t0.current) / 100) / 10 }];
    setAnswers(all); setAnswer(""); setPoint(null);
    t0.current = performance.now();
    if (i + 1 < tasks.length) { setI(i + 1); return; }
    try {
      setSession(await api.quizSubmit({ participant: name.trim() || "participant", seed: seed.current, answers: all }));
      onLogged();
    } catch (e) { setErr(String(e)); }
  };

  if (session) {
    const best = Object.entries(results.models).map(([m, s]) => [m, s.scopes.overall?.JGA] as const).filter(([, r]) => r);
    return (
      <div className="space-y-4">
        <div className="card p-4">
          <h2 className="text-lg font-semibold">{session.participant}: JGA {(session.jga * 100).toFixed(1)}% on {session.n} tasks</h2>
          <p className="muted text-sm">
            Answer accuracy {(session.aa * 100).toFixed(1)}% · grounding accuracy {(session.ga * 100).toFixed(1)}% · 95% CI for JGA{" "}
            {(session.jga_ci95[0] * 100).toFixed(0)}–{(session.jga_ci95[1] * 100).toFixed(0)}%. Logged to human_baseline.json.
          </p>
          {best.length > 0 && <p className="mt-2 text-sm">Models on the full bundle: {best.map(([m, r]) => `${shortModel(m)} ${pct(r)}`).join(" · ")}</p>}
          <button className="btn-ghost mt-3" onClick={() => { setSession(null); setTasks([]); }}><RotateCcw className="h-4 w-4" /> New session</button>
        </div>
        <div className="card overflow-x-auto">
          <table className="w-full">
            <thead><tr><th className="th">Task</th><th className="th">Your answer</th><th className="th">Expected</th><th className="th">Result</th></tr></thead>
            <tbody>
              {session.rows.map((r) => (
                <tr key={r.task_id}>
                  <td className="td">{r.subtype}</td>
                  <td className="td font-mono">{r.answer || "∅"}</td>
                  <td className="td font-mono">{r.expected}</td>
                  <td className="td space-x-1"><Flag ok={r.aa}>AA</Flag><Flag ok={r.ga}>GA</Flag><Flag ok={r.jga}>JGA</Flag></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    );
  }

  if (tasks.length === 0) {
    return (
      <div className="card max-w-xl space-y-3 p-5">
        <h2 className="text-lg font-semibold">Human calibration</h2>
        <p className="muted text-sm">
          Answer each question and click the image where the evidence is. You are graded by the same symbolic verifier as the models (answer + point
          inside the target polygon). One twin per pair is shown, so answers cannot be found by comparing images.
        </p>
        <div className="grid grid-cols-2 gap-3">
          <div><label className="lbl" htmlFor="hq-name">Participant</label><input id="hq-name" className="field" value={name} onChange={(e) => setName(e.target.value)} placeholder="initials" maxLength={60} /></div>
          <div><label className="lbl" htmlFor="hq-n">Tasks</label><input id="hq-n" className="field" type="number" min={1} max={50} value={n} onChange={(e) => setN(Number(e.target.value) || 20)} /></div>
        </div>
        <button className="btn" onClick={start}>Start quiz</button>
        {err && <p className="text-sm text-rose-600">{err}</p>}
      </div>
    );
  }

  const t = tasks[i];
  return (
    <div className="grid gap-4 xl:grid-cols-[1fr_340px]">
      <Overlay src={t.image_url} width={t.width} height={t.height} onPick={(x, y) => setPoint([x, y])}
        markers={point ? [{ x: point[0], y: point[1], color: "#4f46e5", label: `[${point[0]}, ${point[1]}]` }] : []} />
      <div className="card h-fit space-y-3 p-4">
        <div className="flex items-center justify-between text-xs"><span className="chip">{t.subtype} · {t.tier}</span><span className="muted">Task {i + 1} of {tasks.length}</span></div>
        <div className="h-1.5 rounded bg-slate-200 dark:bg-slate-800"><div className="h-full rounded bg-indigo-500" style={{ width: `${(i / tasks.length) * 100}%` }} /></div>
        <p className="text-sm">{t.prompt}</p>
        <div>
          <label className="lbl" htmlFor="hq-ans">Your answer</label>
          {t.answer_space ? (
            <select id="hq-ans" className="field" value={answer} onChange={(e) => setAnswer(e.target.value)}>
              <option value="">Select…</option>
              {t.answer_space.map((a) => <option key={a}>{a}</option>)}
            </select>
          ) : (
            <input id="hq-ans" className="field font-mono" value={answer} onChange={(e) => setAnswer(e.target.value)} placeholder={t.answer_type === "numeric_tolerance" ? "number" : "answer"}
              onKeyDown={(e) => { if (e.key === "Enter" && answer && point) void next(); }} />
          )}
        </div>
        <p className="text-xs">{point ? <>Evidence point <code className="font-mono">[{point[0]}, {point[1]}]</code> - click again to move it.</> : <span className="text-amber-600">Click the image to place your evidence point.</span>}</p>
        <button className="btn w-full justify-center" disabled={!answer || !point} onClick={next}>
          {i + 1 < tasks.length ? "Next" : "Submit"} <ArrowRight className="h-4 w-4" />
        </button>
        {err && <p className="text-sm text-rose-600">{err}</p>}
      </div>
    </div>
  );
}
