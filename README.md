# Studio-HD

A desktop studio for creating YouTube thumbnails, Instagram reel covers and other social media graphics – and, since
version **2.0**, also for **editing gameplay recordings** (Video mode: YouTube videos and 9:16 Shorts from OBS
recordings). Python + PySide6 (Qt) + PyAV (FFmpeg), dark interface, Polish and English. Windows 10/11 (64-bit).

Source code: https://github.com/develoakment/studio-hd · license GPL-3.0-or-later · changes: [CHANGELOG.md](CHANGELOG.md)

## Running from source

Python 3.11–3.13:

```powershell
pip install -r requirements.txt
python -m studio_hd
```

Optional AI background removal (offline, a ~170 MB model is downloaded on first use):

```powershell
pip install "rembg[cpu]"
```

Tests: `python -m pytest` (about 10 min; performance tests only with `STUDIOHD_SLOW=1`).
The tests also guard translations (`tests/test_i18n.py` – every `tr("…")` string and every tooltip must have an entry
in `studio_hd/i18n/en.json`) and button tooltips.

## Windows installer

Ready-made installer: `build\installer\Studio-HD-Setup-<version>.exe`. It lets you install for the current user
(no administrator rights needed) or for all users. It creates a Start menu shortcut, optionally a desktop shortcut and
a `.shd` file association, as well as an uninstaller.

Rebuilding (requires Inno Setup 6: `winget install JRSoftware.InnoSetup`):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

`build.ps1` builds the program (PyInstaller, `packaging/studio_hd.spec`), runs `--selftest` on it, builds the
installer and writes the checksums to `build\installer\SHA256SUMS.txt`. The program alone, without the installer:
`build\dist\Studio-HD\Studio-HD.exe`.

Testing the packaged version: `Studio-HD.exe --selftest C:\some\folder [encoder,…]` – graphics (PNG export, project
save) and Video mode: generates a sample MP4, builds a sequence with two shots, a cross-dissolve and a title, exports
2 s (checks the frame count and audio), saves and loads the project, checks audio output. The result goes to
`selftest.txt`; exit code 0 = everything works. Encoders: `auto` (default), `h264_nvenc`, `h264_amf`, `h264_qsv`,
`libx264`, `h264_mf`, e.g. `--selftest C:\st auto,h264_mf`. Program data (encoder state) goes to `<folder>\data`.

AI background removal (rembg) is not included in the installer – it works in the version run from Python.

The 2.0 installer is larger than 1.0 because of the FFmpeg libraries from PyAV (about 65 MB, with the x264/x265/AV1
codecs) and Qt Multimedia (audio output). The program does not need a separate `ffmpeg.exe`.
Since 2.3.0 it also contains the speech recognition engine (CTranslate2 + faster-whisper, about +20 MB, installer
about 82 MB). Whisper models and the NVIDIA acceleration pack are not inside the installer – they are downloaded once
to `%LOCALAPPDATA%\StudioHD\models`, either in *Settings → Speech and captions* or on the installer's **Speech
recognition** page:

- the page describes every model (size, Polish quality, speed on a CPU, which computer it suits, whether it
  translates to English) and pre-selects the recommended one – *large-v3 turbo* when an NVIDIA card is detected,
  *small* otherwise (nothing when a model is already there); the *NVIDIA acceleration pack* is offered only with an
  NVIDIA card and is not pre-selected,
- selected models are downloaded during installation with progress, SHA-256 check and *Abort*; a network error never
  stops the installation – the model can be downloaded later in the program,
- models already installed are shown as *✓ installed* and never downloaded again on an update,
- silent installation downloads nothing unless asked: `Studio-HD-Setup.exe /VERYSILENT /MODELS=small,cuda`,
- when installing *for all users* from a different administrator account, the page only describes the models
  (they belong to the user's own `%LOCALAPPDATA%`),
- the uninstaller asks whether to remove the downloaded models too (default **No** – they are useful after
  reinstalling); a models folder moved in the program's settings is never touched.

## Video mode

The **Graphics mode / Video mode** switch is on the top bar – the same `.shd` project. A short guide is built into
the program: *Help → Getting started with Video Mode* (F1 also shows the shortcuts of every scheme).

- **OBS recordings**: MP4/MKV/MOV 1080p60 up to 2 h, every OBS audio track (game, microphone, Discord) on a separate
  audio track, variable frame rate (VFR) recordings. Recordings are **linked**, not copied.
- **Markers and episodes from OBS**: a small OBS script (*Settings → OBS → Save script*, then OBS *Tools → Scripts*) adds
  hotkeys for a marker, a highlight (start / end) and a chapter – they show up on the timeline together with the
  recording. When recording starts, OBS creates the next numbered episode folder from your folder template and records
  into it; *File → Episodes from OBS…* turns it into a project. *Record a new episode* (button or hotkey) starts
  recording straight away; *Record into a chosen project…* first shows a list of all your projects, and Studio-HD then
  offers to add the new recording to that project's timeline.
- **Timeline** with a choice of shortcut schemes (Base 1, Base 2 or your own, with conflict detection): cut, ripple delete, trimming, snapping,
  markers during playback (M), J/K/L, frame by frame, thumbnails and waveforms (growing from the bottom like in
  Camtasia, linear or dB scale), several sequences per project, **nested sequences**. **Copy / cut / paste clips**
  (Ctrl+C / X / V at the playhead, Ctrl+Shift+V paste with ripple, Ctrl+D duplicate, Ctrl+Alt+V paste attributes) –
  also between projects and windows; an image from the clipboard becomes a clip (Studio-HD 2.2).
- **Preview speed** 0.25×–10× (pitch-preserved audio up to 2×), playhead past the end of the project (Studio-HD 2.2).
- **Overlays and vertical layouts**: titles, shapes, images and saved elements from Graphics mode as clips; editing
  in the preview (move, scale, crop, rotate, masks, outline, shadow); 9:16 Shorts template (facecam + game, blurred
  background).
- **Animation**: keyframes with curves, 10 title animations (in / out / during) with their length visible and
  draggable on the timeline, zoom into a region, speed, freeze frame, reverse.
- **Audio**: volume and envelope, fade in/out, pan, **music ducking under voice**, normalization (−14 LUFS for
  YouTube), noise reduction, syncing two recordings by audio, voice-only export (WAV/MP3).
- **Voice-over recording** (Ctrl+Shift+R, ● under the preview, the *Voice* library tab): press ● while the video
  plays and the commentary lands on the timeline exactly where you spoke; retakes on a new *Voice 2* track or
  overwrite, I/O-range recording with auto-stop, normalization after recording; WAV 48 kHz files next to the
  project (Studio-HD 2.2.8).
- **Captions from voice** (offline speech recognition, Whisper): right-click a voice clip → *Generate captions
  from voice…* or the button in the *Voice* tab – this clip, the whole voice track or the I/O range; captions land on
  the *Captions – Voice* track, split between words, and hand-edited ones survive regenerating. Optionally after
  every recording. Models (tiny … large-v3, turbo by default with an NVIDIA card, small without) are downloaded in
  *Settings → Speech and captions* with resume and SHA-256 check; the optional *NVIDIA acceleration pack* makes
  recognition about 10× faster (10 min of speech in ~30 s on an RTX card). A glossary of game and character names
  fixes their spelling (Studio-HD 2.3.0).
- **Captions in other languages** (no API key): Whisper translates speech straight into English (*Caption
  language: English / Both* – a separate *(EN)* track), and **Translate with AI…** in the Script window copies the
  captions with a ready instruction for Claude.ai, ChatGPT or DeepL – paste the reply back and a new track in any
  language appears with the same timing, style and animations. Script track filter, **.srt per language**
  (`Episode.pl.srt`, `Episode.en.srt` for YouTube) and **.srt import** (own timing or matched to an existing track)
  (Studio-HD 2.3.0).
- **Transitions, effects, color**: 8 transitions (cross-dissolve, dip to black/white, slides…), effects (shake,
  flash, glitch, blur), color filters from Graphics mode and 8 presets, **chroma key** with an eyedropper in the
  preview (median of 5×5 pixels or a dragged area).
- **Highlights and Shorts in batches**: H marks a highlight while watching, highlights become 9:16 Shorts, all of
  them exported at once with a naming pattern.
- **Long videos**: YouTube chapters from markers (text for the video description), streaming export, low memory use
  at 2 h.
- **MP4 export** (H.264 + AAC, Ctrl+E): resolution, quality, file size limit, I/O range, loudness normalization,
  chapters to `.txt`.

### Hardware requirements

| | Minimum | Recommended (1080p60, videos 20 min – 2 h) |
|---|---|---|
| System | Windows 10 64-bit | Windows 11 64-bit |
| Processor | 4 cores (x86-64) | 6–8 cores |
| Memory | 8 GB | 16 GB |
| Graphics card | any (½ / ¼ preview, proxy files) | with an H.264 encoder: NVIDIA GTX 10xx / RTX, AMD RX 400+, Intel 6th gen+ |
| Disk | space for recordings + preview cache (up to 20 GB by default) | SSD for recordings and cache |
| Speech recognition (optional) | CPU, model *small* (0.5 GB): ~1.5 min per 10 min of speech | NVIDIA RTX + acceleration pack (1.5 GB), model *turbo* (1.6 GB): ~0.5 min |

The first time Video mode is opened, the program assesses the computer in a few seconds and, on a weaker one,
switches to a lighter preview and proxy files on its own. Export is always in full quality – a weaker computer
simply exports more slowly.

## Features

- **Projects** `.shd` (a zip with images – portable), autosave and crash recovery, recent projects, undo/redo.
- **Settings and themes** (Studio-HD 2.2): an OBS-style *Settings* window (categories on the left) with themes –
  Dark, Graphite, Light, High contrast – accent color and UI font size, applied live.
- **Updates**: once a day, at startup, the program checks GitHub Releases in the background for a newer version and
  shows everything that changed since the installed one, with *Update* (downloads the installer, verifies its SHA-256,
  closes the program, installs in place and starts it again), *Later* and *Skip this version*; manually: *Help → Check
  for updates…*. Only the version number and the changelog are fetched – no data about the user or projects is sent.
  Turned off in *Settings → General → Updates* (`STUDIOHD_NO_UPDATE_CHECK=1` disables the automatic check, e.g. in tests).
- **Asset library** (SQLite): importing files/folders (progress window with cancel and an error report), dragging
  from Explorer, pasting from the clipboard, types (photos, cut-out PNGs, backgrounds, icons, fonts, palettes, text
  styles), tags (`#tag` in the search box), favorites, filtering by dominant color, drag & drop onto the canvas.
- **Synced folders** (Studio-HD 2.2): *Import whole folder…* with *Sync this folder* – new files (e.g. OBS
  recordings, once they are fully written) are added to the library automatically and files deleted from disk
  disappear from it. A file you delete from the library does not come back (*Sync from scratch* restores it). The
  list of folders (collection, subfolders, *Sync now*) is in *Settings → Library*.
- **Video and audio in the library** (Studio-HD 2.0): import of MP4/MKV/MOV/WebM/…
  and MP3/WAV/FLAC/OGG/M4A/…, a thumbnail from a frame and the duration, **hover preview** (moving the mouse over the
  thumbnail scrubs through frames), details in the tooltip (resolution, fps, codec, all audio tracks – e.g. separate
  OBS tracks). **Video is only linked**, not copied (a 2 h recording is several GB); audio up to 200 MB is stored in
  the library. A moved file is marked "File missing" – *right-click → Locate file…*. Media in `.shd` projects is
  linked too: after moving the whole folder (project + recordings) they are found automatically; otherwise the
  program shows the *Locate missing files* window (searching a folder by name and content).
- **Graphics cards and weaker computers** (Video mode): export with the graphics card's encoder – **NVIDIA NVENC**
  (tested), **AMD AMF** and **Intel Quick Sync** (*implemented, but not yet tested on real AMD/Intel hardware*), then
  x264 (processor) and Windows Media Foundation (works on any Windows; when the card's driver rejects the settings,
  the program uses Microsoft's software encoder). When an encoder fails, the export automatically starts over with
  the next one. An encoder test you can run on any computer: `python -u tools/encoder_check.py` (a report with fps
  and PSNR to send back). The first time Video mode is opened, the program assesses the hardware in a few seconds;
  on a weak computer it switches to a lighter preview (¼) and **proxy files** – lighter 960×540 copies used only for
  the preview (export always uses the original). Settings → *Video mode – preview and hardware*: proxies
  *Automatic / Always / Never* (automatic: 4K, 10-bit HEVC/AV1, sparse keyframes, weak computer), cache limit
  (20 GB, least recently used files are cleaned up first), *Clear cache*, *Check again*. A single file: right-click
  the clip → *Create proxy file*.
- **Sound effects pack** (the *Studio-HD – efekty dźwiękowe* collection): whoosh, swish, pop, click, ding, bass drop,
  riser, impact, glitch, notification, shutter, error, coin, level up – synthesized by `tools/make_sfx.py`, CC0
  license (you can use them in any video). Once removed from the library, they don't come back.
- **Collections** (the ⚙ button next to the collection list or *Tools → Manage collections…*): creating, renaming
  (with merging), deleting just the collection or the collection together with its assets. Files of deleted assets
  are cleaned up from disk the next time the program starts.
- **Font import** (*File → Import fonts…*, the **+** button by the font list, dragging a file in):

  | Format | Support |
  |---|---|
  | `.ttf` TrueType, `.otf` OpenType | yes |
  | `.ttc` / `.otc` collections (several typefaces in one file) | yes – all typefaces are added |
  | `.woff` (WOFF 1.0) | yes – converted to TTF/OTF on import |
  | `.woff2`, `.eot`, `.fon`/`.fnt`, Type 1 (`.pfb`/`.pfm`) | no – the program explains why and what to do |

  Damaged files are rejected with a message. Imported fonts are available immediately and on every start.
- **Selecting multiple elements and groups**: Ctrl+click or Shift+click adds/removes an element from the selection,
  a marquee over empty space selects an area (with Ctrl/Shift – adds to the selection), `Ctrl+G` groups (a click
  selects the whole group, Alt+click a single element in it), the corners of the selection frame scale the whole
  group (Alt = from the center).
- **Saved elements** (`Ctrl+Alt+S` / *Object → Save selection as asset…*): the selection or group goes into the
  library as a single asset (type *Elements / groups*, with a collection and tags). Double-clicking or dragging
  inserts it into any project – as a group, scaled down if it doesn't fit the format. Images used are copied into
  the library.
- **Progress window** when importing, opening and saving a project, exporting, generating variants, in the image
  converter and when deleting assets/collections.
- **Tooltips**: hovering over any button shows its name, keyboard shortcut and a description of what it does.
- **Shapes**: rectangle, ellipse, triangle, line, arrows, star, polygon, speech bubble, badge, heart, check mark,
  cross; color/gradient fill, outline, shadow, glow, blend modes.
- **Text**: any fonts (system + imported, favorites), up to 3 outlines, gradient, words in `[brackets]` in the
  highlight color, a box behind the text, letter spacing, line spacing, wrapping, built-in and custom styles.
- **Images**: cropping and moving the content inside the frame (double-click), masks (rounded corners, circle),
  frame, sticker outline, magnifier (zoom into a region), palette from an image, AI background removal.
- **Gradients and rainbows in colors** (the 🌈 button next to every color): sticker outline, image frame, text
  outlines and fill, highlight, text background, shape fill and outline, brush, shadow and glow. Built-in patterns
  (rainbow, rainbow around, neon, fire, gold, chrome, holo, stripes…) or a custom gradient: colors on a bar,
  linear / radial / around-the-object type, angle, repeats and hard stripes. Text styles *Rainbow* and
  *Holo sticker*.
- **Non-destructive filters**: brightness, contrast, saturation, exposure, temperature, tint, grayscale, sepia,
  invert, blur, sharpen, vignette, posterize, threshold, duotone, colorize, color replace, grain + presets.
- **Brush**: pen, marker, highlighter, eraser – strokes as editable objects.
- **Sections and formats**: marking areas with roles (background, main subject, title, subtitle, logo, decoration),
  automatic generation of variants (YouTube, Reels/Shorts/TikTok, IG posts, Story, FB, X) with safe zones.
- **Layouts**: ready-made templates with placeholders (drag an image onto a section) and saving your own.
- **New graphic** (the **+** next to the artboard tabs, Studio-HD 2.2): a blank graphic in any format or custom size,
  a variant recalculated from the Master, a copy of the current one or a graphic from a layout.
- **Export** to PNG/JPG/WebP, scale, size limit (2 MB for YouTube), exporting all variants at once.
- **Feed preview** for YouTube / IG profile grid, layers, alignment, snapping, rulers, grid, eyedropper, emoji as
  stickers, batch image converter/compression.

Help and keyboard shortcuts (Graphics, Video mode – Base 1, Base 2 and your own schemes): `F1` in the app. Library data:
`%APPDATA%\StudioHD`.

## Logs and crashes

- Every run has its own folder `%APPDATA%\StudioHD\logs\<date>_<pid>\`: `app.log` (program log and Qt warnings),
  `fault.txt` (Python stack trace on a native crash), `report.txt` (the report shown to the user).
  The last 20 runs are kept. Shortcut: *Help → Open logs folder*.
- `Studio-HD.exe` acts as a lightweight supervisor: the actual program starts as a child process (`--child`). When the
  program crashes (including a native crash in Qt) or cannot start, instead of closing silently it shows a window
  with an error code, a description, a report to copy, the path to the logs and a restart button.
- An unhandled Python exception during work doesn't close the program – it shows a window with an error code and the
  program keeps running.
- Error codes: `SHD-N-C0000005` – native crash (Windows exception code), `SHD-S-xxxxxx` – startup error,
  `SHD-E-xxxxxx` – error during work (the same error in the same place always has the same code).
- The error report also has a **Video mode** section: PyAV/FFmpeg versions, graphics cards, the hardware assessment
  result, the last export (encoder, result), the last change on the timeline and the encoder state
  (tested / unreliable).
- Diagnostics: `--no-supervisor` (without the supervisor), `STUDIOHD_DEBUG=1` (detailed log),
  `STUDIOHD_CRASH_TEST=native|error|startup` (triggers a test crash to check the error window).
Custom fonts can also be dropped into `studio_hd/resources/fonts` – they are loaded at startup.

## License

Studio-HD is free software licensed under the **GNU General Public License v3.0 or later**
(`GPL-3.0-or-later`) – the full text is in the [LICENSE](LICENSE) file. You may use, modify and distribute it,
including in a modified version, provided you make the source code available under the same license.
The program comes with no warranty.

Source code of every version (tag `vX.Y.Z`) together with the installer build scripts:
https://github.com/develoakment/studio-hd. The *Help → About* window shows the license, a link to the source and
library versions.

Licenses of libraries and codecs (Qt – LGPL, FFmpeg with x264/x265 – GPL and others):
[THIRD-PARTY-LICENSES.md](THIRD-PARTY-LICENSES.md). Sounds from the effects pack – CC0.
