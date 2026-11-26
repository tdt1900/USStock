"""One-click health check for USStock: syntax, unit tests, SSOT v1.1 validation, positions config, and ToS assets."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[4]
SCRIPTS_DIR = Path(__file__).resolve().parent
DATA_DIR = PROJECT_ROOT / "data"
DAILY_DIR = DATA_DIR / "daily"
TOS_DIR = PROJECT_ROOT / "tos"

sys.path.insert(0, str(SCRIPTS_DIR))
from validate_review import validate_review_dict  # noqa: E402


def main() -> None:
    failures = 0

    # 1. Syntax check on all scripts across all workspace skills
    py_files = sorted((PROJECT_ROOT / ".agents" / "skills").glob("*/scripts/*.py"))
    res = subprocess.run([sys.executable, "-m", "py_compile", *[str(p) for p in py_files]], capture_output=True, text=True)
    if res.returncode != 0:
        print(f"[FAIL] py_compile failed:\n{res.stderr}")
        failures += 1
    else:
        print(f"[OK] py_compile passed ({len(py_files)} scripts)")

    # 2. JSON configs parse & integrity check
    for cfg_name in ("universe_config.json", "themes_config.json", "positions.json"):
        p = DATA_DIR / cfg_name
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
            if cfg_name == "universe_config.json":
                min_adr = float(doc.get("screening_rules", {}).get("min_adr_pct", 0))
                if min_adr < 2.2:
                    raise ValueError(f"min_adr_pct={min_adr} must be >= 2.2")
            print(f"[OK] Config valid: {cfg_name}")
        except Exception as e:
            print(f"[FAIL] Config invalid ({cfg_name}): {e}")
            failures += 1

    # 3. Check thinkorswim study asset
    tos_study = TOS_DIR / "USStock_Swing_HUD.ts"
    if tos_study.exists() and tos_study.stat().st_size > 200:
        print(f"[OK] ToS thinkScript study present: {tos_study.name}")
    else:
        print("[FAIL] Missing tos/USStock_Swing_HUD.ts")
        failures += 1

    # 4. Validate all archived SSOT daily JSONs
    daily_files = sorted(DAILY_DIR.glob("*.json"))
    for dp in daily_files:
        errs = validate_review_dict(json.loads(dp.read_text(encoding="utf-8")))
        if errs:
            print(f"[FAIL] SSOT validation failed for {dp.name}: {errs}")
            failures += 1
        else:
            print(f"[OK] SSOT valid: {dp.name}")

    # 5. Run unittest suite
    test_res = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", str(PROJECT_ROOT / "tests"), "-v"],
        capture_output=True,
        text=True,
    )
    if test_res.returncode != 0:
        print(f"[FAIL] Unit tests failed:\n{test_res.stdout}\n{test_res.stderr}")
        failures += 1
    else:
        print("[OK] All unit tests passed")

    if failures:
        print(f"\nHealth check FAILED with {failures} issue(s).")
        sys.exit(1)
    print("\nAll health checks PASSED.")


if __name__ == "__main__":
    main()
