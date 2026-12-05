"""Zero-key bundle inspection CLI powered directly by ``pallets/click``."""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import click


@click.group(help="VeriSight zero-key bundle inspector powered by pallets/click.")
def cli() -> None:
    """Entry point for ``verisight-inspect``."""


@cli.command()
@click.option(
    "--input",
    "input_dir",
    required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Dataset directory containing manifest.json.",
)
def summary(input_dir: Path) -> None:
    """Summarize dataset counts, Merkle root, audit rejections, and domain/tier breakdown."""
    manifest_path = input_dir / "manifest.json"
    if not manifest_path.is_file():
        click.secho(f"Missing manifest.json in {input_dir}", fg="red", err=True)
        sys.exit(1)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pairs = manifest.get("pairs", [])
    domains = Counter(p.get("domain", "unknown") for p in pairs)
    tiers = Counter(p.get("tier", "unknown") for p in pairs)

    click.secho(f"VeriSight Bundle: {input_dir.name}", fg="cyan", bold=True)
    click.echo(f"  pairs            : {manifest.get('n_pairs', len(pairs))}")
    click.echo(f"  tasks            : {manifest.get('n_tasks', len(pairs) * 2)}")
    click.echo(f"  audit_rejections : {manifest.get('audit_rejections', 0)}")
    click.echo(f"  merkle_root      : {manifest.get('merkle_root', 'n/a')}")
    click.echo(f"  domains          : {dict(sorted(domains.items()))}")
    click.echo(f"  tiers            : {dict(sorted(tiers.items()))}")


@cli.command("check-twins")
@click.option(
    "--input",
    "input_dir",
    required=True,
    type=click.Path(exists=True, file_okay=False, path_type=Path),
    help="Dataset directory containing manifest.json and pairs/*.json.",
)
@click.option(
    "--native",
    is_flag=True,
    default=False,
    help="Also run the C++ open-source-parsers/jsoncpp structural verifier if built.",
)
def check_twins(input_dir: Path, native: bool) -> None:
    """Validate counterfactual twin invariants across pairs/*.json."""
    manifest_path = input_dir / "manifest.json"
    if not manifest_path.is_file():
        click.secho(f"Missing manifest.json in {input_dir}", fg="red", err=True)
        sys.exit(1)

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest.get("pairs", [])
    problems: list[str] = []

    for entry in entries:
        pair_file = input_dir / entry.get("file", "")
        pair_id = entry.get("pair_id", str(pair_file))
        if not pair_file.is_file():
            problems.append(f"{pair_id}: missing pair file {pair_file}")
            continue
        data = json.loads(pair_file.read_text(encoding="utf-8"))
        if data.get("edit_distance") != 1:
            problems.append(f"{pair_id}: edit_distance={data.get('edit_distance')} != 1")
        orig = data.get("original", {})
        cf = data.get("counterfactual", {})
        oq = orig.get("question", {})
        cq = cf.get("question", {})
        if oq.get("prompt_text") != cq.get("prompt_text"):
            problems.append(f"{pair_id}: prompt_text differs between twins")
        if oq.get("expected_answer") == cq.get("expected_answer"):
            problems.append(f"{pair_id}: expected_answer identical between twins")
        if not orig.get("audit_receipt", {}).get("passed", False):
            problems.append(f"{pair_id}: original audit_receipt.passed is False")
        if not cf.get("audit_receipt", {}).get("passed", False):
            problems.append(f"{pair_id}: counterfactual audit_receipt.passed is False")

    if native:
        from verisight.verification.jsoncpp_bridge import verify_bundle_jsoncpp

        native_rep = verify_bundle_jsoncpp(input_dir)
        if native_rep.get("available"):
            click.echo(f"jsoncpp native check: ok={native_rep.get('ok')} pairs={native_rep.get('n_pairs')}")
            if not native_rep.get("ok"):
                problems.extend(native_rep.get("problems", ["jsoncpp native verifier failed"]))
        else:
            click.secho(
                f"jsoncpp native binary not built yet (build with: {native_rep.get('build_cmd')})",
                fg="yellow",
            )

    if problems:
        for prob in problems[:20]:
            click.secho(f"FAIL: {prob}", fg="red", err=True)
        click.secho(f"Checked {len(entries)} pairs: {len(problems)} problem(s) found.", fg="red", err=True)
        sys.exit(1)

    click.secho(f"OK: {len(entries)} twin pairs ({len(entries) * 2} tasks) passed all invariants.", fg="green")


if __name__ == "__main__":
    cli()
