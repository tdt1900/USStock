#!/usr/bin/env python3
"""Day-1 zero-exemption mechanical engineering guard for USStock (inspired by fuppan)."""

from __future__ import annotations

import ast
import re
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
MAX_MODULE_LINES = 500
MAX_SKILL_BYTES = 12 * 1024
STDLIB = sys.stdlib_module_names | {"usstock"}


def _declared_deps() -> set[str]:
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    raw = list(data.get("project", {}).get("dependencies", []))
    for grp in (data.get("project", {}).get("optional-dependencies") or {}).values():
        raw.extend(grp)
    names = set()
    for item in raw:
        pkg = re.split(r"[<>=!~;\[\s]", item, maxsplit=1)[0].strip().lower().replace("-", "_")
        if pkg:
            names.add(pkg)
    # Package-to-import aliases
    aliases = {"python_multipart": "multipart"}
    for k, v in aliases.items():
        if k in names:
            names.add(v)
    return names


_EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
_STICKY_THEAD_RE = re.compile(r"thead\s+th\s*\{[^}]*position\s*:\s*sticky", re.IGNORECASE)
_INIT_FOCUS_RE = re.compile(
    r"addEventListener\(\s*['\"](?:DOMContentLoaded|pageshow|load)['\"][^)]*function[^{]*\{[^}]*\.focus\(",
    re.DOTALL,
)


def _check_ui_guards() -> list[str]:
    errors: list[str] = []
    styles_py = REPO_ROOT / "src" / "usstock" / "portal" / "styles.py"
    if styles_py.exists():
        stxt = styles_py.read_text(encoding="utf-8")
        if "backdrop-filter" in stxt:
            errors.append("src/usstock/portal/styles.py: backdrop-filter forbidden by DESIGN.md")
        if _STICKY_THEAD_RE.search(stxt):
            errors.append("src/usstock/portal/styles.py: sticky thead th forbidden by DESIGN.md")

    for tf in (REPO_ROOT / ".agents" / "templates").rglob("*.html"):
        txt = tf.read_text(encoding="utf-8")
        rel = tf.relative_to(REPO_ROOT)
        if re.search(r"https?://(cdn\.|unpkg\.|cdnjs\.|fonts\.googleapis)", txt):
            errors.append(f"{rel}: external CDN link forbidden")
        if (":" + "root {") in txt:
            errors.append(f"{rel}: hardcoded CSS root block forbidden (use ui_tokens.ROOT_CSS)")
        if re.search(r"<[^>]+\bautofocus\b", txt, re.IGNORECASE):
            errors.append(f"{rel}: HTML autofocus attribute forbidden (never auto-focus inputs on page load/switch)")
        if "backdrop-filter" in txt:
            errors.append(f"{rel}: backdrop-filter forbidden by DESIGN.md")
        if _STICKY_THEAD_RE.search(txt):
            errors.append(f"{rel}: sticky thead th forbidden by DESIGN.md")
        if _EMOJI_RE.search(txt):
            errors.append(f"{rel}: decorative emoji forbidden by DESIGN.md")
        if _INIT_FOCUS_RE.search(txt):
            errors.append(f"{rel}: calling .focus() inside page-load lifecycle forbidden by DESIGN.md")
    return errors


def check_all_guards() -> list[str]:
    errors: list[str] = []
    deps = _declared_deps()

    # 1. No deprecated static HTML reports or legacy skill script folders
    reports_dir = REPO_ROOT / "reports"
    if reports_dir.exists() and list(reports_dir.glob("*.html")):
        errors.append("Deprecated static HTML found in reports/")
    for p in (REPO_ROOT / ".agents" / "skills").glob("*/scripts"):
        errors.append(f"Legacy skill scripts/ directory must not exist: {p.relative_to(REPO_ROOT)}")

    # 2. Python modules: line limit, undeclared 3rd-party imports, single :root token source
    py_files = sorted(
        list((REPO_ROOT / "src" / "usstock").rglob("*.py"))
        + list((REPO_ROOT / "scripts").glob("*.py"))
    )
    for pf in py_files:
        text = pf.read_text(encoding="utf-8")
        lines = text.splitlines()
        rel = pf.relative_to(REPO_ROOT)
        if len(lines) > MAX_MODULE_LINES:
            errors.append(f"{rel}: {len(lines)} lines exceeds {MAX_MODULE_LINES}-line limit")
        if (":" + "root {") in text and pf.name != "ui_tokens.py":
            errors.append(f"{rel}: hardcoded CSS root block outside ui_tokens.py")
        tree = ast.parse(text, filename=str(pf))
        for node in ast.walk(tree):
            mods: list[str] = []
            if isinstance(node, ast.Import):
                mods = [alias.name.split(".")[0] for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
                mods = [node.module.split(".")[0]]
            for mod in mods:
                if mod and mod not in STDLIB and mod.lower() not in deps:
                    errors.append(f"{rel}: undeclared third-party import '{mod}'")

    # 3. Templates & Portal UI guardrails
    errors.extend(_check_ui_guards())

    # 4. Skill size budget
    for sf in (REPO_ROOT / ".agents" / "skills").glob("*/SKILL.md"):
        sz = sf.stat().st_size
        if sz > MAX_SKILL_BYTES:
            errors.append(f"{sf.relative_to(REPO_ROOT)}: {sz} bytes exceeds {MAX_SKILL_BYTES}-byte budget")

    return errors


def main() -> None:
    errs = check_all_guards()
    if errs:
        print(f"[FAIL] Engineering guard failed ({len(errs)} issue(s)):", file=sys.stderr)
        for e in errs:
            print(f"  - {e}", file=sys.stderr)
        sys.exit(1)
    print("[OK] Engineering guard passed (zero exemptions)")


if __name__ == "__main__":
    main()
