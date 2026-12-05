# VeriSight – final pre-submission audit

**Team:** TEAM MYSELF · **Challenge:** 02 – Visual Task Factory · **Audit date:** 2026-12-04 (IST)

This audit covers the repository as it will be submitted. Each line below says how it was checked.
- **measured** means a command ran and its output is quoted or committed.
- **pending** means the step has not happened yet. It is named and is not counted as a pass.

## 1. Verdict

| Area | Status | Evidence |
|---|---|---|
| Automated tests | **219 passed, 0 failed** (measured) | `QA_EXECUTION_REPORT.md` header. Run on the build host (Linux aarch64, Python 3.12.3), 2026-12-04 11:16 UTC. |
| QA harness, 35 cases from the blueprint | **34 PASS, 1 PASS\*, 0 FAIL, 0 NOT RUN** (measured) | `QA_EXECUTION_REPORT.md`. PASS\* = TC-34: automated part passes, but a real person has not taken the quiz yet. |
| Golden bundle integrity | **verify ok: 200 tasks, 100 pairs** (measured) | `verisight verify --input data/golden_bundle`. Merkle root `62785b391d798259cea135b3be3967e43fcb7e388f34dffb2351e0db93256eb1`. |
| Determinism | **byte-identical reruns** (measured) | TC-01: 38/38 JSON files identical. TC-02: 24/24 PNG SHA-256 identical across two runs with one seed. |
| RLVR bundle self-test | **36/36 checks passed** (measured) | `python <bundle>/verify_bundle.py`, run inside the clean-clone test. |
| Interrupt and resume against a real model | **passed** (measured) | `data/golden_bundle/resume_check.json`: 2 answers kept after SIGINT, 2 cache hits on resume, 4 API calls for the 4 missing tasks, 0 retries, 0 errors. |
| Clean-clone test (fresh copy, fresh venv) | **passed** (measured) | `scripts/clean_clone_test.sh` on the build host on 2026-12-04: fonts verified, 219 passed, verify ok, bundle 36/36, UI build ok, `/api/health` gave "zero-key replay, pairs 100, models 13", browser check passed. |
| Studio in a real browser | **UI CHECK PASSED** (measured) | `scripts/ui_check.py`: all five tabs render; the SVG overlay stays aligned at several viewport widths (TC-33). |
| Secrets and personal data | **clean** (measured) | Repo-wide scan (section 6). `.env` is gitignored and absent from the tree. |
| Human baseline | **pending** | No quiz session logged yet. The report says so instead of showing a number. |

## 2. The seven laws: how each is enforced

| Law | Enforced by | Checked by |
|---|---|---|
| 1. Zero-LLM ground truth and judging | `Subtype.solve(spec)` computes answers. `verification/reward_core.py` grades and imports only the standard library. | TC-22 to TC-27, TC-35. `compute_reward.py` runs with zero verisight imports. |
| 2. Render-time pixel gate | `verification/pixel_auditor.py`. Nothing is saved without a passing `AuditReceipt`. Max 5 attempts, every rejection logged. | TC-06 to TC-11. Core-200 had 11 rejected renders, all logged in `rejections.jsonl`; 45 entries in total, the other 34 being unsatisfiable spec draws. 0 tasks failed. |
| 3. Fair tolerance and point grounding | Answers are canonicalised. Each tolerance is derived from pixels and stored with how it was derived. Credit needs the point inside `target_polygon_norm`. | TC-16, TC-22, TC-23, TC-24, TC-27. |
| 4. Blind-prior gate | Static bound: twins share one prompt and have different answers. Empirical check: `verisight blind-check` on blank images. | TC-20, TC-30. `blind_gate.json`: grey 6.0% (CI 3.5–10.2), noise 4.5%, ceiling 18.0%, passed, no leaking template. |
| 5. Minimal-edit twins | `mutate` changes exactly one leaf and never the question. | TC-17 to TC-20. `edit_distance == 1` and `A != A'` hold for all 100 pairs. |
| 6. Exact realism math | One 3×3 `H` per pair, applied to the pixels and to every polygon. | TC-12 to TC-15. |
| 7. Determinism and zero-mock integrity | SHA-256 sub-seeds, pinned Matplotlib and fonts, no timestamps or absolute paths in dataset JSON. Every model number is recomputed from `cache.db`. | TC-01 to TC-05. The leaderboard is regenerated from the ledger by `verisight report`; no score is typed by hand. |

## 3. Results provenance

- **Ledger:** `data/golden_bundle/cache.db` holds 3,202 rows. 2,895 have `status='OK'`; the rest are recorded errors and timeouts. They are kept on purpose, so a missing answer stays visible.
  - Task replies: 2,038 Gemini rows and 800 Ollama rows.
  - Probe replies: 124 blind-gate rows (blank grey and noise images) and 240 crop-on-zoom rows.
  - Each row is keyed by image hash + prompt hash + prompt version + model + provider.
- **Leaderboard:** `FINAL_REPORT.md`, `FINAL_REPORT.html` and `results.json` are all generated from the ledger by `verisight report --input data/golden_bundle`.
- **Ranking rule:** a model is ranked only if it has verdicts for at least half the tasks (`MIN_COVERAGE = 0.5`). Two short trial runs are listed as "Not ranked": `gemini-3.5-flash` free tier (15 tasks) and `gemma-4-31b-it` (14 tasks).
- **Starred rows:** gemini-4-hydrogen (174 tasks), gemini-4-carbon (196), gemini-4-neon (130) and muse-glimmer (170) are scored on complete pairs only. The missing tasks got no usable reply: reasoning used the whole 2,048-token budget, or a local request timed out. **These rows are upper bounds**, and the report says so next to them.
- **Paid-run token use (measured from the ledger):**
  - 267,042 prompt tokens per full Gemini run over Core-200.
  - About 17k completion tokens for paid models; 25–29k for the flash-lite models.
- **Statistics:** 95% Wilson intervals on every rate. Each pair of models is compared with an exact McNemar test (`results.json` › `significance`).

### Leaderboard (Core-200, JGA order, %)

| Model | Runs on | Tasks | AA | GA | JGA | CPC |
|---|---|---|---|---|---|---|
| gemini-4-hydrogen | API, paid | 174\* | 100.0 | 100.0 | 100.0 | 100.0 |
| gemini-4-carbon | API, paid | 196\* | 99.5 | 99.5 | 99.5 | 99.0 |
| gemini-4-argon | API, paid | 200 | 98.5 | 99.5 | 98.5 | 97.0 |
| gemini-4-neon | API, paid | 130\* | 98.5 | 97.7 | 97.7 | 95.4 |
| gemini-3.8-flash | API, paid | 200 | 86.5 | 93.5 | 84.5 | 77.0 |
| gemini-3.1-pro-preview | API, paid | 200 | 86.5 | 88.5 | 81.5 | 76.0 |
| gemini-3.5-flash | API, paid | 200 | 83.5 | 87.5 | 81.0 | 72.0 |
| qwen3.8 27B | DGX Spark (Ollama) | 200 | 56.5 | 75.5 | 54.5 | 40.0 |
| gemini-3.1-flash-lite | API, free | 200 | 64.5 | 67.5 | 52.0 | 37.0 |
| gemini-3.5-flash-lite | API, free | 200 | 61.5 | 54.0 | 41.0 | 27.0 |
| gemma4 31B | DGX Spark (Ollama) | 200 | 61.5 | 52.5 | 35.0 | 22.0 |
| qwen3.6 35B-A3B | DGX Spark (Ollama) | 200 | 55.0 | 50.5 | 35.0 | 22.0 |
| muse-glimmer 30B | DGX Spark (Ollama) | 170\* | 91.2 | 39.4 | 34.7 | 24.7 |

\* Upper bound: graded on complete pairs only (see above).

### Probes (all on qwen3.6 35B-A3B, local)

- **Failure cliff, `edge_crossings`, 18 pairs per level:** JGA 86.1 / 83.3 / 66.7 / 50.0 / 11.1 / 2.8 % for levels 0–5. Cliff at level 4. The auditor refused no pairs.
- **Failure cliff, `perspective_tilt`, 6 pairs per level:** cliff at 32°. With 6 pairs per level the intervals are wide, so read this one as indicative.
- **Crop-on-zoom, 130 tasks that failed JGA:**
  - Model-chosen crop: JGA 0 → 12.3% (16 recovered, 0 regressed).
  - Oracle crop: JGA 0 → 24.6% (32 recovered, 0 regressed).
- **Blind gate:** grey 6.0%, noise 4.5%, against a chance ceiling of 18.0%. Passed.

## 4. Known limitations (stated, not hidden)

1. **Gemini 4 is near the ceiling on Core-200.** The core set separates the field below it (35–85% JGA), but it cannot rank the four Gemini 4 models against each other. The planned fix is a hard and adversarial tier sweep with the cliff seeker.
2. **Four rows are upper bounds** because of missing replies (section 3). Raising `MAX_TOKENS` above 2,048 for reasoning models would close most of the gap. It would also change the prompt budget for every model, so it was left unchanged for this submission.
3. **The crop-on-zoom gain is a grounding gain.** On the same 130 tasks, answer-only correctness went from 40 to 24 with the model's own crop, and from 40 to 38 with the oracle crop. A tight crop can cut away context the answer needs (an axis, a legend). The report quotes the JGA delta, which is what the remediation targets.
4. **No human baseline yet.** The 20-task quiz exists and is graded by the same verifier (TC-34 automated part passes), but no real person's session is logged. No human number is reported anywhere.
5. **Cross-OS bytes.** Same machine gives byte-identical reruns. Across Windows x64 and Linux aarch64 (measured 2026-11-30):
   - Identical: answers (200/200), Matplotlib scene graphs (150/150), and clean Matplotlib pixels (`pixel_sha256`, 68/68).
   - Different: PNG file bytes (zlib build); realism images, by ≤ 0.05% of pixels; Chromium text in enterprise_ui, by about 2% of pixels.
   - Judges replay the committed images and ledger, so scores do not depend on regenerating them.
6. **Model coverage.** 9 Gemini models (two on the free tier) and 4 open-weight models. Only a Gemini key was used for the paid runs. OpenRouter, Groq and GitHub Models clients exist and are tested against fake transports, but they were not used for reported numbers.

## 5. Deliberate deviations from the blueprint

These are listed with reasons in `CLAUDE.md` › Deviations. In short:

| Topic | Blueprint | Here | Why |
|---|---|---|---|
| PFR | JGA(I)=1 OR old answer on I′ | AA(I)=1 AND AA(I′)=0 AND the answer on I′ equals A | As written, every solved original would count as a hallucination. |
| Cache key | no question in the key | the full prompt is hashed too | One blank image is asked many questions (blind gate), and zoom re-asks on a crop. |
| "Signed" receipts | signing | content-addressed seal, Merkle root, optional HMAC via `VERISIGHT_SIGNING_KEY` | A key committed to the repo would prove nothing. |
| Reading tolerance | max(abs_min, 2 px) | max(2 px, a tenth of a major tick or half a minor tick) | 2 px is below what a person can read off an axis. Twins are kept at least 4 tolerances apart. |
| Contrast after realism | 4.5 implied | 4.5 for text and 3.0 for marks on the clean render; after realism, target mark ≥ 3.0 and text ≥ 1.8 | Blur lowers measured stroke contrast. The floor was set by inspecting the lowest-contrast accepted images. |
| Cross-OS pixels | identical everywhere | see limitation 5 | measured, not assumed |
| Diversity metric | perceptual embedding | 64-bit dHash | no learned model in the loop |
| Chart drawing | Matplotlib plotting calls | primitives through `render/canvas.py` | geometry is known by construction |

## 6. Security and privacy scan

Run over every file that will be committed (`git add -n .`, 437 files, including `submission/`).

- **API keys and tokens:** no Gemini key and no `AIza…` pattern. `sk-` matched only the word `task-`. `.env` is gitignored and absent from the tree; `.env.example` has empty values only.
- **Personal data:** no e-mail address of the team, no user names of the build host, no internal or campus IP addresses, no `/home/` paths.
- **Committed images and video:** generated scenes with fictional names and values only. The demo video shows the Studio on `127.0.0.1` with the golden bundle.
- **Excluded from the commit by `.gitignore`:** `.env`, `.venv/`, `node_modules/`, `ui/dist/`, scratch datasets in `data/` (only `data/golden_bundle/` is kept), and the demo video's regenerable intermediates (`work/mix.wav`, `work/voice/`, frame lists).

## 7. How a judge re-checks everything

```bash
pip install -e ".[dev]" && python -m playwright install chromium
python scripts/setup_fonts.py --offline
pytest -q                                              # 219 tests
verisight verify --input data/golden_bundle            # hashes, seals, Merkle root, answers re-derived
verisight report --input data/golden_bundle --out /tmp/re   # leaderboard rebuilt from cache.db; compare with FINAL_REPORT.md
verisight export-rlvr --input data/golden_bundle --out /tmp/rlvr && python /tmp/rlvr/verify_bundle.py
python scripts/run_qa.py                               # rewrites QA_EXECUTION_REPORT.md
verisight serve --port 8000                            # Studio, no API key needed (build ui/ first)
```

No API key is needed for any of these commands. A key is needed only to ask a model new questions.
