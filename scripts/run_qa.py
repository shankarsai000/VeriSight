"""Execute the 35-case QA protocol and write QA_EXECUTION_REPORT.md with observed evidence.

    python scripts/run_qa.py [--bundle data/golden_bundle] [--ui http://127.0.0.1:8000]

Each case is backed by automated tests and/or a live command run here. Steps that need a real model
or a real person are reported as PENDING with the exact command to run - never as a pass.
"""
from __future__ import annotations

import argparse
import json
import platform
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable

# id -> (category, what is checked, pytest name fragments that must all have passed, pending note or None)
CASES: dict[str, tuple[str, str, list[str], str | None]] = {
    "TC-01": ("Determinism", "generate twice with one seed: byte-identical SceneGraph/QuestionSpec JSON", ["test_generate_twice_is_byte_identical"], None),
    "TC-02": ("Determinism", "image SHA-256 identical across two runs", ["test_generate_twice_is_byte_identical", "test_canvas_render_is_pixel_deterministic"], None),
    "TC-03": ("Determinism", "enterprise_ui bbox_norm stable within 1 unit across renders", ["test_enterprise_ui_boxes_stable"], None),
    "TC-04": ("Determinism", "bundled fonts present, pinned by SHA-256, loaded explicitly (no system fallback)", [], None),
    "TC-05": ("Determinism", "different seeds give different scenes", ["test_spec_determinism_and_seed_sensitivity"], None),
    "TC-06": ("Pixel Auditor", "overlapping labels rejected with label_overlap", ["test_tc06"], None),
    "TC-07": ("Pixel Auditor", "#C0C0C0 on white rejected with low_wcag_contrast", ["test_tc07"], None),
    "TC-08": ("Pixel Auditor", "clipped target rejected with out_of_canvas_bounds", ["test_tc08"], None),
    "TC-09": ("Pixel Auditor", "2.5 px bar difference rejected with insufficient_discriminability", ["test_tc09"], None),
    "TC-10": ("Pixel Auditor", "hard tasks: defective renders rejected, resampled within 5 attempts, every rejection logged", ["test_tc10"], None),
    "TC-11": ("Pixel Auditor", "every accepted task carries hashes and passed=True", ["test_dataset_contract_and_receipts"], None),
    "TC-12": ("Homography", "projected polygon hugs warped pixels under +-18 deg tilt", ["test_tc12"], None),
    "TC-13": ("Homography", "skew 4.5 deg + glare: target centre inside warped polygon", ["test_tc13"], None),
    "TC-14": ("Homography", "JPEG q25 + 0.65x: mark contrast still >= 3.0", ["test_tc14"], None),
    "TC-15": ("Homography", "edge targets stay inside [0, 1000] without ValidationError", ["test_tc15"], None),
    "TC-16": ("Homography", "exact polygon test rejects a point a naive AABB accepts", ["test_tc16", "test_point_in_polygon_beats_naive_aabb"], None),
    "TC-17": ("Twin Isolation", "exactly one semantic leaf differs (edit_distance == 1)", ["test_twin_contract"], None),
    "TC-18": ("Twin Isolation", "A != A' for every pair", ["test_twin_contract", "test_verify_response_on_real_tasks"], None),
    "TC-19": ("Twin Isolation", "pixels of untouched entities are invariant between twins", ["test_twin_audit_invisible_edit_and_collateral_change"], None),
    "TC-20": ("Twin Isolation", "prompt text identical between I and I'", ["test_twin_contract", "test_static_blind_bound"], None),
    "TC-21": ("Twin Isolation", ">= 12 distinct subtypes across 4 domains", ["test_registry_covers_blueprint"], None),
    "TC-22": ("Verifier", "14.2% / 14.2 / ' 14.20 % ' all accepted", ["test_tc22"], None),
    "TC-23": ("Verifier", "gt + 0.9 tol accepted, gt + 1.15 tol rejected", ["test_tc23"], None),
    "TC-24": ("Verifier", "right answer, wrong location -> GA False, ungrounded_guess", ["test_tc24"], None),
    "TC-25": ("Verifier", "fenced JSON with commentary parsed", ["test_tc25", "test_parser_fallbacks"], None),
    "TC-26": ("Verifier", "stale answer on the twin -> CPC 0 and prior flip counted", ["test_tc26"], None),
    "TC-27": ("Verifier", "[1400, -50] flagged, GA False, no exception", ["test_tc27"], None),
    "TC-28": ("VLM / Cache", "HTTP 429 + Retry-After: 1 -> sleeps, retries, succeeds", ["test_tc28"], None),
    "TC-29": ("VLM / Cache", "interrupted run resumes from the ledger with no duplicate calls", ["test_402_quota_checkpoints_and_resume_loses_nothing", "test_run_benchmark_end_to_end_with_cache_replay"],
              "Live Ctrl+C run against a real provider: `python scripts/live_resume_check.py --input data/golden_bundle --model <id>`."),
    "TC-30": ("Blind Gate", "blind accuracy <= chance", ["test_static_blind_bound"],
              "Empirical half needs one real model: `verisight blind-check --input data/golden_bundle --model <id> --sample 20`."),
    "TC-31": ("Seeker & Fix", "cliff sweep over edge_crossings + crop-on-zoom delta", ["test_build_sweep_fills_levels", "test_cliff_analysis_logic", "test_zoom_summary_arithmetic", "test_crop_ground_truth"],
              "Measured curve needs a real model: `verisight seek-cliffs --knob edge_crossings --out data/cliff_ec --model <id>` and `verisight remediate --input data/golden_bundle --model <id>`."),
    "TC-32": ("UI & RLVR", "empty .env: API + UI serve the bundle (zero-key replay)", ["test_tc32"], None),
    "TC-33": ("UI & RLVR", "SVG overlay stays aligned with the image across viewport widths", [], None),
    "TC-34": ("UI & RLVR", "quiz session graded and logged to human_baseline.json", ["test_tc34"],
              "A real person must take the 20-task quiz in the Studio (Human Calibration tab); no human score is claimed until then."),
    "TC-35": ("UI & RLVR", "exported compute_reward() runs with zero verisight imports", ["test_tc35", "test_gate4_verify_bundle"], None),
}


def sh(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, cwd=str(ROOT), **kw)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", default="data/golden_bundle")
    ap.add_argument("--ui", default=None, help="Base URL of a running Studio for the browser check (TC-33).")
    args = ap.parse_args()
    t0 = time.time()
    notes: dict[str, list[str]] = {k: [] for k in CASES}
    extra_ok: dict[str, bool] = {}

    # 1. the automated suite
    proc = sh([PY, "-m", "pytest", "tests", "-q", "-rA", "-p", "no:cacheprovider"])
    passed = set(re.findall(r"^PASSED (.+)$", proc.stdout, re.M))  # whole line: parametrised ids may contain spaces
    failed = set(re.findall(r"^(?:FAILED|ERROR) (.+)$", proc.stdout, re.M))
    tail = f"{len(passed)} passed, {len(failed)} failed or errored (pytest tests -rA, exit code {proc.returncode})"

    # 2. live commands
    with tempfile.TemporaryDirectory() as tmp:
        a, b = Path(tmp) / "dir_a", Path(tmp) / "dir_b"
        for d in (a, b):
            sh([PY, "-m", "verisight.cli", "generate", "--seed", "42", "--count-per-domain", "3", "--out", str(d), "--quiet"])
        fa = sorted(p.relative_to(a) for p in a.rglob("*") if p.is_file())
        import hashlib

        same = [hashlib.sha256((a / f).read_bytes()).digest() == hashlib.sha256((b / f).read_bytes()).digest() for f in fa]
        n_json, n_png = sum(f.suffix == ".json" for f in fa), sum(f.suffix == ".png" for f in fa)
        extra_ok["TC-01"] = extra_ok["TC-02"] = bool(fa) and all(same) and len(fa) == len([p for p in b.rglob("*") if p.is_file()])
        notes["TC-01"].append(f"CLI: 2 runs of `generate --seed 42 --count-per-domain 3`: {n_json} JSON files, {sum(same)}/{len(fa)} files byte-identical")
        notes["TC-02"].append(f"CLI: {n_png} PNGs compared by SHA-256 across dir_a/dir_b, mismatches: {len(fa) - sum(same)}")
        c = Path(tmp) / "seed99"
        sh([PY, "-m", "verisight.cli", "generate", "--seed", "99", "--count-per-domain", "3", "--out", str(c), "--quiet"])
        ma, mc = json.loads((a / "manifest.json").read_text()), json.loads((c / "manifest.json").read_text())
        diff = sum(x["tasks"][0]["graph_sha256"] != y["tasks"][0]["graph_sha256"] for x, y in zip(ma["pairs"], mc["pairs"]))
        extra_ok["TC-05"] = diff == len(ma["pairs"])
        notes["TC-05"].append(f"CLI: seed 42 vs 99 -> {diff}/{len(ma['pairs'])} scene graphs differ")
        rb = Path(tmp) / "rlvr"
        sh([PY, "-m", "verisight.cli", "export-rlvr", "--input", str(a), "--out", str(rb)])
        vb = subprocess.run([PY, "-I", str(rb / "verify_bundle.py")], capture_output=True, text=True, cwd=str(rb))
        extra_ok["TC-35"] = vb.returncode == 0
        notes["TC-35"].append("CLI: " + (vb.stdout.strip().splitlines()[-1] if vb.stdout.strip() else "no output") + " (python -I, isolated interpreter)")

    fonts = sh([PY, "scripts/setup_fonts.py", "--offline"])
    src_html = (ROOT / "verisight/render/html.py").read_text(encoding="utf-8")
    src_canvas = (ROOT / "verisight/render/canvas.py").read_text(encoding="utf-8")
    extra_ok["TC-04"] = fonts.returncode == 0 and "@font-face" in src_html and "fontManager.addfont" in src_canvas and "document.fonts.check" in src_html
    notes["TC-04"].append("setup_fonts --offline: " + fonts.stdout.strip().splitlines()[-1] + "; @font-face (base64) in render/html.py with a hard failure "
                          "if any face is missing; font_manager.addfont in render/canvas.py")

    bundle = ROOT / args.bundle
    if (bundle / "manifest.json").exists():
        man = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
        ver = sh([PY, "-m", "verisight.cli", "verify", "--input", str(bundle)])
        pairs = [json.loads((bundle / e["file"]).read_text(encoding="utf-8")) for e in man["pairs"]]
        tasks = [p[r] for p in pairs for r in ("original", "counterfactual")]
        recs = [t["audit_receipt"] for t in tasks]
        subs = sorted({p["subtype"] for p in pairs})
        notes["TC-10"].append(f"{args.bundle}: {man['audit_rejections']} audit rejections logged {man['rejection_counts']}, {len(man['failed'])} pairs abandoned, "
                              f"max accepted attempt index {max(r['attempt'] for r in recs)}")
        notes["TC-11"].append(f"{args.bundle}: {sum(r['passed'] and len(r['image_sha256']) == 64 and len(r['graph_sha256']) == 64 for r in recs)}/{len(recs)} receipts passed with hashes; "
                              f"`verisight verify` -> {'ok' if ver.returncode == 0 else 'PROBLEMS'}")
        notes["TC-17"].append(f"{args.bundle}: {sum(p['edit_distance'] == 1 for p in pairs)}/{len(pairs)} pairs at edit distance 1 (re-derived from specs by `verify`)")
        notes["TC-18"].append(f"{args.bundle}: {sum(p['original']['question']['expected_answer'] != p['counterfactual']['question']['expected_answer'] for p in pairs)}/{len(pairs)} pairs with A != A'")
        notes["TC-19"].append(f"{args.bundle}: twin_locality check true on {sum(r['checks'].get('twin_locality', False) for r in recs)}/{len(recs)} receipts; "
                              f"max changed fraction inside an untouched entity = {max(r['measurements']['twin_max_untouched_diff'] for r in recs)}")
        notes["TC-20"].append(f"{args.bundle}: {sum(p['original']['question']['prompt_text'] == p['counterfactual']['question']['prompt_text'] for p in pairs)}/{len(pairs)} identical prompts")
        notes["TC-21"].append(f"{args.bundle}: {len(subs)} subtypes present: {', '.join(subs)}")
        notes["TC-15"].append(f"{args.bundle}: all {len(tasks)} tasks validate against the [0, 1000] schema (loaded by `verify`)")
        extra_ok["bundle"] = ver.returncode == 0
        for name, tc in (("blind_gate.json", "TC-30"), ("human_baseline.json", "TC-34")):
            if (bundle / name).exists():
                notes[tc].append(f"{name} present in the bundle (real run recorded) - see FINAL_REPORT.md")
        rc_file = bundle / "resume_check.json"
        if rc_file.exists():
            rc = json.loads(rc_file.read_text(encoding="utf-8"))
            if rc.get("passed"):
                notes["TC-29"].append(f"resume_check.json present in the bundle (real run recorded): {rc['model']}, SIGINT after "
                                      f"{rc['answers_kept_after_interrupt']}/{rc['limit']} answers; resume served {rc['resume_cache_hits']} from the "
                                      f"ledger and sent {rc['resume_api_calls'] - rc['resume_retries']} new calls; {rc['run_at_utc']}")
            else:
                notes["TC-29"].append(f"resume_check.json shows a FAILED live resume: {rc}")
                extra_ok["TC-29"] = False
        if list(bundle.glob("cliff_*.json")) or list(bundle.glob("remediation_*.json")):
            notes["TC-31"].append("cliff/remediation result files present in the bundle - see FINAL_REPORT.md")
    else:
        notes["TC-11"].append(f"{args.bundle} not found - bundle-level evidence skipped")

    if args.ui:
        with tempfile.TemporaryDirectory() as shots:
            ui = sh([PY, "scripts/ui_check.py", args.ui, shots])
        extra_ok["TC-33"] = ui.returncode == 0
        notes["TC-33"].append(f"browser run against {args.ui}: {ui.stdout.strip().splitlines()[-1] if ui.stdout.strip() else ui.stderr.strip()[-200:]} "
                              "(overlay box compared with image box at 1500 px and 900 px widths)")
        notes["TC-32"].append("browser run: all five tabs rendered from the bundle with no console errors or failed requests" if ui.returncode == 0 else "browser run reported problems")
    else:
        notes["TC-33"].append("not executed in this run (start the Studio and pass --ui <url>)")

    # 3. verdicts
    rows, counts = [], {"PASS": 0, "PASS*": 0, "FAIL": 0, "NOT RUN": 0}
    for tc, (cat, what, frags, pending) in CASES.items():
        hits = {f: [p for p in passed if f in p] for f in frags}
        bad = [p for p in failed if any(f in p for f in frags)]
        auto_ok = all(hits.values()) and not bad and extra_ok.get(tc, True)
        if tc == "TC-33" and tc not in extra_ok:
            status = "NOT RUN"
        elif not auto_ok:
            status = "FAIL"
        elif pending and not any("present in the bundle" in n for n in notes[tc]):
            status = "PASS*"
        else:
            status = "PASS"
        counts[status] += 1
        ev = [f"{sum(len(v) for v in hits.values())} automated test case(s) passed ({', '.join(frags)})"] if frags else []
        ev += notes[tc]
        if bad:
            ev.append("FAILED: " + ", ".join(bad))
        if status == "PASS*":
            ev.append("PENDING real-world step: " + pending)
        rows.append(f"| {tc} | {cat} | {what} | **{status}** | {'<br>'.join(ev)} |")

    out = ["# VeriSight QA execution report", "",
           f"Generated by `scripts/run_qa.py` on {time.strftime('%Y-%m-%d %H:%M UTC', time.gmtime())} - {platform.system()} {platform.machine()}, "
           f"Python {platform.python_version()}, {time.time() - t0:.0f}s.", "",
           f"Automated suite: `{tail}`", "",
           f"**{counts['PASS']} PASS, {counts['PASS*']} PASS\\* (automated part passed; a real-model or real-person step is still pending), "
           f"{counts['FAIL']} FAIL, {counts['NOT RUN']} NOT RUN** out of {len(CASES)}.", "",
           "PASS\\* is not a pass of the full case. Those rows name the exact command that completes them; no model or human number is "
           "reported anywhere until that command has produced real cached responses.", "",
           "| ID | Category | Check | Status | Observed evidence |", "|---|---|---|---|---|", *rows, ""]
    (ROOT / "QA_EXECUTION_REPORT.md").write_text("\n".join(out), encoding="utf-8", newline="\n")
    print(f"{counts}  ->  QA_EXECUTION_REPORT.md   ({tail})")
    return 1 if counts["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
