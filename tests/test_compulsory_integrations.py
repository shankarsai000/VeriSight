"""Verification tests for compulsory open-source library integrations (click, zod, jsoncpp)."""
from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from verisight.tools.bundle_cli import cli
from verisight.verification.jsoncpp_bridge import verify_bundle_jsoncpp

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "data" / "golden_bundle"


def test_click_bundle_cli_summary_and_check_twins():
    runner = CliRunner()

    res_sum = runner.invoke(cli, ["summary", "--input", str(GOLDEN)])
    assert res_sum.exit_code == 0, res_sum.output
    assert "pairs" in res_sum.output and "100" in res_sum.output
    assert "tasks" in res_sum.output and "200" in res_sum.output

    res_chk = runner.invoke(cli, ["check-twins", "--input", str(GOLDEN)])
    assert res_chk.exit_code == 0, res_chk.output
    assert "100 twin pairs (200 tasks)" in res_chk.output


def test_jsoncpp_verifier_source_and_bridge():
    cmake = (ROOT / "native" / "jsoncpp_verifier" / "CMakeLists.txt").read_text(encoding="utf-8")
    cpp = (ROOT / "native" / "jsoncpp_verifier" / "main.cpp").read_text(encoding="utf-8")
    assert "open-source-parsers/jsoncpp" in cmake
    assert "#include <json/json.h>" in cpp
    assert "Json::CharReaderBuilder" in cpp

    rep = verify_bundle_jsoncpp(GOLDEN)
    assert rep["parser"] == "open-source-parsers/jsoncpp"
    if rep["available"]:
        assert rep["ok"] is True
        assert rep["n_pairs"] == 100
        assert rep["n_tasks"] == 200
    else:
        assert "cmake" in rep["build_cmd"]


def test_zod_ui_schemas_present():
    pkg = json.loads((ROOT / "ui" / "package.json").read_text(encoding="utf-8"))
    assert "zod" in pkg.get("dependencies", {})

    schemas_ts = (ROOT / "ui" / "src" / "schemas.ts").read_text(encoding="utf-8")
    api_ts = (ROOT / "ui" / "src" / "api.ts").read_text(encoding="utf-8")
    assert 'from "zod"' in schemas_ts
    assert "parseApiResponse" in api_ts
