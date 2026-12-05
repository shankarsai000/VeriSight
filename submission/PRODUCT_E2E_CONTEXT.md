# VeriSight – end-to-end product context

One document that explains the whole product. It covers what VeriSight is for, how a task is born, how a model is graded, where every file lives, and how to run each part. If you read only one file besides the README, read this one.

---

## 1. The problem

Vision-language models are scored on benchmarks that are usually:

- **hand-labelled.** Labels are slow, costly and sometimes wrong. No one can prove an answer is right.
- **static.** A fixed test set leaks into training data over time, so scores rise without ability rising.
- **graded on the answer text alone.** A lucky guess, a language prior ("most charts go up") or a memorised item counts the same as reading the image.
- **sometimes judged by another LLM.** That puts a model's opinion inside the measuring instrument.

Training with verifiable rewards (RLVR) has the same need from the other side: rewards that are exact, cheap and impossible to game.

## 2. What VeriSight does

VeriSight is a **visual task factory**. It writes every scene as data first, then draws it to pixels, and computes the answer from that same data. Every question therefore ships with:

1. **a provably correct answer.** A solver computes it from the spec. No human and no model is involved.
2. **the exact region a model must look at** (`target_polygon_norm`, in `[0,1000]` coordinates).
3. **a twin.** The twin is the same scene with exactly one value changed, the same prompt word for word, and a different answer.

A model gets credit only if it gives the right answer **and** points inside the target region (JGA). Full pair credit (CPC) needs both twins right, so ignoring the image cannot win.

**Who it is for:**

- **Model evaluators and labs.** They get a benchmark that cannot leak, can be regenerated at any difficulty, and shows *where* a model looked.
- **RLVR / fine-tuning teams.** The verifier is a standard-library Python function, shipped as `compute_reward.py` with JSONL tasks.
- **Data vendors** (the Innodata use case). They get a factory that makes audited, documented visual tasks on demand, with an audit trail per item.

## 3. Domains and subtypes (what the tasks look like)

There are 4 domains and 14 subtypes. Each subtype is one class with `build / mutate / solve / render`.

| Domain | Subtypes | What makes it hard |
|---|---|---|
| `charts` | dual_axis_mismatch, log_scale_trap, stacked_waterfall, broken_truncated_axis, small_multiples_grid | the visually larger mark is not the numerically larger one; log axes; truncated axes |
| `topologies` | conditional_flowchart, dag_pipeline, crossed_bus_routing | multi-hop state tracking, path sums, wires through crossings |
| `enterprise_ui` | rbac_permission_matrix, financial_merged_table, saas_billing_dashboard | dense look-alike rows, merged headers, accounting negatives, confusable IDs (rendered in Chromium) |
| `spatial_gauges` | multi_needle_gauge, warehouse_floorplan, occluded_inventory_stack | non-standard dials, shortest paths, counting partly hidden items |

Each task is also controlled by these settings:

- **Difficulty tiers:** easy, medium, hard, adversarial.
- **Realism presets:** clean, phone_capture, scan_print, glare_jpeg. Mixed presets such as `enterprise_mix` sample from these.
- **Cliff knobs** that raise one difficulty dimension at a time: `perspective_tilt`, `edge_crossings`, `clutter_count`, `occlusion_count`.

## 4. End-to-end flow

```
 seed, domain, subtype, tier, realism
        │
        ▼
 ┌──────────── GENERATE (no model anywhere) ────────────┐
 │ rng: SHA-256 sub-seed per task                        │
 │ build(spec)      JSON scene graph, axis ranges inside │
 │ mutate(spec)     exactly one leaf → twin spec         │
 │ solve(spec)      answer, tolerance (+ derivation),    │
 │                  target polygon, chance of a hit      │
 │ render(spec)     Matplotlib primitives / Chromium DOM │
 │                  + entity registry (pixel boxes)      │
 │ realism          resolve → apply → project; one 3×3 H │
 │                  for both twins, pixels and polygons  │
 └───────────────────────────────────────────────────────┘
        │
        ▼
 PIXEL AUDIT  contrast (WCAG, measured), overlap, size, containment,
              discriminability, twin locality, post-realism legibility
              fail → resample (max 5), logged to rejections.jsonl
        │
        ▼
 SEAL   image / pixel / graph SHA-256 → AuditReceipt content hash
        → dataset manifest with Merkle root (optional HMAC)
        │
        ▼
 ASK MODELS  async runner, token-bucket rate limits, retries on 429,
             SQLite ledger keyed by image+prompt+version+model+params,
             resumable after interruption (cached answers never re-asked)
        │
        ▼
 GRADE   reward_core (stdlib): parse JSON → canonicalise answer →
         tolerance check → point-in-polygon → AA, GA, JGA, CPC, PFR
        │
        ▼
 REPORT  leaderboard with Wilson CIs, McNemar pairs, blind gate,
         failure cliffs, crop-on-zoom, diversity, human calibration
        │
        ▼
 EXPORT  RLVR bundle: train.jsonl + images + compute_reward.py + verify_bundle.py
```

### What a model is asked

Every model gets the same system prompt (`verisight/eval/providers.py`, `PROMPT_VERSION = "v1.0"`) and the task's prompt. The model must reply with JSON:

```json
{"answer": "<exact concise answer>", "evidence_point": [x, y]}
```

`evidence_point` is in normalised `[0,1000]` coordinates of the image. The run uses temperature 0 and at most 2,048 output tokens. The parser accepts fenced JSON with commentary around it (TC-25). Points outside the range are flagged and graded GA = false, without crashing (TC-27).

### Metrics

| Metric | Meaning |
|---|---|
| AA | answer accuracy: canonical match, or numeric within the derived tolerance |
| GA | evidence point inside the target polygon |
| JGA | AA and GA on the same task |
| CPC | both twins of a pair JGA-correct |
| PFR | prior-flip rate: right on I, wrong on I′ while repeating I's answer |

All rates come with 95% Wilson intervals. Models are compared pair by pair with an exact McNemar test.

## 5. Code map

```
verisight/core/          schema.py (Pydantic: SceneGraph, QuestionSpec, AuditReceipt, TaskInstance,
                         CounterfactualPair, RealismConfig, EvalVerdict), rng.py, geometry.py, provenance.py
verisight/render/        canvas.py (pixel-exact primitives + entity registry), html.py (Chromium + DOM boxes)
verisight/domains/       base.py (Subtype), charts.py, topologies.py, enterprise_ui.py, spatial_gauges.py, registry.py
verisight/realism/       photometric.py
verisight/verification/  pixel_auditor.py, reward_core.py (stdlib only), answer_verifier.py, blind_gate.py
verisight/eval/          providers.py (Gemini, OpenRouter, Groq, GitHub Models, Ollama), cache.py, rate_limiter.py, runner.py
verisight/seeker/        cliff_finder.py, remediation.py (crop-on-zoom), diversity.py
verisight/exporters/     rlvr_exporter.py, report_generator.py
verisight/api/server.py  FastAPI
verisight/factory.py     spec → twins → pixels → realism → audit → sealed tasks; datasets; verify_dataset
verisight/cli.py         Typer CLI
ui/                      React + TypeScript + Vite + Tailwind Studio
tests/                   219 pytest cases
scripts/                 QA harness, fonts, clean-clone test, live resume check, probes, UI check
```

## 6. Interfaces

### CLI (12 commands)

| Command | What it does |
|---|---|
| `verisight generate` | build a dataset: `--count-per-domain`, `--seed`, `--realism`, `--out` |
| `verisight canary` | HTML sheet with the ground-truth polygons drawn over every image, for eyeballing |
| `verisight verify` | re-hash every file, check every seal and the Merkle root, re-derive every answer from its spec |
| `verisight providers [--probe]` | list configured providers and, with `--probe`, the vision models they serve right now |
| `verisight benchmark` | ask models every task through the ledger (`--models`, `--limit`, `--cache`, `--resume`) |
| `verisight blind-check` | blank-image test (grey and noise) against a model |
| `verisight seek-cliffs` | sweep one knob level by level and find where a model breaks |
| `verisight remediate` | crop-on-zoom: re-ask failed tasks on a model-chosen or oracle crop |
| `verisight diversity` | coverage per subtype, tier and realism preset, plus dHash dispersion |
| `verisight report` | `FINAL_REPORT.md` / `.html` / `results.json` from stored artefacts only |
| `verisight export-rlvr` | RLVR bundle with `compute_reward.py` and a self-test |
| `verisight serve` | the Diagnostic Studio (API + built UI) |

### HTTP API (`verisight/api/server.py`)

| Route | Purpose |
|---|---|
| `GET /api/health` | mode (zero-key replay or live), pair and model counts |
| `GET /api/results` | the report's `results.json` |
| `GET /api/pairs`, `GET /api/pairs/{id}` | twin pairs with images, polygons, answers and each model's verdict |
| `GET /bundle/{path}`, `GET /live/{path}` | images from the golden bundle and from live factory runs |
| `POST /api/generate` | live factory: compile a twin pair now (no model call) |
| `POST /api/verify` | grade a pasted response with the same verifier |
| `GET /api/quiz`, `POST /api/quiz/submit` | the human calibration quiz, logged to `human_baseline.json` |
| `GET /api/rlvr/preview`, `GET /api/rlvr/bundle.zip` | look at the RLVR bundle and download it |

### Diagnostic Studio (five tabs)

1. **Live Factory:** pick domain, subtype, tier and realism, then compile a twin pair. A pair took 584–856 ms in the measured runs, with 0 LLM calls.
2. **Twin Inspector:** original and twin side by side, the target polygon, and each model's evidence point and verdict.
3. **Arena:** the leaderboard with intervals, rebuilt from the ledger.
4. **Human Calibration:** a 20-task quiz scored by the same verifier.
5. **RLVR Export:** preview and download the bundle, and grade a reply live.

**Zero-key replay:** with an empty `.env`, the Studio serves `data/golden_bundle/` and all cached replies, so judges see every result without an API key.

## 7. Artefacts

| Path | Contents |
|---|---|
| `data/golden_bundle/` | **Core-200**: 100 twin pairs, 200 audited images (seed 2026, 25 pairs per domain, `enterprise_mix` realism) |
| `.../manifest.json` | versions, seed, rejection counts, every pair, Merkle root `62785b39…` |
| `.../pairs/*.json` | each pair: both TaskInstances with SceneGraph, QuestionSpec, AuditReceipt and the applied realism, including H |
| `.../images/` | the 200 PNGs |
| `.../rejections.jsonl` | the 45 logged rejections: 11 failed renders and 34 unsatisfiable spec draws |
| `.../cache.db` | the response ledger: 3,202 rows, 2,895 OK |
| `.../FINAL_REPORT.md/.html`, `results.json` | the evaluation report |
| `.../blind_gate.json`, `cliff_*.json`, `remediation_*.json`, `resume_check.json` | probe results |
| `.../canary_sheet.html` | ground-truth overlay sheet |
| `QA_EXECUTION_REPORT.md` | 35-case QA report |
| `submission/` | deck source and guide, demo video, this file, the final audit |

## 8. How evaluation was run

- **Gemini (9 models):** through the Gemini API. Two flash-lite models ran on the free tier; the rest on a paid key. The client-side limits can be raised with `VERISIGHT_GEMINI_RPM`, `VERISIGHT_GEMINI_RPD` and `VERISIGHT_GEMINI_CONCURRENCY`.
- **Open-weight (4 models):** qwen3.6 35B-A3B, qwen3.8 27B, gemma4 31B and muse-glimmer 30B, through Ollama on an NVIDIA DGX Spark. One model was loaded at a time, and `VERISIGHT_HTTP_TIMEOUT` was raised for slow local models.
- **Every reply is stored before grading.** Re-running a report never calls a model again, and an interrupted run resumes from the ledger. The resume check is measured in `resume_check.json`.
- **Probes** (blind gate, cliffs, crop-on-zoom) ran on the local qwen3.6 so they cost nothing per call.

Results and limitations are in `submission/FINAL_AUDIT.md`.

## 9. Engineering guarantees

- **Determinism.** The same seed gives the same bytes on one machine, tested. Matplotlib and fonts are pinned by SHA-256. Dataset JSON has no timestamps or absolute paths.
- **Zero mocks in reported numbers.** Fake HTTP transports exist only in tests of client plumbing (429 handling, quota checkpoints).
- **One source of truth per number.** Answers come from `solve`, grades from `reward_core`, scores from `cache.db` through `verisight report`.
- **Audit trail per item.** Each item carries its receipt with every measured check, its hashes and its seal. Each rejection carries its reason.

## 10. Roadmap

1. A human baseline from the 20-task quiz, with several people, so that the human rows in the report are real.
2. Hard and adversarial tier sweeps for the Gemini 4 models, which are near the ceiling on Core-200.
3. A higher output-token budget for reasoning models, offered as a separate prompt profile so existing scores stay comparable.
4. More subtypes inside the same contract: maps, schematics and multi-page forms.
5. RLVR training runs that use `compute_reward.py` as the reward, reporting measured gains on held-out seeds.
