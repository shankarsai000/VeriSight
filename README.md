# VeriSight

**Counterfactual visual tasks with zero-LLM ground truth and point-grounded grading.**

Innodata AI Hackathon · Challenge 02 – Visual Task Factory · **Team MYSELF** (leader: Shankar Sai N P S)

https://github.com/user-attachments/assets/5fa4ef84-6374-4f2b-a0b5-77083993bdeb

> Full 1080p HD video (4:54 · 35 MB): [Download MP4](https://github.com/shankarsai000/VeriSight/raw/main/submission/demo_video/VeriSight_demo.mp4)

VeriSight is a deterministic visual task factory. It writes each scene as data, draws it to pixels, and computes the answer from the same data. So every question ships with:

- a provably correct answer;
- the exact region a model must look at;
- a **twin**: the same scene with one value changed, the same prompt and a different answer.

A model gets credit only for the right answer **and** a point inside the evidence region. A model that guesses from priors cannot solve both twins.

| | |
|---|---|
| Demo video (4:54) | [`submission/demo_video/VeriSight_demo.mp4`](submission/demo_video/VeriSight_demo.mp4) |
| Pitch deck | [`submission/VeriSight_TeamMyself_deck.pdf`](submission/) (exported from the deck source in `submission/deck/`); guide in [`submission/DECK_GUIDE.md`](submission/DECK_GUIDE.md) |
| Final audit | [`submission/FINAL_AUDIT.md`](submission/FINAL_AUDIT.md): every gate, every number's source, known limitations |
| Product context, end to end | [`submission/PRODUCT_E2E_CONTEXT.md`](submission/PRODUCT_E2E_CONTEXT.md) |
| Evaluation report | [`data/golden_bundle/FINAL_REPORT.md`](data/golden_bundle/FINAL_REPORT.md) (also `.html`, `results.json`) |
| QA report | [`QA_EXECUTION_REPORT.md`](QA_EXECUTION_REPORT.md): 35 cases, 34 PASS, 1 PASS\*, 0 FAIL |
| Engineering contract | [`CLAUDE.md`](CLAUDE.md): the seven laws and every deliberate deviation from the blueprint |

## What makes it different

- **Zero-LLM ground truth and judging.** Answers come from `Subtype.solve(spec)`. Grading is `verisight/verification/reward_core.py`, a standard-library Python function. No model writes a task, an answer or a score.
- **Render-time pixel auditor.** Every image must pass checks measured on its real pixels before it is saved: WCAG contrast, label overlap, size, containment, discriminability, twin locality and legibility after realism. Failures are resampled (max 5 tries) and logged.
- **Minimal-edit twins.** `edit_distance(spec, spec') == 1` and `A != A'`, with byte-identical prompts. An image-blind policy scores 0% pair credit.
- **Point grounding.** The model must return an evidence point in `[0,1000]` coordinates. Points stay exact under perspective warp because one 3×3 homography is applied to both the pixels and the polygons.
- **Replayable numbers.** Every score is recomputed from a SQLite ledger of raw model replies, keyed by image + prompt hash. The same seed gives the same bytes. The verifier ships as-is as an RLVR reward.

## Results: 13 real models on Core-200 (100 twin pairs, 200 images)

| Model | Runs on | Tasks | AA | GA | JGA | CPC |
|---|---|---|---|---|---|---|
| gemini-4-hydrogen | Gemini API, paid | 174\* | 100.0 | 100.0 | 100.0 | 100.0 |
| gemini-4-carbon | Gemini API, paid | 196\* | 99.5 | 99.5 | 99.5 | 99.0 |
| gemini-4-argon | Gemini API, paid | 200 | 98.5 | 99.5 | 98.5 | 97.0 |
| gemini-4-neon | Gemini API, paid | 130\* | 98.5 | 97.7 | 97.7 | 95.4 |
| gemini-3.8-flash | Gemini API, paid | 200 | 86.5 | 93.5 | 84.5 | 77.0 |
| gemini-3.1-pro-preview | Gemini API, paid | 200 | 86.5 | 88.5 | 81.5 | 76.0 |
| gemini-3.5-flash | Gemini API, paid | 200 | 83.5 | 87.5 | 81.0 | 72.0 |
| qwen3.8 27B | Ollama, DGX Spark | 200 | 56.5 | 75.5 | 54.5 | 40.0 |
| gemini-3.1-flash-lite | Gemini API, free | 200 | 64.5 | 67.5 | 52.0 | 37.0 |
| gemini-3.5-flash-lite | Gemini API, free | 200 | 61.5 | 54.0 | 41.0 | 27.0 |
| gemma4 31B | Ollama, DGX Spark | 200 | 61.5 | 52.5 | 35.0 | 22.0 |
| qwen3.6 35B-A3B | Ollama, DGX Spark | 200 | 55.0 | 50.5 | 35.0 | 22.0 |
| muse-glimmer 30B | Ollama, DGX Spark | 170\* | 91.2 | 39.4 | 34.7 | 24.7 |

Values are percentages.
- **AA:** answer correct.
- **GA:** evidence point inside the target polygon.
- **JGA:** both.
- **CPC:** both twins JGA-correct.

All values are recomputed from 2,895 real replies in `data/golden_bundle/cache.db`. 95% Wilson intervals and McNemar tests are in the report.

\* Graded on complete pairs only. The missing tasks got no usable reply (reasoning used the whole 2,048-token budget, or a local timeout), so starred rows are **upper bounds**.

**What the factory revealed (measured):**
- **Right answer, wrong evidence:** muse-glimmer answers 91.2% correctly but points at the evidence only 39.4% of the time.
- **Failure cliff:** qwen3.6 JGA by wire crossings is 86 / 83 / 67 / 50 / 11 / 3%, so it breaks at 4 crossings.
- **Crop-on-zoom:** on 130 failed tasks, a crop the model picks recovers 12.3 JGA points, and an oracle crop recovers 24.6.
- **No answer leakage:** on blank images the blind accuracy is 6.0% (grey) and 4.5% (noise), against an 18% ceiling.

Limitations, stated openly in [`submission/FINAL_AUDIT.md`](submission/FINAL_AUDIT.md):
- Gemini 4 is near the ceiling on this core set.
- Four rows are upper bounds.
- There is no human baseline yet.

## Quickstart (no API key needed)

Python 3.11+ and Node 18+.

```bash
pip install -e ".[dev]"
python -m playwright install chromium
python scripts/setup_fonts.py --offline        # verifies the pinned fonts
pytest -q                                      # 219 tests
cd ui && npm install && npm run build && cd ..
verisight serve --port 8000                    # open http://127.0.0.1:8000
```

With an empty `.env`, the Studio runs in **zero-key replay**. It serves the committed golden bundle with every cached model reply, in five tabs:

- **Live Factory:** compile a twin pair now; no model call is made.
- **Twin Inspector**
- **Arena**
- **Human Calibration**
- **RLVR Export**

## Deploy on Railway

Railway builds the included Dockerfile, which builds the Studio UI and installs Chromium for the enterprise-UI renderer. Create a Railway service from this repository and attach a persistent volume mounted at `/data`. On first startup, the service copies the committed golden bundle to that volume; quiz results and generated live images then survive redeployments. Railway's `PORT` variable is used automatically, and `/api/health` is configured as the deployment health check. No API keys are needed for zero-key replay.

## Re-check every claim

```bash
verisight verify --input data/golden_bundle                 # hashes, seals, Merkle root, answers re-derived from specs
verisight report --input data/golden_bundle --out /tmp/re   # leaderboard rebuilt from the ledger
verisight export-rlvr --input data/golden_bundle --out /tmp/rlvr && python /tmp/rlvr/verify_bundle.py
python scripts/run_qa.py                                    # rewrites QA_EXECUTION_REPORT.md
bash scripts/clean_clone_test.sh                            # fresh copy, fresh venv, every gate
```

Determinism check: run the following twice and compare. The outputs are byte-identical.

```bash
verisight generate --count-per-domain 5 --seed 42 --out data/smoke_run_a
```

## Evaluate a model yourself

Copy `.env.example` to `.env` and add a key. A local Ollama needs no key.

```bash
verisight providers --probe                                              # vision models your keys can call today
verisight benchmark --input data/golden_bundle --models gemini-3.1-flash-lite --resume
verisight benchmark --input data/golden_bundle --models ollama:qwen3.6:35b-a3b-mtp-q4_K_M
verisight blind-check --input data/golden_bundle --model gemini-3.1-flash-lite --sample 20
verisight seek-cliffs --knob edge_crossings --out data/cliff_ec --model gemini-3.1-flash-lite --per-level 18
verisight remediate --input data/golden_bundle --model gemini-3.1-flash-lite
verisight report --input data/golden_bundle
```

Model ids:
- A bare id from the built-in list resolves to its provider. Examples: `gemini-3.1-flash-lite`, `gemini-3.5-flash-lite`.
- Any other model uses `provider:model`: `gemini:gemini-3.8-flash`, `ollama:<tag>`, `openrouter:<id>`, `groq:<id>`, `github:<id>`.
- Your key decides whether the call is free tier or paid. The ledger stores the id exactly as you typed it.

Runs are rate-limited, retried on 429 and resumable: an interrupted run continues from the ledger and never pays for the same reply twice. Paid tiers can raise the client limits with `VERISIGHT_GEMINI_RPM`, `VERISIGHT_GEMINI_RPD` and `VERISIGHT_GEMINI_CONCURRENCY` (see `.env.example`).

Build a new dataset:

```bash
verisight generate --count-per-domain 25 --seed 2026 --realism enterprise_mix --out data/my_set
verisight canary --input data/my_set        # HTML sheet with ground-truth polygons over every image
verisight verify --input data/my_set
```

## Domains

| Domain | Subtypes | The trap |
|---|---|---|
| charts | dual_axis_mismatch, log_scale_trap, stacked_waterfall, broken_truncated_axis, small_multiples_grid | the visually larger mark is not the numerically larger one |
| topologies | conditional_flowchart, dag_pipeline, crossed_bus_routing | multi-hop state tracking, path sums, wires through crossings |
| enterprise_ui | rbac_permission_matrix, financial_merged_table, saas_billing_dashboard | dense look-alike rows, merged headers, accounting negatives, confusable IDs |
| spatial_gauges | multi_needle_gauge, warehouse_floorplan, occluded_inventory_stack | non-standard dials, shortest paths, counting partly occluded stacks |

Every domain has 4 difficulty tiers (easy, medium, hard, adversarial) and photometric presets (clean, phone_capture, scan_print, glare_jpeg, and the `enterprise_mix` blend).

## Repository map

```
verisight/core/          schema, seeded RNG, geometry and homography, provenance (hash, seal, Merkle)
verisight/render/        pixel-exact canvas primitives; Chromium renderer with DOM bounding boxes
verisight/domains/       the 14 subtypes (build / mutate / solve / render)
verisight/realism/       photometric effects with exact polygon projection
verisight/verification/  pixel auditor, reward_core (stdlib verifier), blind gate, jsoncpp bridge
verisight/tools/         Click-powered zero-key bundle inspector CLI (verisight-inspect)
verisight/eval/          providers, SQLite ledger, rate limiter, resumable runner
verisight/seeker/        failure-cliff finder, crop-on-zoom, diversity
verisight/exporters/     report generator, RLVR exporter
verisight/api/           FastAPI server for the Studio
native/jsoncpp_verifier/ standalone C++17 structural bundle verifier using jsoncpp
ui/                      React + TypeScript + Vite + Tailwind Studio (with Zod validation)
tests/                   219 tests
scripts/                 QA harness, fonts, clean-clone test, live resume check, probes, UI check
data/golden_bundle/      Core-200 dataset, ledger, report, probe results
submission/              deck source + guide, demo video, final audit, product context
```

## Compulsory Open-Source Libraries

VeriSight integrates the following three open-source libraries cleanly alongside its core architecture:

| Library | Repository | Where Used | Purpose & Verification |
|---|---|---|---|
| **Click** | https://github.com/pallets/click | [`pyproject.toml`](pyproject.toml), [`verisight/tools/bundle_cli.py`](verisight/tools/bundle_cli.py), [`verisight/cli.py`](verisight/cli.py) | Powers the `verisight-inspect` zero-key bundle CLI (`summary`, `check-twins`) and colored status feedback in `verisight verify`. Run `verisight-inspect summary --input data/golden_bundle` or `verisight-inspect check-twins --input data/golden_bundle`. |
| **Zod** | https://github.com/colinhacks/zod | [`ui/package.json`](ui/package.json), [`ui/src/schemas.ts`](ui/src/schemas.ts), [`ui/src/api.ts`](ui/src/api.ts) | Runtime schema validation (`parseApiResponse`) for Studio API payloads (`/api/health`, `/api/pairs`, `/api/verify`, `/api/quiz`, `/api/quiz/submit`, `/api/rlvr/preview`). Verified via `cd ui && npm run build`. |
| **JsonCpp** | https://github.com/open-source-parsers/jsoncpp | [`native/jsoncpp_verifier/CMakeLists.txt`](native/jsoncpp_verifier/CMakeLists.txt), [`native/jsoncpp_verifier/main.cpp`](native/jsoncpp_verifier/main.cpp), [`verisight/verification/jsoncpp_bridge.py`](verisight/verification/jsoncpp_bridge.py) | Standalone C++17 structural verifier using `Json::CharReaderBuilder` (`strictRoot`, `rejectDupKeys`) to validate `manifest.json` and `pairs/*.json` twin invariants, bridged via `verify_bundle_jsoncpp` and `verisight-inspect check-twins --native`. |

## Honesty rules of this repo

- A model or human number appears only if real replies are in `cache.db` or `human_baseline.json`. Sections without data say so.
- Missing replies are reported as missing, never counted as wrong or right.
- `QA_EXECUTION_REPORT.md` separates PASS from PASS\*. PASS\* means the automated part passed but a real-person step is pending (the human quiz, TC-34).
- Fake HTTP transports exist only in tests of client plumbing.

## License and credits

Built for the Innodata AI Hackathon 2026 by Team MYSELF. Bundled fonts in `assets/fonts/` are Inter and JetBrains Mono, both under the SIL Open Font License 1.1, and are pinned by SHA-256 in `scripts/setup_fonts.py`. Built with Claude Code.
