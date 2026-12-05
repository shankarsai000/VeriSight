# VeriSight - repository constitution

Deterministic scene-graph-to-pixel counterfactual visual task factory (Innodata AI Hackathon, Challenge 02).
Human/judge reference: `VERISIGHT_E2E_MASTER_BLUEPRINT.pdf`. This file is the working contract; where the two
differ, the "Deviations" section below explains why and this file wins.

## The seven laws (never break these)

1. **Zero-LLM ground truth and judging.** Answers come from `Subtype.solve(spec)`; grading from
   `verification/reward_core.py`. No model call in `domains/`, `factory.py`, `verification/`, `exporters/`.
2. **Render-time pixel gate.** Nothing is saved without a passing `AuditReceipt` from `verification/pixel_auditor.py`
   (max 5 attempts, every rejection logged to `rejections.jsonl`).
3. **Fair tolerance + point grounding.** Formatting variants are canonicalised; continuous reads get a pixel-derived
   tolerance; credit requires the evidence point inside `target_polygon_norm`.
4. **Blind-prior gate.** Twins share a byte-identical prompt and differ in answer (static bound, enforced);
   `verisight blind-check --model` adds the empirical blank-image test.
5. **Minimal-edit twins.** `edit_distance(spec, spec') == 1`, `A != A'`, CPC needs both twins grounded-correct.
6. **Exact realism math.** One 3x3 `H` per pair, applied to pixels (`cv2.warpPerspective`) and to every polygon.
7. **Determinism and zero-mock integrity.** Same seed -> same bytes. Every reported model/human number is recomputed
   from real rows in `cache.db` / `human_baseline.json`. Fake HTTP transports exist only in tests of client plumbing.

## Layout

```
verisight/core/         schema (Pydantic), rng (SHA-256 sub-seeds), geometry ([0,1000], homography), provenance (hash/seal/Merkle)
verisight/render/       canvas.py (pixel-exact Matplotlib primitives + entity registry), html.py (Chromium + getBoundingClientRect)
verisight/domains/      base.py (Subtype = build/mutate/solve/render over a JSON spec), charts, topologies, enterprise_ui, spatial_gauges
verisight/realism/      photometric.py (resolve -> apply -> project)
verisight/verification/ pixel_auditor, reward_core (stdlib-only verifier, exported verbatim), answer_verifier (metrics), blind_gate
verisight/eval/         providers, cache (SQLite ledger), rate_limiter, runner (resumable)
verisight/seeker/       cliff_finder, remediation (crop-on-zoom), diversity
verisight/exporters/    rlvr_exporter, report_generator
verisight/api/server.py FastAPI (zero-key replay + live factory);  ui/  React + Vite + Tailwind studio
verisight/factory.py    spec -> twins -> pixels -> realism -> audit -> sealed TaskInstances; datasets; verify_dataset
```

## Rules for changes

- A new subtype = one class with `build / mutate / solve / render`, appended to the module's `SUBTYPES`. `mutate` must
  change exactly one leaf of the spec and never the `question`. Axis ranges live in the spec so an edit cannot rescale.
- Draw only through `Scene`/`Canvas` in pixel coordinates; register every audited element. Thin or tiny targets get an
  explicit `evidence` region.
- Text colours must clear 4.5:1 and marks 3:1 *as measured from pixels*; the auditor will tell you when they do not.
- `reward_core.py` stays standard-library only (it is copied into RLVR bundles as `compute_reward.py`).
- No timestamps or absolute paths in dataset JSON (byte-identical reruns are tested).
- Matplotlib is pinned: image hashes are only stable within one release.

## Gates (run all before committing)

```
python scripts/setup_fonts.py --offline
pytest -q
verisight generate --count-per-domain 5 --seed 42 --out data/smoke_run_a   # twice -> byte-identical
verisight verify --input data/golden_bundle
python scripts/run_qa.py                    # writes QA_EXECUTION_REPORT.md
cd ui && npm install && npm run build
```

## Deviations from the blueprint (deliberate)

| Blueprint | Here | Why |
|---|---|---|
| PFR = "JGA(I)=1 OR old answer on I'" | AA(I)=1 AND AA(I')=0 AND answer on I' still equals A | As written, every solved original would count as a hallucination. |
| Cache key without the question | key also hashes the full prompt | One blank image is asked many questions (blind gate); zoom re-asks on a crop. |
| "Signed" receipts | content-addressed seal + dataset Merkle root, optional HMAC via `VERISIGHT_SIGNING_KEY` | A signing key committed to the repo would prove nothing. |
| tol = max(abs_min, 2 px band) | reading tolerance = max(2 px band, tenth of a major tick / half a minor tick) | 2 px is below what a person can read off an axis; twins are kept >= 4 tolerances apart. |
| Text >= 4.5 after realism implied | 4.5 (text) / 3.0 (marks) on the clean render; after realism: target mark >= 3.0, text >= 1.8 measured | Blur lowers measured stroke contrast; the floor was set by inspecting the lowest-contrast accepted images. |
| Pixel-identical on Windows/Mac/Linux | Same machine: byte-identical reruns (tested). Across OS, measured 2026-11-30 on the Core-200 bundle, Windows x64 vs Linux aarch64: answers 200/200 and scene graphs of the three Matplotlib domains 150/150 identical; clean Matplotlib renders pixel-identical 68/68 (`pixel_sha256`), but PNG file bytes differ (zlib build), so `image_sha256` differs; with realism <= 0.05% of pixels differ (OpenCV/JPEG arithmetic per CPU), polygons identical; enterprise_ui (Chromium text) ~2% of pixels differ and polygons move up to 2 norm units | Judges replay the committed images and ledger, so results do not depend on regenerating. Compare `pixel_sha256`, not `image_sha256`, across machines. |
| Perceptual embedding dispersion | 64-bit dHash dispersion | No learned model in the loop; reproducible offline. |
| `domains/*` call Matplotlib plotting | all marks drawn as primitives via `render/canvas.py` | Geometry is known by construction instead of being recovered from a plotting library. |

## Environment notes (this machine)

- Build host is the DGX Spark, CPU only: `~/verisight` with its own `.venv` and user-space Node in `.tools/node`.
  `bash scripts/sync_spark.sh` pushes code; tests and generation run there. Never use the GPU or the job queue for this project.
- The laptop's `C:` is full: on Windows keep TMP/TEMP, `UV_CACHE_DIR`, `PLAYWRIGHT_BROWSERS_PATH` and the npm cache on `D:`.
