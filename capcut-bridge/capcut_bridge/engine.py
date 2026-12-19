"""Loads the bundled CapCut draft engine (from the Apache-2.0 CapCutAPI project).

The engine expects its folder on sys.path, because it imports `settings` and
`draft_profiles` as top-level modules.
"""

from __future__ import annotations

import sys
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parent / "_engine"

if str(ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(ENGINE_DIR))

import settings.local as _engine_settings  # noqa: E402
import settings as _engine_settings_pkg  # noqa: E402

# We only target CapCut (international), never Jianying.
_engine_settings.IS_CAPCUT_ENV = True
_engine_settings_pkg.IS_CAPCUT_ENV = True

import draft_profiles  # noqa: E402
import pyJianYingDraft as draft  # noqa: E402

# CapCut writes one of two project layouts depending on its version.
#  - "legacy": draft_info.json at the top of the project folder.
#  - "modern": draft_content.json plus a Timelines/ folder.
PROFILES = {
    "legacy": draft_profiles.DraftProfile(
        name="capcut_legacy",
        template_dir=str(ENGINE_DIR / "template"),
        content_file="draft_info.json",
        is_capcut_env=True,
        platform=draft_profiles.CAPCUT_PLATFORM,
    ),
    "modern": draft_profiles.DraftProfile(
        name="capcut_modern",
        template_dir=str(ENGINE_DIR / "template_jianying_10_2"),
        content_file="draft_content.json",
        content_mirrors=("draft_content.json.bak", "template-2.tmp"),
        timeline_content_file="template.tmp",
        is_capcut_env=True,
        platform=draft_profiles.CAPCUT_PLATFORM,
    ),
}

write_profile_content = draft_profiles.write_profile_content

__all__ = ["draft", "PROFILES", "write_profile_content", "ENGINE_DIR"]
