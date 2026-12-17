"""Regenerate the admin filename suggestions with python -m scripts.export_badge_presets."""

import json
from pathlib import Path

from scripts.backfill_achievements import ACHIEVEMENT_SEED, BADGE_FILES

PRESETS = Path(__file__).resolve().parents[2] / "admin-service/src/lib/badgePresets.ts"
FIELDS = (
    "slug",
    "name",
    "description",
    "condition_type",
    "condition_value",
    "category",
    "rarity",
    "badge_color",
    "is_hidden",
)


def render_presets() -> str:
    lines = [
        "// Generated from the achievement seed. Run python -m scripts.export_badge_presets in backend-service.",
        'import type { BadgeSuggestion } from "./badgeSuggestions";',
        "",
        "export const BADGE_PRESETS: Array<BadgeSuggestion & { filename: string }> = [",
    ]
    for achievement in ACHIEVEMENT_SEED:
        preset = {key: achievement[key] for key in FIELDS}
        slug = preset["slug"]
        # A suggested upload name does not imply a bundled image exists.
        preset["filename"] = BADGE_FILES.get(slug, slug.replace("_", "-") + ".png")
        lines.append("  " + json.dumps(preset, ensure_ascii=False) + ",")
    return "\n".join([*lines, "];", ""])


if __name__ == "__main__":
    PRESETS.write_text(render_presets(), encoding="utf-8")
