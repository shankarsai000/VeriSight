import {
  HealthSchema,
  PairRowsSchema,
  QuizResponseSchema,
  QuizSessionSchema,
  RlvrPreviewSchema,
  VerifyResponseSchema,
  parseApiResponse,
} from "./schemas";

export type Rate = { k: number; n: number; rate: number | null; ci95: [number, number] };
export type Scope = Record<"AA" | "GA" | "GA_margin" | "JGA" | "CPC" | "PFR" | "pair_AA" | "answer_invariant" | "ungrounded_guess" | "parse_ok", Rate> & {
  n_tasks: number;
  n_pairs: number;
};
export type ModelSummary = { pairs_missing: number; scopes: Record<string, Scope>; calls?: { ok: number; mean_latency_ms: number | null } };
export type Verdict = {
  parse_ok: boolean; answer_raw: string | null; evidence_point: [number, number] | null; confidence: number | null;
  aa: boolean; ga_strict: boolean; ga_margin: boolean; jga: boolean; grounding_distance_norm: number | null; flags: string[];
};
export type Question = {
  prompt_text: string; answer_type: string; expected_answer: string; numeric_tolerance: number | null; unit: string | null;
  target_entity_id: string; target_polygon_norm: number[][]; reasoning_hops: number; chance_grounding: number | null;
  tolerance_basis: string | null; answer_space: string[] | null;
};
export type Receipt = {
  passed: boolean; checks: Record<string, boolean>; min_wcag_contrast: number; min_target_delta_px: number; max_label_iou: number;
  rejection_reasons: string[]; image_sha256: string; graph_sha256: string; receipt_sha256: string; attempt: number;
  auditor_version: string; measurements: Record<string, unknown>;
};
export type Task = {
  task_id: string; twin_role: string; image_url: string; width: number; height: number; question: Question; audit_receipt: Receipt;
  realism: Record<string, unknown>; homography: number[][] | null; knobs: Record<string, string | number>; labels: number[][][];
  n_entities: number; responses: { model: string; raw: string; latency_ms: number | null; verdict: Verdict }[];
};
export type Pair = { pair_id: string; domain: string; subtype: string; tier: string; edit_description: string; edit_distance: number; tasks: Task[] };
export type PairRow = {
  pair_id: string; domain: string; subtype: string; tier: string; realism: string; edit: string; answers: string[];
  models: Record<string, { jga: boolean[]; aa: boolean[]; cpc: boolean }>;
};
export type Health = {
  mode: string; keys: Record<string, boolean>; bundle: string; bundle_ready: boolean; n_pairs: number; models: string[];
  domains: Record<string, string[]>; tiers: string[]; prompt_version: string; reward_core_version: string;
};
export type CliffRow = { level: string; generated_pairs: number; auditor_refused_pairs: number; AA?: Rate; JGA?: Rate; CPC?: Rate };
export type Results = {
  dataset: { n_pairs: number; n_tasks: number; merkle_root: string; seed: number | null; audit_rejections: number;
    rejection_counts: Record<string, number>; failed: number; auditor_version: string };
  models: Record<string, ModelSummary>;
  significance: { a: string; b: string; n_common: number; a_only: number; b_only: number; mcnemar_p: number }[];
  static_blind: { ok: boolean; n_pairs: number };
  diversity: {
    coverage: { domains: number; subtypes: number; tiers: number; realism_presets: number; distinct_cells: number };
    structural: Record<string, { n_pairs: number; mean_spec_distance: number | null; distinct_answers: number; answer_entropy_bits: number }>;
    perceptual_dhash64: Record<string, { n: number; mean?: number }>;
  };
  blind_gate: { model: string; mode: string; n: number; blind_aa: number; ci95: [number, number]; chance_ceiling: number; passed: boolean }[] | null;
  human_baseline: { sessions: { participant: string; n: number; aa: number; ga: number; jga: number; timestamp: string }[] } | null;
  cliffs: { knob: string; model: string; cliff_level: string | null; curve: CliffRow[] }[];
  remediation: { model: string; mode: string; n: number; zoomed: number; turn1_JGA: Rate; turn2_JGA: Rate; delta_zoom_JGA: number; recovered: number; regressed: number }[];
};

async function j<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  if (!r.ok) throw new Error(`${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}
const post = <T,>(url: string, body: unknown) =>
  j<T>(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

export const api = {
  health: async () => parseApiResponse<Health>(HealthSchema, await j<unknown>("/api/health")),
  results: () => j<Results>("/api/results"),
  pairs: async () => parseApiResponse<PairRow[]>(PairRowsSchema, await j<unknown>("/api/pairs")),
  pair: (id: string) => j<Pair>(`/api/pairs/${encodeURIComponent(id)}`),
  generate: (body: unknown) => post<Pair & { ok: boolean; error?: string; elapsed_ms?: number; llm_calls?: number; rejections: Record<string, unknown>[] }>("/api/generate", body),
  verify: async (task_id: string, response_text: string) =>
    parseApiResponse<{ reward: number; answer_correct: boolean; grounded: boolean; jga: boolean; flags: string[]; verdict: Verdict }>(
      VerifyResponseSchema,
      await post<unknown>("/api/verify", { task_id, response_text })
    ),
  quiz: async (n: number, seed: number) =>
    parseApiResponse<{ seed: number; tasks: QuizTask[] }>(QuizResponseSchema, await j<unknown>(`/api/quiz?n=${n}&seed=${seed}`)),
  quizSubmit: async (body: unknown) => parseApiResponse<QuizSession>(QuizSessionSchema, await post<unknown>("/api/quiz/submit", body)),
  rlvrPreview: async () =>
    parseApiResponse<{ n_tasks: number; n_pairs: number; files: string[]; rows: { id: string; prompt: string; image: string; ground_truth: Record<string, unknown> }[] }>(
      RlvrPreviewSchema,
      await j<unknown>("/api/rlvr/preview")
    ),
};

export type QuizTask = {
  task_id: string; image_url: string; prompt: string; answer_type: string; answer_space: string[] | null; unit: string | null;
  width: number; height: number; domain: string; subtype: string; tier: string;
};
export type QuizSession = {
  participant: string; n: number; aa: number; ga: number; jga: number; jga_ci95: [number, number];
  rows: { task_id: string; subtype: string; answer: string; point: number[] | null; aa: boolean; ga: boolean; jga: boolean; expected: string; target_polygon_norm: number[][] }[];
};

export const pct = (r?: Rate | null) => (r && r.rate !== null ? `${(r.rate * 100).toFixed(1)}%` : "–");
export const ci = (r?: Rate | null) => (r && r.rate !== null ? `${(r.ci95[0] * 100).toFixed(0)}–${(r.ci95[1] * 100).toFixed(0)}` : "");
export const shortModel = (m: string) => m.replace(/^(openrouter|groq|gemini|github|ollama):/, "").replace(/:free$/, "").split("/").pop() ?? m;
