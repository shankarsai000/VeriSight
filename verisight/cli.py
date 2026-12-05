"""`verisight` command line."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import click
import typer

app = typer.Typer(add_completion=False, no_args_is_help=True, help="VeriSight - deterministic counterfactual visual task factory.")


def _csv(v: Optional[str]) -> Optional[list[str]]:
    return [x.strip() for x in v.split(",") if x.strip()] if v else None


@app.command()
def generate(
    out: Path = typer.Option(..., help="Output dataset directory."),
    count_per_domain: int = typer.Option(5, help="Twin pairs per domain."),
    seed: int = typer.Option(42),
    realism: str = typer.Option("clean", help="clean | phone_capture | scan_print | glare_jpeg | enterprise_mix"),
    strength: float = typer.Option(1.0, help="Realism strength multiplier (0-2)."),
    domains: Optional[str] = typer.Option(None, help="Comma-separated subset of domains."),
    tiers: Optional[str] = typer.Option(None, help="Comma-separated subset of tiers."),
    subtypes: Optional[str] = typer.Option(None, help="Comma-separated subset of subtypes."),
    quiet: bool = typer.Option(False),
):
    """Compile audited counterfactual twin pairs (zero LLM calls)."""
    from verisight.core.schema import RealismConfig
    from verisight.factory import generate_dataset

    man = generate_dataset(out, seed, count_per_domain, RealismConfig(preset=realism, strength=strength), _csv(domains),
                           _csv(tiers), _csv(subtypes), progress=None if quiet else typer.echo)
    typer.echo(f"\n{man['n_pairs']} pairs / {man['n_tasks']} images -> {out}   audit rejections (resampled): "
               f"{man['audit_rejections']} {man['rejection_counts']}   failed: {len(man['failed'])}\nmerkle_root {man['merkle_root']}")
    if man["failed"]:
        raise typer.Exit(1)


@app.command()
def canary(input: Path = typer.Option(..., help="Dataset directory."), out: Optional[Path] = typer.Option(None),
           limit: int = typer.Option(0, help="Only the first N pairs (0 = all).")):
    """Build the visual inspection sheet with ground-truth overlays."""
    from verisight.canary import build_canary_sheet

    path = build_canary_sheet(input, out or (input / "canary_sheet.html"), limit)
    typer.echo(f"canary sheet -> {path}")


@app.command()
def verify(input: Path = typer.Option(..., help="Dataset directory.")):
    """Re-verify a dataset from its files: hashes, seals, Merkle root, answers re-derived from specs."""
    from verisight.factory import verify_dataset

    rep = verify_dataset(input)
    typer.echo(json.dumps({k: v for k, v in rep.items() if k != "problems"}, indent=1))
    for p in rep["problems"]:
        click.secho(f"PROBLEM {p}", fg="red", err=True)
    if not rep["ok"]:
        raise typer.Exit(1)
    click.secho(f"VERIFIED: {rep['n_pairs']} pairs ok", fg="green")


def _load_env() -> None:
    from dotenv import load_dotenv

    load_dotenv(Path.cwd() / ".env")


def _summary_line(model: str, s: dict) -> str:
    o = s["scopes"].get("overall")
    if not o:
        return f"{model:48s} no graded responses (missing pairs: {s['pairs_missing']})"

    def f(k: str) -> str:
        r = o[k]
        return f"{k} {r['rate']:.1%} [{r['ci95'][0]:.0%},{r['ci95'][1]:.0%}]"

    return (f"{model:48s} n={o['n_tasks']:3d}  {f('AA')}  {f('GA')}  {f('JGA')}  {f('CPC')}  {f('PFR')}"
            + (f"  (pairs missing: {s['pairs_missing']})" if s["pairs_missing"] else ""))


@app.command()
def benchmark(
    input: Path = typer.Option(..., help="Dataset directory."),
    models: str = typer.Option(..., help="Comma-separated model ids (or provider:model)."),
    limit: int = typer.Option(0, help="Only the first N tasks (0 = all)."),
    cache: Optional[Path] = typer.Option(None, help="Response ledger (default: <input>/cache.db)."),
    resume: bool = typer.Option(False, "--resume", help="Accepted for symmetry: runs are always resumable from the ledger."),
):
    """Run real VLMs over a dataset through the cached, rate-limited client, then grade symbolically."""
    from verisight.eval import cache as C
    from verisight.eval.runner import collect_verdicts, run_benchmark
    from verisight.factory import load_pairs
    from verisight.verification.answer_verifier import summarize

    _load_env()
    pairs = load_pairs(input)
    model_list = _csv(models) or []
    cache_path = cache or (input / "cache.db")
    stats = run_benchmark(input, pairs, model_list, cache_path, limit)
    typer.echo(f"calls: {stats.api_calls} api, {stats.cache_hits} cache hits, {stats.ok} ok, {stats.errors} errors, "
               f"{stats.pending_quota} pending quota, {stats.retries} retries in {stats.elapsed_s:.3f}s")
    ledger = C.ResponseCache(cache_path)
    try:
        if stats.errors:
            for row in ledger.db.execute("SELECT model_id, http_status, error, COUNT(*) FROM responses WHERE status='ERROR' "
                                         "GROUP BY model_id, http_status, substr(error,1,120)").fetchall():
                typer.echo(f"  ERROR x{row[3]} {row[0]} http={row[1]} {str(row[2])[:160]}")
        for m in model_list:
            typer.echo(_summary_line(m, summarize(pairs, collect_verdicts(pairs, ledger, m))))
    finally:
        ledger.close()
    if stats.pending_quota:
        lim = f" --limit {limit}" if limit else ""
        typer.echo(f"\nQuota exhausted for: {', '.join(stats.exhausted) or 'provider'}. {stats.pending_quota} calls are marked "
                   f"PENDING_QUOTA; nothing completed was lost. Resume when the quota resets:\n"
                   f"  verisight benchmark --input {input} --models {models}{lim} --resume")


@app.command("blind-check")
def blind_check(
    input: Path = typer.Option(..., help="Dataset directory."),
    model: Optional[str] = typer.Option(None, help="Model for the empirical gate; omit for the static proof only."),
    sample: int = typer.Option(16, help="Number of questions to ask against the blank image (0 = every task, both twins)."),
    mode: str = typer.Option("grey", help="grey (#808080) or noise."),
    cache: Optional[Path] = typer.Option(None),
):
    """Blind prior gate: static twin bound, plus (with --model) real answers to a blank image."""
    import asyncio

    from verisight.eval import cache as C
    from verisight.eval.runner import Job, VlmClient, run_jobs
    from verisight.factory import load_pairs
    from verisight.verification import blind_gate as bg

    _load_env()
    pairs = load_pairs(input)
    static = bg.static_bound(pairs)
    typer.echo(f"static bound: ok={static['ok']}  pairs={static['n_pairs']}  blind CPC upper bound={static['blind_cpc_upper_bound']}  "
               f"blind AA upper bound={static['blind_aa_upper_bound']}")
    for v in static["violations"]:
        typer.echo(f"  VIOLATION {v}")
    if not static["ok"]:
        raise typer.Exit(1)
    if not model:
        return
    if sample <= 0:
        # Exhaustive mode: both twins of every pair. Twins share prompt and blank image, hence one cache key and one
        # call per pair - and a deterministic blind model can be right on at most one twin.
        tasks = [t for p in pairs for t in (p.original, p.counterfactual)]
    else:
        tasks = [p.original if i % 2 == 0 else p.counterfactual for i, p in enumerate(pairs)]
        step = max(1, len(tasks) // sample)
        tasks = tasks[::step][:sample]
    ledger = C.ResponseCache(cache or (input / "cache.db"))

    async def go():
        client = VlmClient(ledger)
        try:
            jobs = []
            for t in tasks:
                png = bg.blank_png(t.scene_graph.canvas_width, t.scene_graph.canvas_height, mode, seed=0)
                jobs.append(Job(model, t.question.prompt_text, bg.blank_sha(png), lambda b=png: b, t.task_id, f"blind:{mode}"))
            recs = await run_jobs(client, jobs)
        finally:
            await client.aclose()
        return recs, client.stats

    try:
        recs, stats = asyncio.run(go())
    finally:
        ledger.close()
    raw = {t.task_id: r.raw_text for t, r in zip(tasks, recs) if r.status == C.OK}
    rep = bg.evaluate_blind(tasks, raw)
    typer.echo(f"calls: {stats.api_calls} api, {stats.cache_hits} cache hits, {stats.errors} errors, {stats.pending_quota} pending quota")
    typer.echo(json.dumps(rep, indent=1))
    if rep["n"]:  # persist next to the dataset so the report can include it
        f = input / "blind_gate.json"
        runs = [r for r in (json.loads(f.read_text(encoding="utf-8")) if f.exists() else [])
                if (r.get("model"), r.get("mode")) != (model, mode)]
        f.write_text(json.dumps(runs + [dict(rep, model=model, mode=mode)], indent=1), encoding="utf-8")
    if rep["n"] == 0:
        typer.echo("no blind responses obtained - gate NOT evaluated")
        raise typer.Exit(2)
    if not rep["passed"]:
        raise typer.Exit(1)


@app.command()
def providers(probe: bool = typer.Option(False, help="Query each configured provider for the models it serves right now.")):
    """Show which zero-cost providers are configured and (with --probe) which vision models are live."""
    import httpx

    from verisight.eval import providers as P

    _load_env()
    for p in P.PROVIDERS.values():
        typer.echo(f"{p.name:11s} key={'set' if p.available() else 'MISSING ' + str(p.env_key):24s} rpm={p.rpm:<4d} rpd={p.rpd:<10d} "
                   f"defaults: {', '.join(p.models)}")
        if not (probe and p.available()):
            continue
        try:
            if p.kind == "openai":
                r = httpx.get(f"{p.base_url}/models", headers={"Authorization": f"Bearer {p.api_key()}"}, timeout=30)
                items = r.json().get("data", []) if r.status_code == 200 else []
                live = []
                for it in items:
                    mods = (it.get("architecture") or {}).get("input_modalities") or []
                    free = str((it.get("pricing") or {}).get("prompt", "")) in ("0", "0.0") or str(it.get("id", "")).endswith(":free")
                    if p.name != "openrouter" or ("image" in mods and free):
                        live.append(it.get("id") or it.get("name"))
            elif p.kind == "gemini":
                r = httpx.get(f"{p.base_url}/models", headers={"x-goog-api-key": p.api_key()}, timeout=30)
                live = [m["name"].split("/")[-1] for m in r.json().get("models", [])] if r.status_code == 200 else []
            else:
                r = httpx.get(f"{p.base_url.rstrip('/')}/api/tags", timeout=10)
                live = [m["name"] for m in r.json().get("models", [])] if r.status_code == 200 else []
            typer.echo(f"   live (HTTP {r.status_code}, {len(live)}): {', '.join(sorted(str(x) for x in live)[:60])}")
        except Exception as ex:  # noqa: BLE001 - a probe must never crash the listing
            typer.echo(f"   probe failed: {type(ex).__name__}: {ex}")


def _slug(model: str) -> str:
    import re

    return re.sub(r"[^A-Za-z0-9]+", "-", model).strip("-")


@app.command("export-rlvr")
def export_rlvr_cmd(input: Path = typer.Option(..., help="Dataset directory."), out: Path = typer.Option(..., help="Bundle directory.")):
    """Export a self-contained RLVR training bundle (JSONL + images + standalone compute_reward.py)."""
    from verisight.exporters.rlvr_exporter import export_rlvr
    from verisight.factory import load_pairs

    info = export_rlvr(input, load_pairs(input), out)
    typer.echo(f"{info['n_tasks']} tasks / {info['n_pairs']} pairs -> {out}\nself-test: python {out / 'verify_bundle.py'}")


@app.command()
def diversity(input: Path = typer.Option(..., help="Dataset directory.")):
    """Structural + perceptual variation report."""
    from verisight.factory import load_pairs
    from verisight.seeker.diversity import diversity_report

    typer.echo(json.dumps(diversity_report(input, load_pairs(input)), indent=1))


@app.command()
def report(input: Path = typer.Option(..., help="Dataset directory."), out: Optional[Path] = typer.Option(None),
           cache: Optional[Path] = typer.Option(None)):
    """Markdown + HTML + JSON evaluation report from stored artefacts only."""
    from verisight.exporters.report_generator import write_report
    from verisight.factory import load_pairs

    out = out or (input / "FINAL_REPORT.md")
    res = write_report(input, load_pairs(input), out, cache)
    typer.echo(f"report -> {out} (+ .html, results.json); models with real cached results: {sorted(res['models']) or 'none yet'}")


@app.command("seek-cliffs")
def seek_cliffs(
    knob: str = typer.Option(..., help="perspective_tilt | edge_crossings | clutter_count | occlusion_count"),
    out: Path = typer.Option(..., help="Sweep dataset directory."),
    model: Optional[str] = typer.Option(None, help="Evaluate the sweep with this model (real calls, cached)."),
    per_level: int = typer.Option(6, help="Twin pairs per level."),
    seed: int = typer.Option(7),
    save_to: Optional[Path] = typer.Option(None, help="Also write cliff_<knob>_<model>.json into this dataset dir (for its report)."),
):
    """Sweep one difficulty knob and locate the accuracy collapse point."""
    from verisight.eval import cache as C
    from verisight.eval.runner import collect_verdicts, run_benchmark
    from verisight.factory import load_manifest, load_pairs
    from verisight.seeker import cliff_finder as cf

    _load_env()
    if not (out / "manifest.json").exists():
        man = cf.build_sweep(knob, out, per_level, seed, progress=typer.echo)
    else:
        man = load_manifest(out)
        typer.echo(f"reusing existing sweep in {out}")
    per: dict = {}
    for e in man["pairs"]:
        per[e["level"]] = per.get(e["level"], 0) + 1
    typer.echo(f"sweep {knob}: pairs per level {per}; auditor refused {len(man['failed'])}")
    if not model:
        return
    pairs = load_pairs(out)
    stats = run_benchmark(out, pairs, [model], out / "cache.db")
    typer.echo(f"calls: {stats.api_calls} api, {stats.cache_hits} cache hits, {stats.errors} errors, {stats.pending_quota} pending quota")
    ledger = C.ResponseCache(out / "cache.db")
    try:
        res = cf.analyze(man, pairs, collect_verdicts(pairs, ledger, model))
    finally:
        ledger.close()
    res["model"] = model
    for d in {out, save_to or out}:
        (d / f"cliff_{knob}_{_slug(model)}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    for r in res["curve"]:
        j = r.get("JGA")
        typer.echo(f"  level {r['level']:>6}: " + (f"JGA {j['rate']:.1%} [{j['ci95'][0]:.0%},{j['ci95'][1]:.0%}] n={j['n']}" if j else "no responses"))
    typer.echo(f"cliff level: {res['cliff_level'] or 'none detected'}; monotone: {res['monotone_non_increasing']}")


@app.command()
def remediate(
    input: Path = typer.Option(..., help="Dataset directory."),
    model: str = typer.Option(...),
    limit: int = typer.Option(0),
    oracle: bool = typer.Option(False, help="Crop around the ground-truth target instead (upper bound; leaks location)."),
    all_tasks: bool = typer.Option(False, help="Zoom on every task, not only turn-1 failures."),
):
    """2-turn crop-on-zoom: does magnifying the region the model pointed at recover accuracy?"""
    from verisight.factory import load_pairs
    from verisight.seeker.remediation import run_remediation

    _load_env()
    res = run_remediation(input, load_pairs(input), model, input / "cache.db", limit, oracle, not all_tasks)
    (input / f"remediation_{res['mode']}_{_slug(model)}.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    if res["n"] == 0:
        typer.echo("no eligible tasks with a real turn-1 response - nothing measured")
        raise typer.Exit(2)
    typer.echo(f"{res['mode']} crop on {res['n']} tasks ({res['zoomed']} zoomed): JGA {res['turn1_JGA']['rate']:.1%} -> "
               f"{res['turn2_JGA']['rate']:.1%} (delta {res['delta_zoom_JGA']:+.1%}); recovered {res['recovered']}, regressed {res['regressed']}")


@app.command()
def serve(port: int = typer.Option(8000), host: str = typer.Option("127.0.0.1"),
          bundle: Optional[Path] = typer.Option(None, help="Dataset to serve (default: data/golden_bundle).")):
    """Start the Diagnostic Studio API (and the built UI, if ui/dist exists)."""
    import os

    import uvicorn

    if bundle:
        os.environ["VERISIGHT_BUNDLE"] = str(bundle)
    uvicorn.run("verisight.api.server:app", host=host, port=port)


if __name__ == "__main__":
    app()
