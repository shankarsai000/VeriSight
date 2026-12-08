import { z } from "zod";

export const HealthSchema = z
  .object({
    mode: z.string(),
    keys: z.record(z.string(), z.boolean()),
    bundle: z.string(),
    bundle_ready: z.boolean(),
    n_pairs: z.number(),
    models: z.array(z.string()),
    domains: z.record(z.string(), z.array(z.string())),
    tiers: z.array(z.string()),
    prompt_version: z.string(),
    reward_core_version: z.string(),
  })
  .passthrough();

export const VerdictSchema = z
  .object({
    parse_ok: z.boolean(),
    answer_raw: z.string().nullable(),
    evidence_point: z.tuple([z.number(), z.number()]).nullable(),
    confidence: z.number().nullable(),
    aa: z.boolean(),
    ga_strict: z.boolean(),
    ga_margin: z.boolean(),
    jga: z.boolean(),
    grounding_distance_norm: z.number().nullable(),
    flags: z.array(z.string()),
  })
  .passthrough();

export const VerifyResponseSchema = z
  .object({
    reward: z.number(),
    answer_correct: z.boolean(),
    grounded: z.boolean(),
    jga: z.boolean(),
    flags: z.array(z.string()),
    verdict: VerdictSchema,
  })
  .passthrough();

export const PairRowSchema = z
  .object({
    pair_id: z.string(),
    domain: z.string(),
    subtype: z.string(),
    tier: z.string(),
    realism: z.string(),
    edit: z.string(),
    answers: z.array(z.string()),
    models: z.record(
      z.string(),
      z.object({
        jga: z.array(z.boolean()),
        aa: z.array(z.boolean()),
        cpc: z.boolean(),
      })
    ),
  })
  .passthrough();

export const PairRowsSchema = z.array(PairRowSchema);

export const QuizTaskSchema = z
  .object({
    task_id: z.string(),
    image_url: z.string(),
    prompt: z.string(),
    answer_type: z.string(),
    answer_space: z.array(z.string()).nullable(),
    unit: z.string().nullable(),
    width: z.number(),
    height: z.number(),
    domain: z.string(),
    subtype: z.string(),
    tier: z.string(),
  })
  .passthrough();

export const QuizResponseSchema = z
  .object({
    seed: z.number(),
    tasks: z.array(QuizTaskSchema),
  })
  .passthrough();

export const QuizSessionSchema = z
  .object({
    participant: z.string(),
    n: z.number(),
    aa: z.number(),
    ga: z.number(),
    jga: z.number(),
    jga_ci95: z.tuple([z.number(), z.number()]),
    rows: z.array(
      z
        .object({
          task_id: z.string(),
          subtype: z.string(),
          answer: z.string(),
          point: z.array(z.number()).nullable(),
          aa: z.boolean(),
          ga: z.boolean(),
          jga: z.boolean(),
          expected: z.string(),
          target_polygon_norm: z.array(z.array(z.number())),
        })
        .passthrough()
    ),
  })
  .passthrough();

export const RlvrPreviewSchema = z
  .object({
    n_tasks: z.number(),
    n_pairs: z.number(),
    files: z.array(z.string()),
    rows: z.array(
      z
        .object({
          id: z.string(),
          prompt: z.string(),
          image: z.string(),
          ground_truth: z.record(z.string(), z.unknown()),
        })
        .passthrough()
    ),
  })
  .passthrough();

export function parseApiResponse<T>(schema: z.ZodTypeAny, data: unknown): T {
  return schema.parse(data) as T;
}
