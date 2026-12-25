"""Single source of truth for USStock design tokens — OKX Exchange Pro style.

Pitch-black canvas (#07080A), elevated slate panes (#111216), crisp white primary
CTAs (#F5F6F8), OKX emerald-up (#00B574) / crimson-down (#F6465D), and isolated
#2D7BFF link/focus accent.
"""

from __future__ import annotations

# R-31: Pitch-black ground (#07080A) maximizes contrast with #111216 panes and #F5F6F8 ink;
# primary actions use crisp high-contrast white rather than green/red to preserve semantic isolation.
DARK_TOKENS: dict[str, str] = {
    # Surface tiers
    "bg-page": "#07080A",
    "bg-panel": "#111216",
    "bg-hover": "#191B20",
    "bg-active": "#22252C",
    "bg-canvas": "#07080A",
    "bg-elevated": "#191B20",
    "bg-selected": "rgba(45, 123, 255, 0.14)",
    "mask-scrim": "rgba(0, 0, 0, 0.68)",
    # Hairline borders
    "border": "#23262E",
    "border-subtle": "#181A20",
    "line-default": "#23262E",
    "line-subtle": "#181A20",
    "line-strong": "#333844",
    # Text hierarchy (primary 18.53:1, secondary 6.00:1)
    "text-primary": "#F5F6F8",
    "text-secondary": "#8E929B",
    "text-tertiary": "#6B707B",
    "text-muted": "#6B707B",
    "text-disabled": "#8E929B",
    # US equities semantic colors (OKX emerald-up / crimson-down)
    "up": "#00B574",
    "up-bg": "rgba(0, 181, 116, 0.12)",
    "up-soft": "rgba(0, 181, 116, 0.12)",
    "down": "#F6465D",
    "down-bg": "rgba(246, 70, 93, 0.12)",
    "down-soft": "rgba(246, 70, 93, 0.12)",
    "flat": "#8E929B",
    # Primary CTA & Accent (high-contrast white CTA + isolated blue link/focus)
    "cta-bg": "#F5F6F8",
    "cta-hover": "#DCE0E6",
    "cta-ink": "#07080A",
    "accent": "#2D7BFF",
    "accent-hover": "#5B9AFF",
    "accent-active": "#1E66E0",
    "accent-text": "#69A3FF",
    "accent-ink": "#07080A",
    "accent-bg": "rgba(45, 123, 255, 0.14)",
    "accent-soft": "rgba(45, 123, 255, 0.14)",
    "accent-focus": "rgba(45, 123, 255, 0.45)",
    "warning": "#F0B90B",
    "warning-bg": "rgba(240, 185, 11, 0.12)",
    "warn": "#F0B90B",
    "warn-soft": "rgba(240, 185, 11, 0.12)",
    # Chart palette
    "chart-grid": "#181A20",
    "chart-axis": "#2B2F3A",
    "chart-crosshair": "#8E929B",
    "chart-text": "#8E929B",
    "ma5": "#F0B90B",
    "ma10": "#2D7BFF",
    "ma20": "#A78BFA",
    "ma60": "#6B707B",
    "vol-up": "rgba(0, 181, 116, 0.36)",
    "vol-down": "rgba(246, 70, 93, 0.36)",
    # Typography
    "font-ui": 'Inter, -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif',
    "font-num": '"JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace',
    # Type scale
    "fs-page-title": "16px",
    "fs-panel-title": "13.5px",
    "fs-body": "12.5px",
    "fs-table": "12.5px",
    "fs-meta": "11px",
    "fs-tag": "11px",
    # Component dimensions
    "toolbar-height": "48px",
    "panel-header-height": "42px",
    "table-header-height": "32px",
    "row-height": "36px",
    "cell-padding-x": "10px",
    "control-height": "32px",
    "control-height-lg": "36px",
    # Radii (8px panels, 6px controls, 4px tags)
    "radius-tag": "4px",
    "radius-control": "6px",
    "radius-input": "6px",
    "radius-panel": "8px",
    "radius-modal": "10px",
    # 4px spacing scale
    "space-1": "2px",
    "space-2": "4px",
    "space-3": "6px",
    "space-4": "8px",
    "space-5": "12px",
    "space-6": "16px",
    "space-7": "20px",
    "space-8": "24px",
}


def render_root_css(tokens: dict[str, str] | None = None) -> str:
    """Serialize design tokens into a CSS :root custom property block."""
    src = tokens or DARK_TOKENS
    body = "\n".join(f"  --{k}: {v};" for k, v in src.items())
    return f":root {{\ncolor-scheme: dark;\n{body}\n}}"


ROOT_CSS: str = render_root_css()
