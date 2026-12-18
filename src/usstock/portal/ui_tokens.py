"""Single source of truth for USStock dark financial terminal UI tokens (US green-up / red-down)."""

from __future__ import annotations

DARK_TOKENS: dict[str, str] = {
    "bg": "#0b0f17",
    "panel": "#111827",
    "panel2": "#161f30",
    "card": "#111827",
    "border": "#1f2937",
    "text": "#e5e7eb",
    "muted": "#9ca3af",
    "green": "#22c55e",
    "green-bg": "rgba(34, 197, 94, 0.14)",
    "red": "#ef4444",
    "red-bg": "rgba(239, 68, 68, 0.14)",
    "amber": "#f59e0b",
    "amber-bg": "rgba(245, 158, 11, 0.15)",
    "orange": "#fb923c",
    "orange-bg": "rgba(249, 115, 22, 0.16)",
    "blue": "#38bdf8",
    "blue-bg": "rgba(56, 189, 248, 0.14)",
    "purple": "#a78bfa",
    "purple-bg": "rgba(167, 139, 250, 0.14)",
    "hl": "rgba(56, 189, 248, 0.28)",
}


def render_root_css(tokens: dict[str, str] | None = None) -> str:
    src = tokens or DARK_TOKENS
    body = "\n".join(f"  --{k}: {v};" for k, v in src.items())
    return f":root {{\n{body}\n}}"


ROOT_CSS: str = render_root_css()
