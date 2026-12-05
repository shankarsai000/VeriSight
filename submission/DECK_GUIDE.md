# Deck guide: what goes on each slide

The deck follows the organiser's template, *Innodata | IDEA SUBMISSION*. Each slide has the same layout: the Innodata and Hack2Skill header band, a title, the content, and speaker notes.

- **Built deck:** private Slides artifact at <https://claude.ai/artifact/8LhttWRUJdF9YK9ceTsUHZ>. Open it, then use **Share** to give judges access or **Export** for PDF/PPTX.
- **Source:** `submission/deck/project/` holds `deck.json` (slide order), `deck.css` and `slides/<id>.html`.
- **Images:** `submission/deck_assets/`.

Every number in the deck comes from a file in this repository. The table at the end lists each source. If a number changes, regenerate the report first, then update the slide. Never type a score by hand.

## Before you submit (checklist)

- [ ] Leader name on the cover matches the registration exactly. It currently reads **Shankar Sai N P S**.
- [ ] Team name reads **TEAM MYSELF** and the problem statement reads **Challenge 02 – Visual Task Factory**.
- [ ] Export the deck as **PDF** from the artifact (Share › Export) and save it as `submission/VeriSight_TeamMyself_deck.pdf`.
- [ ] If the portal wants a link instead, share the artifact link with view access. Confirm it opens in a private window.
- [ ] Results slide numbers match `data/golden_bundle/FINAL_REPORT.md`.
- [ ] The demo video `submission/demo_video/VeriSight_demo.mp4` (4:54) is uploaded wherever the portal asks for it.

---

## Slide 1 – Cover (`cover`)

**Template asks for:** team name, team leader name, problem statement.

**What to put:**
- Header band image.
- Three labelled lines:
  - Team Name : TEAM MYSELF
  - Team Leader Name : Shankar Sai N P S
  - Problem Statement : Challenge 02 – Visual Task Factory
- Product name **VeriSight** and the one-line pitch: *Counterfactual visual tasks with zero-LLM ground truth and point-grounded grading.*
- Hero image (`deck_assets/cover_hero.png`).

**Speaker notes (about 15 s):** Who we are. One sentence on what VeriSight does: answers are computed, not labelled, and grading checks where the model looked.

## Slide 2 – Brief about the idea (`idea`)

**Template asks for:** a brief about the idea.

**What to put:**
- One paragraph. The scene is written as data, drawn to pixels, and the answer is computed from the same data.
- Three numbered pillars:
  1. **Spec → pixels:** answers by construction.
  2. **Minimal-edit twins:** one edit flips the answer.
  3. **Point grounding:** right answer, right place.
- Four stat tiles:
  - **14** subtypes in 4 domains
  - **200** pixel-audited images (Core-200)
  - **13** vision models benchmarked
  - **2,895** real responses in the ledger

**Number sources:**
- 14 and 4: `verisight/domains/*.py` `SUBTYPES`.
- 200: `data/golden_bundle/manifest.json` `n_tasks`.
- 13: `results.json` `models`.
- 2,895: `SELECT COUNT(*) FROM responses WHERE status='OK'` on `data/golden_bundle/cache.db`.

**Speaker notes (about 30 s):** Data first, then pixels. Twins defeat guessing from priors. Pointing at the evidence defeats right-answer-wrong-place.

## Slide 3 – Opportunity (`opportunity`)

**Template asks for:** how it is different from existing ideas, how it solves the problem, and the USP.

**What to put (three columns):**
- **Different:** tasks are generated, not collected, so there is no fixed test set to leak. Ground truth comes from a solver. Grading is a standard-library function, not an LLM judge.
- **Solves:** twins share a byte-identical prompt with different answers, so an image-blind policy gets 0% pair credit. The pixel auditor rejects any render a person could not read.
- **USP:** every number is replayable from a hash-keyed ledger, the same seed gives the same bytes, and the reward function ships as-is for RLVR.

**Speaker notes (about 30 s):** Answer the template's three questions in that order.

## Slide 4 – Features (`features`)

**Template asks for:** a list of features.

**What to put:**
- Seven bullets on the left:
  - domains and subtypes
  - tiers and realism presets with one homography per pair
  - the pixel auditor (11 resampled renders in Core-200)
  - the blind-prior gate
  - the multi-model runner
  - the cliff seeker with crop-on-zoom
  - the RLVR export
- On the right, the Live Factory screenshot (`deck_assets/live_factory.png`) with the caption: *a twin pair compiled in 856 ms with 0 LLM calls*.

**Number sources:**
- 11 resampled renders: `manifest.json` `audit_rejections`.
- 856 ms: measured in the Studio during the screenshot session. Two runs that day took 584 ms and 856 ms, and the slide quotes the slower one.

**Speaker notes (about 30 s):** Walk the list, then point at the screenshot. The green box is the evidence region.

## Slide 5 – Process flow diagram (`flow`)

**Template asks for:** a process flow or use-case diagram.

**What to put:**
- Two rows of nodes with arrows.
  - **Generate** (zero LLM calls): seed + tier → build spec → mutate (one leaf) → solve (answer, tolerance, polygon) → render → realism (one H per pair).
  - **Verify and evaluate:** pixel audit (resample up to 5 tries, logged) → seal (hash + Merkle root) → ask models (cached ledger) → grade (answer + point in polygon, by code) → report.
- A lede line that states the input and the output.

**Speaker notes (about 30 s):** No model anywhere in the top row. In the bottom row, models are called only in "Ask models".

## Slide 6 – Wireframes / mock diagrams (`wireframes`)

**Template asks for:** wireframes or mock diagrams of the proposed solution. These are optional.

**What to put:** real Studio screenshots, which are stronger than mock-ups.
- Twin Inspector (`deck_assets/twin_inspector.png`): both twins, the target polygon, and the model's evidence point.
- Arena leaderboard (`deck_assets/arena_table.png`).
- Three short bullets: Human Calibration quiz, RLVR Export, zero-key replay.

**Speaker notes (about 25 s):** These are real screens. The Studio runs with no API key by replaying the ledger.

## Slide 7 – Architecture diagram (`architecture`)

**Template asks for:** an architecture diagram.

**What to put:** four layers, with a colour legend.
- **Interfaces:** CLI, Studio, FastAPI.
- **Factory:** domains, renderers, realism, pixel auditor.
- **Verify & evaluate:** reward_core, blind gate, eval runner, seeker.
- **Data & models:** dataset folder, cache.db, Gemini API (9 models), Ollama on the DGX Spark (4 models).
- **Legend:** a green border means deterministic code; an orange border marks the only places a model is called (eval runner, seeker).

**Speaker notes (about 30 s):** Models are called only through the ledger, which is why every number can be replayed.

## Slide 8 – Results (`results`)

**What to put:** the 13-model table from `FINAL_REPORT.md`.
- Columns: Model, Runs on, Tasks, AA, GA, JGA, CPC.
- Sorted by JGA.
- Footnote defining AA, GA, JGA and CPC, plus the asterisk rule.
- **The asterisk is mandatory.** Starred rows were graded on complete pairs only. The other tasks got no usable reply (reasoning used the whole 2,048-token budget, or a local timeout), so those rows are upper bounds.

**Number source:** `data/golden_bundle/FINAL_REPORT.md` › Leaderboard (recomputed from `cache.db` by `verisight report`).

**Speaker notes (about 40 s):**
- Every number is recomputed from 2,895 raw replies.
- Below the Gemini 4 family the spread is wide: about 35% to 85% JGA.
- Gemini 4 is near the ceiling on this core set.
- Missing replies are reported as missing, not as wrong.

## Slide 9 – What the factory revealed (`findings`)

**What to put (four cards):**
1. **91% → 35%:** muse-glimmer has AA 91.2% but GA 39.4% and JGA 34.7%, so it is right answers from the wrong evidence.
2. **Failure cliff:** qwen3.6 JGA by wire crossings, 18 pairs per level: 86 / 83 / 67 / 50 / 11 / 3. The cliff is at 4 crossings.
3. **Crop-on-zoom:** on 130 failed tasks, a crop the model picks recovers 12.3 JGA points, and an oracle crop recovers 24.6 points.
4. **No leakage:** on blank images, qwen3.6 scores AA 6.0% (grey) and 4.5% (noise), under the 18% ceiling the gate allows, so it passes.

**Number sources:**
- Card 1: `FINAL_REPORT.md` leaderboard.
- Card 2: `cliff_edge_crossings_*.json`.
- Card 3: `remediation_model_*.json` and `remediation_oracle_*.json`.
- Card 4: `blind_gate.json`.

**Honesty note for Q&A:** the zoom gain is in grounding (JGA). On the same 130 tasks, answer-only accuracy went from 40 to 24 correct with the model's own crop, and from 40 to 38 with the oracle crop. A crop can cut away context the answer needs. See `submission/FINAL_AUDIT.md` › Known limitations.

**Speaker notes (about 40 s):** Four measured findings. The first one is the reason grounded grading matters.

## Slide 10 – Technologies used (`tech`)

**What to put:** chips grouped by layer.
- **Core factory:** Python 3.12, Pydantic, NumPy, Matplotlib 3.10.3 (pinned), OpenCV, Pillow.
- **UI rendering:** Playwright + Chromium, pinned fonts.
- **Evaluation:** httpx, SQLite ledger, token-bucket limiter, Wilson CIs, exact McNemar.
- **API/Studio:** FastAPI, Uvicorn, Typer, React, TypeScript, Vite, Tailwind.
- **Models evaluated:** Gemini API; Ollama on the DGX Spark running qwen3.6, qwen3.8, gemma4 and muse-glimmer.
- **Quality:** 219 tests, the 35-case QA harness, byte-identical reruns, the clean-clone test.
- **Built with:** Claude Code, uv, Git.

**Number source:** `QA_EXECUTION_REPORT.md` (219 passed).

## Slide 11 – Implementation cost (`cost`)

**Template asks for:** estimated implementation cost. This slide uses measured cost.

**What to put (four tiles):**
- Task generation: 0 model calls.
- Grading: 0 model calls.
- About 267k input + 17k output tokens per paid model run over Core-200 (reasoning tokens are billed on top).
- Zero-cost paths: two flash-lite models on the free tier, and four open-weight models on the Spark.

**Number source:** token sums per model from `cache.db` (`prompt_tokens`, `completion_tokens` columns). The figures are rounded measurements, not an estimate.

## Slide 12 – Deliverables (`deliverables`)

**What to put:** the eight things the hackathon gets, each mapped to a path in the repo.
- Source with a 12-command CLI.
- The Core-200 bundle (Merkle root 62785b39…).
- The 2,895-reply ledger.
- FINAL_REPORT.
- The RLVR bundle.
- Validation logs.
- The Studio.
- The docs.

Add a "Next" line: the human baseline from the 20-task quiz, and hard-tier cliff sweeps for the Gemini 4 models.

## Slide 13 – Thank you (`thanks`)

**What to put:** the full-bleed closing image (`deck_assets/thanks_full.png`). No other text is needed.

**Speaker notes:** *Tasks with answers you can prove, and grading that checks the model looked in the right place.*

---

## Number → source map

| Number on a slide | Where it comes from | How to re-check |
|---|---|---|
| 14 subtypes, 4 domains | `verisight/domains/*.py` `SUBTYPES` | `python -c "from verisight.domains.registry import *"` or read the four lists |
| 100 pairs / 200 images | `data/golden_bundle/manifest.json` | `verisight verify --input data/golden_bundle` |
| Merkle root 62785b39… | `manifest.json` `merkle_root` | same verify command |
| 11 audit rejections | `manifest.json` `audit_rejections`; detail in `rejections.jsonl` | `wc -l data/golden_bundle/rejections.jsonl` |
| 13 models, all leaderboard values | `cache.db` → `verisight report` → `FINAL_REPORT.md` / `results.json` | `verisight report --input data/golden_bundle` |
| 2,895 replies | `cache.db` table `responses`, `status='OK'` | `sqlite3 data/golden_bundle/cache.db "select count(*) from responses where status='OK'"` |
| Cliff 86/83/67/50/11/3 | `cliff_edge_crossings_ollama-qwen3-6-35b-a3b-mtp-q4-K-M.json` | report › Failure cliffs |
| +12.3 / +24.6 JGA points | `remediation_model_*.json`, `remediation_oracle_*.json` | report › Crop-on-zoom remediation |
| 6.0% / 4.5% vs 18% | `blind_gate.json` | report › Blind-prior gate |
| 219 tests, 34 PASS + 1 PASS\* | `QA_EXECUTION_REPORT.md` | `pytest -q`, `python scripts/run_qa.py` |
| 584–856 ms per twin pair | timed in the Studio's Live Factory (shown in its result panel) | Studio › Live Factory › Compile |
| ≈267k + 17k tokens per paid run | `prompt_tokens` and `completion_tokens` in `cache.db`, summed per model | SQL `sum(prompt_tokens), sum(completion_tokens)` grouped by `model_id` |
