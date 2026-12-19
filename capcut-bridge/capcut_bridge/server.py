"""MCP server: the tools Claude Code uses to build CapCut projects.

Run with:  python -m capcut_bridge.server   (stdio transport)
"""

from __future__ import annotations

import contextlib
import functools
import json
import platform
import sys
from pathlib import Path

try:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP
except ImportError:  # mcp 2.x renamed FastMCP to MCPServer
    from mcp.server.mcpserver import MCPServer as FastMCP

from . import __version__
from . import capcut_paths as cp
from .media import AUDIO_EXTS, IMAGE_EXTS, MediaError, ffprobe_path, probe

# The draft engine prints progress messages. On a stdio MCP server stdout is the
# protocol channel, so anything it prints must go to stderr instead.
with contextlib.redirect_stdout(sys.stderr):
    from .builder import SpecError, build_project as _build_project
    from .engine import draft

mcp = FastMCP(
    "capcut",
    instructions=(
        "Builds CapCut desktop projects from local media files. Workflow: call capcut_status "
        "first, use list_media / probe_media to learn clip lengths, then build_project with a "
        "spec (see build_project's description). The user opens the new project in CapCut to "
        "review, finish and export. To revise a project, call get_project_spec, change the "
        "spec, and call build_project again with overwrite=true. This bridge can only create "
        "and replace projects it made itself; it cannot read or change projects made in "
        "CapCut. Ask the user to close a project in CapCut before you overwrite it."
    ),
)


def _quiet(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        with contextlib.redirect_stdout(sys.stderr):
            try:
                return fn(*args, **kwargs)
            except (SpecError, MediaError, FileNotFoundError, ValueError, NameError, TypeError) as e:
                return {"ok": False, "error": str(e)}
    return wrapper


def _drafts_dir_or_error() -> Path:
    d = cp.find_drafts_dir()
    if d is None or not d.is_dir():
        raise SpecError(
            "Could not find CapCut's project folder. Open CapCut once and create any project, "
            "or set the folder with configure(drafts_dir=...). In CapCut you can see it under "
            "Settings > Projects > Draft location.")
    return d


@mcp.tool()
@_quiet
def capcut_status() -> dict:
    """Check the bridge is ready: finds CapCut's project folder, which file layout CapCut
    uses, whether ffprobe is installed, and how many projects exist. Call this first."""
    d = cp.find_drafts_dir()
    projects = cp.list_projects(d) if d and d.is_dir() else []
    layout, why = cp.detect_layout(d)
    locked = [p["name"] for p in projects if p.get("readable") is False and not p["made_by_bridge"]]
    notes = []
    if not d:
        notes.append("CapCut project folder not found. Open CapCut, make one project, then retry.")
    if not ffprobe_path():
        notes.append("ffprobe missing. Install it with: brew install ffmpeg")
    if locked:
        notes.append(
            f"{len(locked)} of your CapCut projects are encrypted by CapCut, so the bridge can't "
            "read them. That's expected on newer CapCut versions. New projects built by the "
            "bridge should still open; if they don't, see the README's troubleshooting section.")
    return {
        "ok": d is not None and ffprobe_path() is not None,
        "bridge_version": __version__,
        "computer": f"{platform.system()} {platform.mac_ver()[0] or platform.release()}",
        "capcut_projects_folder": str(d) if d else None,
        "project_count": len(projects),
        "projects_made_by_bridge": sum(1 for p in projects if p["made_by_bridge"]),
        "layout_used_for_new_projects": layout,
        "layout_reason": why,
        "ffprobe": ffprobe_path(),
        "notes": notes,
    }


@mcp.tool()
@_quiet
def list_projects(limit: int = 30) -> dict:
    """List CapCut projects, newest first. 'made_by_bridge' projects can be rebuilt;
    others are read-only to the bridge."""
    d = _drafts_dir_or_error()
    projects = cp.list_projects(d)[: max(1, limit)]
    for p in projects:
        p.pop("modified", None)
    return {"ok": True, "folder": str(d), "projects": projects}


@mcp.tool()
@_quiet
def list_media(folder: str, recursive: bool = False) -> dict:
    """List the video, image and audio files in a folder on this Mac, with length,
    size and orientation, so you can plan an edit. Example: folder='~/Movies/Listing 123'."""
    root = Path(folder).expanduser()
    if not root.is_dir():
        raise SpecError(f"Folder not found: {root}")
    video_exts = {".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".mts"}
    wanted = video_exts | IMAGE_EXTS | AUDIO_EXTS
    files = sorted(p for p in (root.rglob("*") if recursive else root.iterdir())
                   if p.is_file() and p.suffix.lower() in wanted and not p.name.startswith("."))
    out, errors = [], []
    for p in files[:300]:
        try:
            out.append(_describe(probe(p)))
        except MediaError as e:
            errors.append(str(e))
    return {"ok": True, "folder": str(root), "files": out, "unreadable": errors,
            "truncated": len(files) > 300}


@mcp.tool()
@_quiet
def probe_media(paths: list[str]) -> dict:
    """Get length (seconds), resolution, frame rate, orientation and whether there is sound,
    for one or more media files."""
    results = []
    for path in paths:
        try:
            results.append(_describe(probe(path)))
        except MediaError as e:
            results.append({"path": path, "error": str(e)})
    return {"ok": True, "files": results}


def _describe(info: dict) -> dict:
    w, h = info.get("width"), info.get("height")
    if w and h:
        info["orientation"] = "vertical" if h > w else "horizontal" if w > h else "square"
    return info


@mcp.tool()
@_quiet
def build_project(name: str, spec: dict, overwrite: bool = False, layout: str | None = None) -> dict:
    """Create a CapCut project from an edit plan. All times are in seconds; all paths are
    full paths to files on this Mac (files stay where they are, so don't move them).

    spec = {
      "canvas":  {"width": 1080, "height": 1920, "fps": 30},   # 1920x1080 for landscape
      "clips": [   # main track, played back to back from 0s
        {"path": ".../talk.mp4", "start": 12.0, "end": 19.5, "volume": 1.0, "speed": 1.0,
         "scale": 1.0, "x": 0, "y": 0, "transition": "Dissolve", "transition_duration": 0.5},
        {"path": ".../photo.jpg", "duration": 3}
      ],
      "overlays": [   # B-roll / picture-in-picture above the main track; silent by default
        {"path": ".../kitchen.mov", "at": 4.0, "start": 0, "end": 3, "track": "broll",
         "scale": 1.0, "x": 0, "y": 0, "volume": 0}
      ],
      "audio": [ {"path": ".../song.mp3", "at": 0, "start": 0, "end": 30, "volume": 0.2,
                  "fade_in": 1, "fade_out": 2, "track": "music"} ],
      "text":  [ {"text": "JUST LISTED", "at": 0, "duration": 3, "size": 10, "color": "#FFFFFF",
                  "bold": true, "y": 0.6, "background": "#000000", "outline": "#000000",
                  "track": "titles"} ],
      "captions": {"srt": "/path/file.srt or SRT text", "offset": 0, "size": 7,
                   "color": "#FFFFFF", "y": -0.6, "outline": "#000000"}
    }
    Only "clips" is required. x/y run from -1 to 1 (0 = centre, y=1 = top). Items on the
    same track must not overlap; use another "track" name to stack them. Text size 8 is
    medium. Use list_effects for transition names.

    overwrite=true replaces a project this bridge made before (the old one is backed up).
    It never overwrites projects made in CapCut. layout ('modern' or 'legacy') is normally
    detected automatically."""
    d = _drafts_dir_or_error()
    chosen = layout or cp.detect_layout(d)[0]
    result = _build_project(spec, name, d, chosen, overwrite=overwrite)
    result["ok"] = True
    result["next_step"] = ("Open CapCut (quit and reopen it if the project isn't listed) and "
                           f"open the project '{result['project']}'.")
    return result


@mcp.tool()
@_quiet
def get_project_spec(name: str) -> dict:
    """Return the edit plan a bridge-made project was built from, so you can change it
    and rebuild with build_project(overwrite=true)."""
    d = _drafts_dir_or_error()
    marker = d / name / cp.MARKER_FILE
    if not marker.exists():
        raise SpecError(f"{name!r} was not made by this bridge (or doesn't exist), "
                        "so there is no plan to return.")
    data = json.loads(marker.read_text(encoding="utf-8"))
    return {"ok": True, "project": name, "built_at": data.get("built_at"),
            "layout": data.get("layout"), "spec": data.get("spec")}


@mcp.tool()
@_quiet
def list_effects(kind: str = "transitions", search: str | None = None) -> dict:
    """List names you can use in a spec. kind: 'transitions' (for clips[].transition)."""
    enums = {"transitions": draft.CapCut_Transition_type}
    if kind not in enums:
        raise SpecError(f"kind must be one of {sorted(enums)}")
    names = [m.name for m in enums[kind]]
    if search:
        names = [n for n in names if search.lower() in n.lower()]
    return {"ok": True, "kind": kind, "count": len(names), "names": names[:200]}


@mcp.tool()
@_quiet
def configure(drafts_dir: str | None = None, layout: str | None = None) -> dict:
    """Save settings. drafts_dir: CapCut's project folder, if it wasn't found automatically
    (CapCut shows it under Settings > Projects). layout: 'modern', 'legacy' or 'auto'.
    Change the layout only if projects built by the bridge don't open in CapCut."""
    cfg = cp.load_config()
    if drafts_dir is not None:
        p = Path(drafts_dir).expanduser()
        if not p.is_dir():
            raise SpecError(f"Folder not found: {p}")
        cfg["drafts_dir"] = str(p)
    if layout is not None:
        if layout == "auto":
            cfg.pop("layout", None)
        elif layout in ("modern", "legacy"):
            cfg["layout"] = layout
        else:
            raise SpecError("layout must be 'modern', 'legacy' or 'auto'")
    cp.save_config(cfg)
    return {"ok": True, "config": cfg, "saved_to": str(cp.CONFIG_FILE)}


def main():
    mcp.run()


if __name__ == "__main__":
    main()
