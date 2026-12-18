"""Jinja2 rendering helper for USStock Web Portal."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from usstock.core.io import TEMPLATES_DIR


def _fmt_pct(val: Any, plus: bool = True) -> Markup:
    if val is None or val == "":
        return Markup("—")
    try:
        v = float(val)
    except (TypeError, ValueError):
        return Markup(escape(str(val)))
    cls = "pos" if v > 0 else ("neg" if v < 0 else "neu")
    s = f"{v:+.2f}%" if plus else f"{v:.1f}%"
    return Markup(f'<span class="{cls}">{s}</span>')


def _fmt_r(val: Any) -> Markup:
    if val is None or val == "":
        return Markup("—")
    try:
        v = float(val)
    except (TypeError, ValueError):
        return Markup(escape(str(val)))
    cls = "pos" if v > 0 else ("neg" if v < 0 else "neu")
    return Markup(f'<span class="{cls}">{v:+.2f}R</span>')


def _fmt_money(val: Any) -> str:
    if val is None or val == "":
        return "—"
    try:
        return f"${float(val):,.2f}"
    except (TypeError, ValueError):
        return str(val)


def _clean_sym(sym: Any) -> str:
    return str(sym or "").split("(")[0].split("（")[0].strip().upper()


@lru_cache(maxsize=1)
def get_env() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["pct"] = _fmt_pct
    env.filters["rval"] = _fmt_r
    env.filters["money"] = _fmt_money
    env.filters["clean_sym"] = _clean_sym
    return env


def render(template_name: str, **context: Any) -> str:
    return get_env().get_template(template_name).render(**context)
