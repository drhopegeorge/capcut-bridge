"""Finds CapCut's project folder on a Mac and works out which file layout it uses."""

from __future__ import annotations

import json
import os
from pathlib import Path

CONFIG_DIR = Path(os.environ.get("CAPCUT_BRIDGE_HOME", Path.home() / ".capcut-bridge"))
CONFIG_FILE = CONFIG_DIR / "config.json"
MARKER_FILE = ".capcut_bridge.json"  # written into every project this bridge creates

_DRAFT_SUBPATH = Path("CapCut") / "User Data" / "Projects" / "com.lveditor.draft"


def load_config() -> dict:
    if CONFIG_FILE.exists():
        try:
            return json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
    return {}


def save_config(cfg: dict) -> None:
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_FILE.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def candidate_draft_dirs() -> list[Path]:
    home = Path.home()
    return [
        home / "Movies" / _DRAFT_SUBPATH,
        # Mac App Store build is sandboxed and keeps its data in a container.
        home / "Library" / "Containers" / "com.lemon.lvoverseas" / "Data" / "Movies" / _DRAFT_SUBPATH,
        # Windows layout, in case the bridge is ever run there.
        home / "AppData" / "Local" / _DRAFT_SUBPATH,
    ]


def find_drafts_dir() -> Path | None:
    env = os.environ.get("CAPCUT_DRAFTS_DIR")
    if env:
        return Path(env).expanduser()
    cfg_dir = load_config().get("drafts_dir")
    if cfg_dir:
        return Path(cfg_dir).expanduser()
    existing = [d for d in candidate_draft_dirs() if d.is_dir()]
    if not existing:
        return None
    # If several exist, use the one CapCut touched most recently.
    return max(existing, key=lambda d: d.stat().st_mtime)


def inspect_project(folder: Path) -> dict:
    """Describe one CapCut project folder without changing it."""
    info: dict = {"name": folder.name, "path": str(folder)}
    content = None
    if (folder / "draft_content.json").exists():
        info["layout"] = "modern" if (folder / "Timelines").is_dir() else "modern-no-timelines"
        content = folder / "draft_content.json"
    elif (folder / "draft_info.json").exists():
        info["layout"] = "legacy"
        content = folder / "draft_info.json"
    else:
        info["layout"] = "unknown"
    if content is not None:
        info["readable"] = _looks_like_json(content)
    info["made_by_bridge"] = (folder / MARKER_FILE).exists()
    meta = folder / "draft_meta_info.json"
    if meta.exists():
        try:
            m = json.loads(meta.read_text(encoding="utf-8"))
            info["title"] = m.get("draft_name") or folder.name
            if m.get("tm_duration"):
                info["duration_seconds"] = round(m["tm_duration"] / 1_000_000, 2)
        except (OSError, json.JSONDecodeError):
            pass
    try:
        info["modified"] = folder.stat().st_mtime
    except OSError:
        pass
    return info


def list_projects(drafts_dir: Path) -> list[dict]:
    projects = []
    for child in drafts_dir.iterdir():
        if child.is_dir() and not child.name.startswith("."):
            projects.append(inspect_project(child))
    projects.sort(key=lambda p: p.get("modified", 0), reverse=True)
    return projects


def detect_layout(drafts_dir: Path | None) -> tuple[str, str]:
    """Pick 'legacy' or 'modern' to match the projects CapCut itself has made."""
    cfg = load_config().get("layout")
    if cfg in ("legacy", "modern"):
        return cfg, "set in ~/.capcut-bridge/config.json"
    if drafts_dir and drafts_dir.is_dir():
        for p in list_projects(drafts_dir):
            if p.get("made_by_bridge"):
                continue
            if p["layout"].startswith("modern"):
                return "modern", f"matches your CapCut project '{p['name']}'"
            if p["layout"] == "legacy":
                return "legacy", f"matches your CapCut project '{p['name']}'"
    return "modern", "no CapCut projects found to copy, so using the newer layout"


def _looks_like_json(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            head = f.read(64).lstrip()
        return head.startswith(b"{")
    except OSError:
        return False
