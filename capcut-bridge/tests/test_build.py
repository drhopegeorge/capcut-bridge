"""End-to-end check: builds a project from generated media into a fake CapCut folder.

Run:  python tests/test_build.py      (needs ffmpeg)
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def make_media(d: Path):
    def ff(*args):
        subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)
    ff("-f", "lavfi", "-i", "testsrc=size=1080x1920:rate=30:duration=8",
       "-f", "lavfi", "-i", "sine=frequency=440:duration=8", "-shortest",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(d / "talk.mp4"))
    ff("-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=5",
       "-c:v", "libx264", "-pix_fmt", "yuv420p", str(d / "broll.mp4"))
    ff("-f", "lavfi", "-i", "color=c=blue:size=1080x1920", "-frames:v", "1", str(d / "photo.jpg"))
    ff("-f", "lavfi", "-i", "sine=frequency=220:duration=20", str(d / "music.mp3"))
    (d / "caps.srt").write_text(
        "1\n00:00:00,000 --> 00:00:02,000\nHey, it's Hope!\n\n"
        "2\n00:00:02,000 --> 00:00:04,500\nLet's tour this home.\n", encoding="utf-8")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        media, drafts = tmp / "media", tmp / "drafts"
        media.mkdir(); drafts.mkdir()
        os.environ["CAPCUT_BRIDGE_HOME"] = str(tmp / "home")
        os.environ["CAPCUT_DRAFTS_DIR"] = str(drafts)
        make_media(media)

        from capcut_bridge import server

        spec = {
            "canvas": {"width": 1080, "height": 1920, "fps": 30},
            "clips": [
                {"path": str(media / "talk.mp4"), "start": 1, "end": 5, "transition": "Dissolve"},
                {"path": str(media / "photo.jpg"), "duration": 2},
                {"path": str(media / "talk.mp4"), "start": 5, "end": 8, "speed": 1.5},
            ],
            "overlays": [{"path": str(media / "broll.mp4"), "at": 1, "start": 0, "end": 2, "scale": 0.5, "y": 0.4}],
            "audio": [{"path": str(media / "music.mp3"), "volume": 0.2, "fade_out": 1, "end": 8}],
            "text": [{"text": "JUST LISTED", "at": 0, "duration": 2, "size": 10, "bold": True,
                      "y": 0.6, "background": "#000000", "color": "#FFD700"}],
            "captions": {"srt": str(media / "caps.srt")},
        }

        status = server.capcut_status()
        print("status:", json.dumps(status, indent=1))
        assert status["capcut_projects_folder"] == str(drafts)

        for layout in ("modern", "legacy"):
            name = f"Test {layout}"
            res = server.build_project(name, spec, layout=layout)
            print(layout, json.dumps(res, indent=1))
            assert res["ok"], res
            # 4s + 2s + 3s/1.5 = 8s
            assert abs(res["duration_seconds"] - 8.0) < 0.05, res
            folder = drafts / name
            content_file = "draft_content.json" if layout == "modern" else "draft_info.json"
            content = json.loads((folder / content_file).read_text())
            kinds = sorted(t["type"] for t in content["tracks"])
            assert kinds == ["audio", "text", "text", "video", "video"], kinds
            paths = {v["path"] for v in content["materials"]["videos"]}
            assert str(media / "talk.mp4") in paths and str(media / "photo.jpg") in paths
            assert len(content["materials"]["texts"]) == 3
            assert content["canvas_config"]["ratio"] == "9:16"
            meta = json.loads((folder / "draft_meta_info.json").read_text())
            assert meta["draft_name"] == name and meta["draft_fold_path"] == str(folder)
            assert (folder / "draft_cover.jpg").exists()
            if layout == "modern":
                tl = [p for p in (folder / "Timelines").iterdir() if p.is_dir()]
                assert tl and tl[0].name == content["id"], tl

        # Rebuild needs overwrite, and keeps a backup.
        assert not server.build_project("Test modern", spec)["ok"]
        again = server.build_project("Test modern", spec, overwrite=True)
        assert again["ok"] and again["backup_of_previous_version"]

        # Refuses to touch a project made in CapCut.
        (drafts / "Mine").mkdir()
        (drafts / "Mine" / "draft_content.json").write_text("{}")
        refused = server.build_project("Mine", spec, overwrite=True)
        assert not refused["ok"] and "never overwrites" in refused["error"]

        # Plan round-trips.
        got = server.get_project_spec("Test modern")
        assert got["spec"] == spec

        # Overlap on one track is reported clearly.
        bad = dict(spec, text=spec["text"] * 2)
        err = server.build_project("Bad", bad)
        assert not err["ok"] and "overlaps" in err["error"], err

        # No stray temp folders left behind.
        assert not [p for p in drafts.iterdir() if p.name.startswith(".")]

        print("listing:", [p["name"] for p in server.list_projects()["projects"]])
        print("transitions:", server.list_effects(search="dissolve")["names"])
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
