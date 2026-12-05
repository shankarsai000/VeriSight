"""VeriSight reward core - deterministic, zero-dependency grading of a model response.

This single file is the whole verifier: standard library only, no LLM, no network.
It is imported by the VeriSight package AND copied verbatim into every exported RLVR
bundle as `compute_reward.py`, so the benchmark and any downstream RL trainer grade
with byte-identical logic.

    compute_reward(prediction, ground_truth) -> dict with reward in {0.0, 0.5, 1.0}

`prediction` is the raw model output (string) or an already-parsed dict.
`ground_truth` is a task's question record (see GROUND_TRUTH_KEYS).

Scoring (Joint Grounded Accuracy):
    AA  answer accuracy      canonicalised symbolic match / numeric within tolerance
    GA  grounding accuracy   evidence_point inside target_polygon_norm ([0, 1000] space)
    JGA = AA and GA          -> reward 1.0
    AA only ("ungrounded guess") -> reward `partial` (default 0.0; 0.5 for shaped RL)
"""
from __future__ import annotations

import ast
import json
import math
import re

REWARD_CORE_VERSION = "1.0.0"
GA_MARGIN_NORM = 12.0
GROUND_TRUTH_KEYS = ("answer_type", "expected_answer", "acceptable_aliases", "numeric_value", "numeric_tolerance", "unit",
                     "target_polygon_norm", "answer_space")

_TRUE = {"yes", "y", "true", "on", "enabled", "enable", "active", "checked", "1"}
_FALSE = {"no", "n", "false", "off", "disabled", "disable", "inactive", "unchecked", "0"}
_NUM = re.compile(r"[-+]?(?:\d{1,3}(?:,\d{3})+|\d+)?(?:\.\d+)?(?:[eE][-+]?\d+)?")


# ----------------------------------------------------------------------------- parsing
def extract_json(text):
    """Best-effort extraction of the first JSON object from a model response.
    Handles markdown fences, leading/trailing commentary, single quotes and trailing commas."""
    if isinstance(text, dict):
        return text
    if not isinstance(text, str):
        return None
    s = text.strip()
    s = re.sub(r"```[a-zA-Z0-9_-]*", "", s).replace("```", "")
    start = s.find("{")
    while start != -1:
        depth, in_str, esc, quote = 0, False, False, ""
        for i in range(start, len(s)):
            ch = s[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == quote:
                    in_str = False
            elif ch in "\"'":
                in_str, quote = True, ch
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    cand = s[start:i + 1]
                    for attempt in (cand, re.sub(r",\s*([}\]])", r"\1", cand)):
                        try:
                            obj = json.loads(attempt)
                            if isinstance(obj, dict):
                                return obj
                        except (ValueError, TypeError):
                            pass
                        try:
                            obj = ast.literal_eval(attempt.replace("true", "True").replace("false", "False").replace("null", "None"))
                            if isinstance(obj, dict):
                                return obj
                        except (ValueError, SyntaxError, TypeError, MemoryError, RecursionError):
                            pass
                    break
        start = s.find("{", start + 1)
    # last resort: pull the two fields out with regexes
    m_ans = re.search(r"[\"']?answer[\"']?\s*[:=]\s*(\"[^\"]*\"|'[^']*'|[^,\n}]+)", s)
    m_pt = re.search(r"[\"']?evidence_point[\"']?\s*[:=]\s*[\[(]\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*[\])]", s)
    if m_ans:
        out = {"answer": m_ans.group(1).strip().strip("\"'")}
        if m_pt:
            out["evidence_point"] = [float(m_pt.group(1)), float(m_pt.group(2))]
        return out
    return None


def parse_point(v):
    """-> (x, y) floats or None. Accepts [x, y], (x, y), {"x":..,"y":..}, "[x, y]"."""
    if isinstance(v, str):
        m = re.findall(r"-?\d+(?:\.\d+)?", v)
        v = [float(t) for t in m] if len(m) == 2 else None
    if isinstance(v, dict):
        v = [v.get("x"), v.get("y")]
    if isinstance(v, (list, tuple)) and len(v) == 2:
        try:
            x, y = float(v[0]), float(v[1])
        except (TypeError, ValueError):
            return None
        if math.isfinite(x) and math.isfinite(y):
            return x, y
    return None


def parse_number(v, unit=None):
    """-> float or None. Understands 1,420.50 / (1,420.50) / -3.5 / 14.2% / $9.20 / "about 37 ms" / unicode minus."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v) if math.isfinite(float(v)) else None
    if not isinstance(v, str):
        return None
    s = v.strip().replace("−", "-").replace("–", "-").replace(" ", " ")
    neg_paren = bool(re.search(r"\(\s*[$€£₹]?\s*[\d.,]+\s*%?\s*\)", s))
    cands = [m.group(0) for m in _NUM.finditer(s) if re.search(r"\d", m.group(0))]
    if len(cands) != 1:
        # several numbers: only acceptable if they are all the same value (e.g. "37 (37 ms)")
        vals = set()
        for c in cands:
            try:
                vals.add(float(c.replace(",", "")))
            except ValueError:
                return None
        if len(vals) != 1:
            return None
        cands = [cands[0]]
    try:
        val = float(cands[0].replace(",", ""))
    except ValueError:
        return None
    if neg_paren and val > 0:
        val = -val
    return val


def canon_text(v):
    s = str(v).casefold().replace("’", "'")
    s = re.sub(r"[\"'`*_]", "", s)
    s = re.sub(r"[^\w\s\-+./%]", " ", s)
    s = re.sub(r"\s+", " ", s).strip().strip(".")
    return s


def canon_bool(v):
    if isinstance(v, bool):
        return "yes" if v else "no"
    s = canon_text(v)
    first = s.split(" ")[0] if s else ""
    if s in _TRUE or first in _TRUE:
        return "yes"
    if s in _FALSE or first in _FALSE:
        return "no"
    return None


def canon_list(v):
    if isinstance(v, (list, tuple)):
        items = list(v)
    else:
        items = re.split(r"\s*(?:,|;|->|→|>|\bthen\b|\n)\s*", str(v))
    return [canon_text(i) for i in items if canon_text(i)]


# ----------------------------------------------------------------------------- geometry
def point_in_polygon(x, y, poly):
    """Ray casting in normalized space; boundary points count as inside."""
    n = len(poly)
    if n < 3:
        return False
    inside = False
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        cross = (bx - ax) * (y - ay) - (by - ay) * (x - ax)
        if abs(cross) < 1e-9 and min(ax, bx) - 1e-9 <= x <= max(ax, bx) + 1e-9 and min(ay, by) - 1e-9 <= y <= max(ay, by) + 1e-9:
            return True
        if (ay > y) != (by > y):
            if x < ax + (y - ay) * (bx - ax) / (by - ay):
                inside = not inside
    return inside


def point_polygon_distance(x, y, poly):
    if point_in_polygon(x, y, poly):
        return 0.0
    best = float("inf")
    n = len(poly)
    for i in range(n):
        ax, ay = poly[i]
        bx, by = poly[(i + 1) % n]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L2))
        best = min(best, math.hypot(x - (ax + t * dx), y - (ay + t * dy)))
    return best


# ----------------------------------------------------------------------------- grading
def canonical_answer(answer, gt):
    """Canonical string form of a predicted answer for this question (None if uninterpretable)."""
    at = gt["answer_type"]
    if answer is None:
        return None
    if at == "numeric_tolerance":
        n = parse_number(answer, gt.get("unit"))
        return None if n is None else repr(round(n, 6))
    if at == "boolean":
        return canon_bool(answer)
    if at == "ordered_list":
        return " > ".join(canon_list(answer))
    return canon_text(answer)


def answer_matches(answer, gt):
    at = gt["answer_type"]
    if answer is None:
        return False
    if at == "numeric_tolerance":
        pred = parse_number(answer, gt.get("unit"))
        if pred is None or gt.get("numeric_value") is None:
            return False
        want, tol = float(gt["numeric_value"]), float(gt.get("numeric_tolerance") or 0.0)
        slack = tol + 1e-9 * max(1.0, abs(want))
        if abs(pred - want) <= slack:
            return True
        # "0.142" for 14.2 %: accepted only when the unit is a percentage, the reply carries no % sign,
        # and the fraction reading is unambiguous (|pred| <= 1 < |want|).
        if gt.get("unit") == "%" and isinstance(answer, (str, int, float)) and "%" not in str(answer):
            if abs(pred) <= 1.0 < abs(want) and abs(pred * 100.0 - want) <= slack:
                return True
        return False
    if at == "boolean":
        return canon_bool(answer) is not None and canon_bool(answer) == canon_bool(gt["expected_answer"])
    if at == "ordered_list":
        return canon_list(answer) == canon_list(gt["expected_answer"])
    pred = canon_text(answer)
    accepted = {canon_text(gt["expected_answer"])} | {canon_text(a) for a in gt.get("acceptable_aliases") or []}
    if pred in accepted:
        return True
    space = [canon_text(a) for a in gt.get("answer_space") or []]
    if space:
        # A wordier reply ("the Volans panel") counts only if it names exactly one option of the closed set.
        named = [a for a in space if re.search(r"(?<![\w-])" + re.escape(a) + r"(?![\w-])", pred)]
        return len(named) == 1 and named[0] in accepted
    return False


def grade(prediction, gt, ga_margin=GA_MARGIN_NORM):
    """Full verdict for one response. Never raises on malformed model output."""
    out = {"parse_ok": False, "answer_raw": None, "answer_canonical": None, "evidence_point": None, "confidence": None,
           "aa": False, "ga_strict": False, "ga_margin": False, "jga": False, "grounding_distance_norm": None, "flags": []}
    obj = extract_json(prediction)
    if obj is None:
        out["flags"].append("parse_error")
        return out
    out["parse_ok"] = True
    ans = obj.get("answer")
    if ans is None or (isinstance(ans, str) and not ans.strip()):
        out["flags"].append("missing_answer")
    else:
        out["answer_raw"] = ans if isinstance(ans, str) else json.dumps(ans)
        out["answer_canonical"] = canonical_answer(ans, gt)
        out["aa"] = bool(answer_matches(ans, gt))
    conf = obj.get("confidence")
    if isinstance(conf, (int, float)) and not isinstance(conf, bool) and math.isfinite(float(conf)):
        out["confidence"] = min(1.0, max(0.0, float(conf)))
    pt = parse_point(obj.get("evidence_point"))
    if pt is None:
        out["flags"].append("missing_evidence")
    else:
        out["evidence_point"] = [pt[0], pt[1]]
        if not (0.0 <= pt[0] <= 1000.0 and 0.0 <= pt[1] <= 1000.0):
            out["flags"].append("evidence_out_of_range")  # never clamped into the target: out of range is simply wrong
        else:
            d = point_polygon_distance(pt[0], pt[1], gt["target_polygon_norm"])
            out["grounding_distance_norm"] = round(d, 3)
            out["ga_strict"] = d == 0.0
            out["ga_margin"] = d <= ga_margin
    out["jga"] = out["aa"] and out["ga_strict"]
    if out["aa"] and not out["ga_strict"]:
        out["flags"].append("ungrounded_guess")
    if out["ga_strict"] and not out["aa"]:
        out["flags"].append("grounded_wrong_answer")
    return out


def compute_reward(prediction, ground_truth, partial=0.0):
    """Verifiable reward for RL: 1.0 iff the answer is right AND grounded; `partial` for a right but
    ungrounded answer; 0.0 otherwise. Deterministic and side-effect free."""
    v = grade(prediction, ground_truth)
    reward = 1.0 if v["jga"] else (float(partial) if v["aa"] else 0.0)
    return {"reward": reward, "answer_correct": v["aa"], "grounded": v["ga_strict"], "jga": v["jga"], "flags": v["flags"],
            "verdict": v}


def pair_outcome(v_orig, v_cf, gt_orig, gt_cf):
    """Counterfactual pair metrics from two verdicts.
    cpc              both twins answered correctly with grounded evidence
    prior_flip       right on I, wrong on I', and the answer on I' is still I's answer (did not see the edit)
    answer_invariant same canonical answer on both twins (whatever it was)
    """
    same = (v_orig["answer_canonical"] is not None and v_orig["answer_canonical"] == v_cf["answer_canonical"])
    stale = v_cf["answer_raw"] is not None and answer_matches(v_cf["answer_raw"], gt_orig)
    return {"cpc": bool(v_orig["jga"] and v_cf["jga"]), "both_aa": bool(v_orig["aa"] and v_cf["aa"]),
            "prior_flip": bool(v_orig["aa"] and not v_cf["aa"] and stale), "answer_invariant": bool(same)}


def compute_pair_reward(pred_orig, pred_cf, gt_orig, gt_cf):
    """1.0 only if BOTH twins are solved with grounded evidence (Counterfactual Pairwise Consistency)."""
    a, b = grade(pred_orig, gt_orig), grade(pred_cf, gt_cf)
    po = pair_outcome(a, b, gt_orig, gt_cf)
    return {"reward": 1.0 if po["cpc"] else 0.0, **po}
