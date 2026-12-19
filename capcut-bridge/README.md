# CapCut Bridge for Claude Code

A connector (an MCP server) that lets Claude Code build **CapCut desktop projects** from video, photo and music files on your Mac. You tell Claude what you want, such as "cut a 30-second reel from this walkthrough with captions and music". Claude plans the edit and saves it as a new CapCut project. Then you open it in CapCut to review, adjust and export.

## What it can do

- Cut and order clips on the main track, with trims, speed changes and transitions
- Photos as clips, for example listing photos
- B-roll and picture-in-picture on upper tracks
- Music and voice tracks, with volume and fade in/out
- Titles and text overlays, with colour, bold, background box and outline
- Captions from an SRT file
- Vertical (1080x1920), horizontal (1920x1080) or any other size
- Revisions: Claude can pull up the plan for a project it built, change it and rebuild. The old version is backed up in `~/.capcut-bridge/backups`.

## What it can't do

- **It can't open or change projects you made in CapCut.** Newer CapCut versions encrypt their project files. The bridge only creates new projects, and replaces only projects it made itself.
- It doesn't export the final video. You do that in CapCut.
- CapCut-only extras like AI effects, stickers, templates and auto-captions are added in CapCut after the bridge builds the project.

## Setup (one time, about 5 minutes)

You need a Mac with CapCut desktop, [Homebrew](https://brew.sh) and Claude Code installed.

1. Open CapCut once and create any project, so CapCut makes its projects folder.
2. Copy this `capcut-bridge` folder somewhere permanent, such as your home folder. The bridge runs from this folder, so don't delete or move it later.
3. Open Terminal, go to the folder, and run the installer:

```bash
cd ~/capcut-bridge
```

```bash
./install.sh
```

The installer installs ffmpeg if it's missing, sets up the bridge in `~/.capcut-bridge`, and registers it with Claude Code as `capcut`.

4. Start Claude Code on your Mac (`claude` in Terminal, or the desktop app) and type `/mcp`. You should see **capcut** connected.
5. Ask Claude to check it: *"Run capcut_status."*

## How to use it

Talk to Claude normally. For example:

> Look at the videos in ~/Movies/123 Oak St. Make a 30-second vertical reel: open on the best exterior shot with the text "JUST LISTED", then kitchen, living room and backyard clips of about 3 seconds each with dissolves. Put ~/Music/upbeat.mp3 under it at low volume with a fade at the end. Call the project "123 Oak Reel".

> In "123 Oak Reel", swap the backyard clip for the pool shot and make the title gold.

Then open CapCut. If the new project doesn't show up, quit and reopen CapCut. Close a project in CapCut before you ask Claude to rebuild it.

**Captions:** the bridge places captions from an `.srt` file. If you don't have one, build the project without captions and use CapCut's own auto-captions.

**Keep your media where it is.** The CapCut project points to your original files. If you move or rename them, CapCut will show them as missing.

## Tools Claude gets

| Tool | What it does |
| --- | --- |
| `capcut_status` | Finds CapCut's projects folder and checks everything is ready |
| `list_projects` | Lists your CapCut projects and marks which ones the bridge made |
| `list_media` | Lists the media in a folder, with length and orientation |
| `probe_media` | Gives the details of specific files |
| `build_project` | Builds a CapCut project from an edit plan |
| `get_project_spec` | Gets the plan of a bridge-made project, for revisions |
| `list_effects` | Lists the transition names you can use |
| `configure` | Sets the projects folder or file layout by hand |

## Troubleshooting

**"Could not find CapCut's project folder."** In CapCut go to Settings > Projects and look at the draft location. Then tell Claude: *"configure the CapCut folder as &lt;that path&gt;"*.

**The project shows up but won't open, or opens empty.** CapCut has used two project file layouts over time. The bridge copies the one your existing projects use. If that doesn't work, ask Claude to *"configure layout legacy"* (or *"modern"*) and rebuild. If neither works, your CapCut version may reject outside projects. CapCut updates can change this without warning, because CapCut has no official API and this bridge works by writing its project files.

**Media shows as offline in CapCut.** The file was moved or renamed, or (in the Mac App Store version of CapCut) CapCut needs permission to read that folder. Re-link the file in CapCut, or keep your footage in your Movies folder.

## Credits

The CapCut project-file engine in `capcut_bridge/_engine` comes from [CapCutAPI / VectCutAPI](https://github.com/sun-guannan/CapCutAPI) (commit `e19f982`), Apache License 2.0. Its licence is at `capcut_bridge/_engine/LICENSE`. Changes made here: the unused `imageio` import is now optional, the Windows-only UI automation files were removed, and a crash when importing captions without a font was fixed (both edits are marked `capcut-bridge` in the code). The engine builds on pyJianYingDraft. CapCut is a trademark of its owner. This project isn't affiliated with or endorsed by CapCut.
