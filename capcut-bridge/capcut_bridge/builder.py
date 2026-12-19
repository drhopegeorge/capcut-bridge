"""Turns a simple edit plan (a "spec") into a CapCut project folder.

Spec format (all times in seconds):

{
  "canvas":  {"width": 1080, "height": 1920, "fps": 30},
  "clips": [                      # main video track, placed back to back from 0s
    {"path": "/Users/me/Movies/raw.mp4", "start": 12.0, "end": 19.5,
     "volume": 1.0, "speed": 1.0, "scale": 1.0, "x": 0, "y": 0,
     "transition": "Dissolve"},   # optional, plays into the next clip
    {"path": "/Users/me/Pictures/house.jpg", "duration": 3}
  ],
  "overlays": [                   # B-roll / picture-in-picture, on upper video tracks
    {"path": "...", "at": 4.0, "start": 0, "end": 3, "track": "broll",
     "volume": 0, "scale": 1.0, "x": 0, "y": 0}
  ],
  "audio": [
    {"path": "/Users/me/Music/song.mp3", "at": 0, "start": 0, "end": 30,
     "volume": 0.25, "fade_in": 1, "fade_out": 2, "track": "music"}
  ],
  "text": [
    {"text": "3 BED | 2 BATH", "at": 0, "duration": 3, "size": 10,
     "color": "#FFFFFF", "bold": true, "y": 0.6,
     "background": "#000000", "outline": "#000000", "track": "titles"}
  ],
  "captions": {"srt": "/path/to/file.srt or raw SRT text", "offset": 0,
               "size": 7, "color": "#FFFFFF", "bold": true, "y": -0.6,
               "outline": "#000000", "background": null}
}

Position: x and y run from -1 to 1 (0 is the centre, y = 1 is the top edge).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

from .capcut_paths import CONFIG_DIR, MARKER_FILE
from .engine import PROFILES, draft, write_profile_content
from .media import MediaError, probe

SEC = 1_000_000


class SpecError(Exception):
    pass


def _us(seconds) -> int:
    return int(round(float(seconds) * SEC))


def _hex_to_rgb(value: str) -> tuple[float, float, float]:
    v = str(value).strip().lstrip("#")
    if len(v) == 3:
        v = "".join(c * 2 for c in v)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", v):
        raise SpecError(f"Colour must look like #FFFFFF, got {value!r}")
    return tuple(int(v[i:i + 2], 16) / 255 for i in (0, 2, 4))  # type: ignore[return-value]


def _hex(value: str) -> str:
    r, g, b = _hex_to_rgb(value)
    return "#%02X%02X%02X" % (round(r * 255), round(g * 255), round(b * 255))


def _lookup(enum_cls, name: str, what: str):
    key = re.sub(r"[^a-z0-9]", "", str(name).lower())
    for member in enum_cls:
        if re.sub(r"[^a-z0-9]", "", member.name.lower()) == key:
            return member
        if re.sub(r"[^a-z0-9]", "", str(member.value.name).lower()) == key:
            return member
    sample = ", ".join(m.name for m in list(enum_cls)[:12])
    raise SpecError(f"Unknown {what} {name!r}. Try list_effects. Some options: {sample}")


class _Builder:
    def __init__(self, spec: dict):
        if not isinstance(spec, dict):
            raise SpecError("The spec must be a JSON object")
        self.spec = spec
        canvas = spec.get("canvas") or {}
        self.width = int(canvas.get("width", 1080))
        self.height = int(canvas.get("height", 1920))
        self.fps = int(canvas.get("fps", 30))
        self.script = draft.Script_file(self.width, self.height, self.fps)
        self.tracks: dict[str, object] = {}
        self.material_names: dict[str, str] = {}
        self.used_names: set[str] = set()
        self.warnings: list[str] = []
        self.first_visual: str | None = None
        self._probe_cache: dict[str, dict] = {}

    # --- helpers -------------------------------------------------------
    def _probe(self, path: str) -> dict:
        if not path:
            raise SpecError("Every clip needs a 'path'")
        full = str(Path(path).expanduser())
        if full not in self._probe_cache:
            try:
                self._probe_cache[full] = probe(full)
            except MediaError as e:
                raise SpecError(str(e)) from e
        return self._probe_cache[full]

    def _name_for(self, path: str) -> str:
        # The engine derives material ids from the name, so two different files
        # with the same filename must get different names.
        if path in self.material_names:
            return self.material_names[path]
        base = Path(path).name
        name, n = base, 2
        while name in self.used_names:
            stem, suffix = Path(base).stem, Path(base).suffix
            name = f"{stem}-{n}{suffix}"
            n += 1
        self.used_names.add(name)
        self.material_names[path] = name
        return name

    def _track(self, kind, name: str):
        if name not in self.tracks:
            same_kind = [t for t in self.tracks.values() if t == kind]
            self.script.add_track(kind, name, relative_index=len(same_kind))
            self.tracks[name] = kind
        elif self.tracks[name] != kind:
            raise SpecError(f"Track name {name!r} is used for two kinds of media")
        return name

    def _clip_settings(self, item: dict):
        scale = float(item.get("scale", 1.0))
        return draft.Clip_settings(
            scale_x=scale, scale_y=scale,
            transform_x=float(item.get("x", 0.0)),
            transform_y=float(item.get("y", 0.0)),
            rotation=float(item.get("rotation", 0.0)),
            alpha=float(item.get("opacity", 1.0)),
        )

    def _visual_segment(self, item: dict, at_us: int, label: str):
        info = self._probe(item.get("path", ""))
        path = info["path"]
        if info["kind"] == "audio":
            raise SpecError(f"{label}: {Path(path).name} is an audio file; put it under 'audio'")
        name = self._name_for(path)
        speed = float(item.get("speed", 1.0))
        if speed <= 0:
            raise SpecError(f"{label}: speed must be above 0")

        if info["kind"] == "image":
            dur = float(item.get("duration", 3.0))
            if dur <= 0:
                raise SpecError(f"{label}: duration must be above 0")
            mat = draft.Video_material("photo", path=path, material_name=name)
            mat.width, mat.height = info["width"] or self.width, info["height"] or self.height
            seg = draft.Video_segment(mat, draft.Timerange(at_us, _us(dur)),
                                      clip_settings=self._clip_settings(item))
            length = _us(dur)
        else:
            start = float(item.get("start", 0.0))
            end = float(item.get("end", info["duration"]))
            if end > info["duration"] + 0.05:
                self.warnings.append(
                    f"{label}: end {end}s is past the end of {Path(path).name} "
                    f"({info['duration']}s), so it was shortened")
                end = info["duration"]
            if not 0 <= start < end:
                raise SpecError(f"{label}: start ({start}) must be at least 0 and before end ({end})")
            mat = draft.Video_material("video", path=path, material_name=name,
                                       duration=info["duration"],
                                       width=info["width"], height=info["height"])
            src_len = _us(end - start)
            length = int(round(src_len / speed))
            seg = draft.Video_segment(
                mat, draft.Timerange(at_us, length),
                source_timerange=draft.Timerange(_us(start), src_len),
                speed=speed, volume=float(item.get("volume", 1.0)),
                clip_settings=self._clip_settings(item))
        if self.first_visual is None:
            self.first_visual = path
        return seg, length

    # --- sections ------------------------------------------------------
    def add_clips(self):
        clips = self.spec.get("clips") or []
        if not clips:
            raise SpecError("The spec needs at least one entry under 'clips'")
        track = self._track(draft.Track_type.video, "main")
        cursor = 0
        for i, item in enumerate(clips, 1):
            seg, length = self._visual_segment(item, cursor, f"clips #{i}")
            if item.get("transition"):
                t = _lookup(draft.CapCut_Transition_type, item["transition"], "transition")
                dur = item.get("transition_duration")
                seg.add_transition(t, duration=_us(dur) if dur else None)
            self.script.add_segment(seg, track)
            cursor += length

    def add_overlays(self):
        for i, item in enumerate(self.spec.get("overlays") or [], 1):
            if "at" not in item:
                raise SpecError(f"overlays #{i}: say when it appears with 'at' (seconds)")
            item = {"volume": 0.0, **item}  # B-roll is silent unless asked
            track = self._track(draft.Track_type.video, str(item.get("track", "broll")))
            seg, _ = self._visual_segment(item, _us(item["at"]), f"overlays #{i}")
            self._add(seg, track, f"overlays #{i}")

    def add_audio(self):
        for i, item in enumerate(self.spec.get("audio") or [], 1):
            label = f"audio #{i}"
            info = self._probe(item.get("path", ""))
            if not info["has_audio"]:
                raise SpecError(f"{label}: {Path(info['path']).name} has no sound")
            start = float(item.get("start", 0.0))
            end = float(item.get("end", info["duration"]))
            end = min(end, info["duration"])
            if not 0 <= start < end:
                raise SpecError(f"{label}: start must be at least 0 and before end")
            mat = draft.Audio_material(path=info["path"], material_name=self._name_for(info["path"]),
                                       duration=info["duration"])
            seg = draft.Audio_segment(
                mat, draft.Timerange(_us(item.get("at", 0.0)), _us(end - start)),
                source_timerange=draft.Timerange(_us(start), _us(end - start)),
                volume=float(item.get("volume", 1.0)))
            fade_in, fade_out = float(item.get("fade_in", 0)), float(item.get("fade_out", 0))
            if fade_in or fade_out:
                seg.add_fade(_us(fade_in), _us(fade_out))
            track = self._track(draft.Track_type.audio, str(item.get("track", "audio")))
            self._add(seg, track, label)

    def _text_look(self, item: dict, default_size: float):
        style = draft.Text_style(
            size=float(item.get("size", default_size)),
            bold=bool(item.get("bold", False)),
            italic=bool(item.get("italic", False)),
            color=_hex_to_rgb(item.get("color", "#FFFFFF")),
            align=1,
        )
        border = None
        if item.get("outline"):
            border = draft.Text_border(color=_hex_to_rgb(item["outline"]),
                                       width=float(item.get("outline_width", 40.0)))
        background = None
        if item.get("background"):
            background = draft.Text_background(color=_hex(item["background"]),
                                               alpha=float(item.get("background_opacity", 1.0)))
        return style, border, background

    def add_text(self):
        for i, item in enumerate(self.spec.get("text") or [], 1):
            label = f"text #{i}"
            if not str(item.get("text", "")).strip():
                raise SpecError(f"{label}: 'text' is empty")
            at = float(item.get("at", 0.0))
            if "duration" in item:
                dur = float(item["duration"])
            elif "end" in item:
                dur = float(item["end"]) - at
            else:
                dur = 3.0
            if dur <= 0:
                raise SpecError(f"{label}: it must last longer than 0 seconds")
            style, border, background = self._text_look(item, 8.0)
            seg = draft.Text_segment(
                str(item["text"]), draft.Timerange(_us(at), _us(dur)),
                style=style, border=border, background=background,
                clip_settings=draft.Clip_settings(transform_x=float(item.get("x", 0.0)),
                                                  transform_y=float(item.get("y", 0.0))))
            track = self._track(draft.Track_type.text, str(item.get("track", "titles")))
            self._add(seg, track, label)

    def add_captions(self):
        cap = self.spec.get("captions")
        if not cap:
            return
        srt = cap.get("srt")
        if not srt:
            raise SpecError("captions: give 'srt' (a file path or the SRT text)")
        p = Path(str(srt)).expanduser()
        if len(str(srt)) < 1024 and "\n" not in str(srt):
            if not p.is_file():
                raise SpecError(f"captions: SRT file not found: {p}")
            srt = p.read_text(encoding="utf-8-sig")
        style, border, background = self._text_look({"bold": True, "outline": "#000000", **cap}, 7.0)
        self.script.import_srt(
            str(srt), "captions",
            time_offset=_us(cap.get("offset", 0.0)),
            text_style=style,
            clip_settings=draft.Clip_settings(transform_y=float(cap.get("y", -0.6))),
            border=border, background=background)
        self.tracks["captions"] = draft.Track_type.text

    def _add(self, seg, track: str, label: str):
        try:
            self.script.add_segment(seg, track)
        except Exception as e:  # engine raises on overlaps
            if "overlap" in type(e).__name__.lower() or "overlap" in str(e).lower():
                raise SpecError(f"{label} overlaps another item on track {track!r}. "
                                "Move it or give it a different 'track'.") from e
            raise

    def build(self):
        self.add_clips()
        self.add_overlays()
        self.add_audio()
        self.add_text()
        self.add_captions()
        return self.script


def _safe_folder_name(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "-", str(name)).strip().strip(".")
    if not cleaned:
        raise SpecError("Give the project a name")
    return cleaned[:120]


def build_project(spec: dict, name: str, drafts_dir: Path, layout: str,
                  overwrite: bool = False) -> dict:
    """Build the project and write it into CapCut's project folder."""
    if layout not in PROFILES:
        raise SpecError(f"layout must be one of {sorted(PROFILES)}")
    profile = PROFILES[layout]
    folder_name = _safe_folder_name(name)
    drafts_dir = Path(drafts_dir)
    if not drafts_dir.is_dir():
        raise SpecError(f"CapCut project folder not found: {drafts_dir}")
    dest = drafts_dir / folder_name

    if dest.exists():
        if not (dest / MARKER_FILE).exists():
            raise SpecError(f"A CapCut project called {folder_name!r} already exists and was not "
                            "made by this bridge. Pick another name; the bridge never "
                            "overwrites projects you made in CapCut.")
        if not overwrite:
            raise SpecError(f"{folder_name!r} already exists. Pass overwrite=true to replace it "
                            "(the old version is backed up).")

    builder = _Builder(spec)
    script = builder.build()

    tmp = drafts_dir / f".{folder_name}.bridge-tmp-{uuid.uuid4().hex[:6]}"
    try:
        shutil.copytree(profile.template_dir, tmp)
        write_profile_content(profile, tmp, script.dumps(profile))
        _write_meta(tmp, folder_name, dest, drafts_dir, script.duration)
        _write_cover(tmp, builder.first_visual)
        (tmp / MARKER_FILE).write_text(json.dumps({
            "made_by": "capcut-bridge",
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "layout": layout,
            "spec": spec,
        }, indent=2, ensure_ascii=False), encoding="utf-8")

        backup = None
        if dest.exists():
            backups = CONFIG_DIR / "backups"
            backups.mkdir(parents=True, exist_ok=True)
            backup = backups / f"{folder_name}-{time.strftime('%Y%m%d-%H%M%S')}"
            shutil.move(str(dest), str(backup))
        tmp.rename(dest)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise

    return {
        "project": folder_name,
        "path": str(dest),
        "layout": layout,
        "duration_seconds": round(script.duration / SEC, 2),
        "canvas": f"{builder.width}x{builder.height} @ {builder.fps}fps",
        "tracks": {k: v.name for k, v in builder.tracks.items()},
        "backup_of_previous_version": str(backup) if backup else None,
        "warnings": builder.warnings,
    }


def _write_meta(folder: Path, name: str, dest: Path, root: Path, duration_us: int):
    meta_path = folder / "draft_meta_info.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.exists() else {}
    now = int(time.time() * SEC)
    meta.update({
        "draft_name": name,
        "draft_id": str(uuid.uuid4()).upper(),
        "draft_fold_path": str(dest),
        "draft_root_path": str(root),
        "tm_draft_create": now,
        "tm_draft_modified": now,
        "tm_duration": int(duration_us),
    })
    meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")


def _write_cover(folder: Path, source: str | None):
    """Best effort: grab a frame so the project has a thumbnail in CapCut."""
    ffmpeg = shutil.which("ffmpeg") or next(
        (p for p in ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg") if Path(p).exists()), None)
    if not source or not ffmpeg:
        return
    try:
        subprocess.run([ffmpeg, "-y", "-v", "error", "-i", source, "-frames:v", "1",
                        "-vf", "scale=360:-2", str(folder / "draft_cover.jpg")],
                       capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        pass
