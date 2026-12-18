#!/usr/bin/env python3
"""One-click health gate for USStock: ruff + _eng_guard + configs + SSOT + ToS study + full unittest."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from usstock.core.io import DAILY_DIR, DATA_DIR, REPO_ROOT, TOS_DIR
from usstock.domain.review import validate_review_dict


def _run(cmd: list[str], label: str) -> bool:
    res = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True)
    if res.returncode != 0:
        print(f"[FAIL] {label}:\n{res.stdout}\n{res.stderr}", file=sys.stderr)
        return False
    print(f"[OK] {label}")
    return True


def main() -> None:
    failures = 0
    venv_ruff = Path(sys.executable).parent / "ruff"
    if venv_ruff.exists():
        if not _run([str(venv_ruff), "check", "."], "ruff lint & McCabe complexity"):
            failures += 1

    if not _run([sys.executable, str(REPO_ROOT / "scripts" / "_eng_guard.py")], "engineering guard"):
        failures += 1

    for cfg_name in ("universe_config.json", "themes_config.json", "positions.json"):
        p = DATA_DIR / cfg_name
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            if cfg_name == "universe_config.json" and float(doc.get("screening_rules", {}).get("min_adr_pct", 0)) < 2.2:
                raise ValueError("min_adr_pct must be >= 2.2")
            print(f"[OK] Config valid: {cfg_name}")
        except Exception as exc:
            print(f"[FAIL] Config invalid ({cfg_name}): {exc}", file=sys.stderr)
            failures += 1

    tos_study = TOS_DIR / "USStock_Swing_HUD.ts"
    if tos_study.exists() and tos_study.stat().st_size > 200:
        print(f"[OK] ToS thinkScript study present: {tos_study.name}")
    else:
        print("[FAIL] Missing tos/USStock_Swing_HUD.ts", file=sys.stderr)
        failures += 1

    if DAILY_DIR.exists():
        for dp in sorted(DAILY_DIR.glob("*.json")):
            errs = validate_review_dict(json.loads(dp.read_text(encoding="utf-8")))
            if errs:
                print(f"[FAIL] SSOT validation failed for {dp.name}: {errs}", file=sys.stderr)
                failures += 1
            else:
                print(f"[OK] SSOT valid: {dp.name}")

    if not _run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"], "unit & portal tests"):
        failures += 1

    if failures:
        print(f"\nHealth gate FAILED ({failures} issue(s)).", file=sys.stderr)
        sys.exit(1)
    print("\nAll health gates PASSED.")


if __name__ == "__main__":
    main()
