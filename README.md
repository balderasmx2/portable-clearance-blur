# Portable Clearance Blur

Describe who or what has no clearance, in plain English, and this tool blurs it in your clip. Everything runs on one
Dell GB10, with no cloud: the footage, the model and the report never leave the machine.

On a real shoot you often end up with people who never signed an appearance release, kids in the background,
brand logos nobody cleared, license plates and phone screens. Today someone scrubs the timeline and draws masks
by hand, or the footage goes to a cloud service. Footage like this is often under NDA and should not be uploaded.

```
clearance-blur run street.mov --preset faces --preset minors --preset logos --keep "The woman in the yellow dress"
```

You get:

- **The blurred clip**, same frame rate, timecode and audio as the original (H.264 or ProRes). The original is never touched.
- **A track for every person or object found**, with a thumbnail and timecode in and out. Mark anyone who *has* a
  release as **Cleared** and re-render: they stay sharp, everyone else stays blurred.
- **A clearance report for legal / E&O review** (PDF, HTML and CSV): which rule applied, what was blurred and
  what was left sharp, at which timecodes, who decided and why, SHA-256 hashes of the original and the blurred
  file, and sign-off lines for the editor and legal.

Perplexity Portable Computer drives it in local mode with PPLX 27B: you ask in words, the agent runs one command and
explains the result.

## How it works

1. **Sample frames.** 5 per second by default (`--every 0.2`), with their exact time in the clip.
2. **Ask d1 where things are.** Each sampled frame goes to **Liquid AI's open-weight decision model
   [d1-2B](https://huggingface.co/LiquidAI/d1-2B)**, running locally with `transformers` on the GB10's GPU. Every
   preset or description becomes a `boxes` question ("Every vehicle license plate."); d1 answers all of them in
   one pass with a box around each match. There is no detector to train: if you can describe it, you can blur it.
3. **Choose boxes.** Specks and duplicates are dropped, and anything a `--keep` question also found stays sharp.
4. **Link into tracks.** Boxes are linked across frames by overlap and motion, one track per person or object,
   bridged across missed frames, smoothed with a short straight-line fit, and held a little before and after
   each sighting, because a missed blur is worse than an extra one. A track seen only once is still blurred
   and flagged for review.
5. **Render.** Every frame is blurred (or pixelated, or blacked out) inside each track's box, with a soft edge
   outside it. The box itself is always fully covered.

The idea and the five steps come from Liquid AI's cookbook tutorial
[Blur anything in a video with d1](https://github.com/Liquid4All/cookbook/tree/main/examples/video-blur), which
uses Liquid's hosted d1 API. This project rewrites it from scratch to run fully offline on open weights, and adds
the clearance workflow: per-track cleared/blur decisions, presets for what usually lacks clearance, timecodes,
the report, a local UI and the Perplexity skill.

## Rules and the clearance report

The blur is not the point; any editor can draw a blur. The point is a record a lawyer or an insurer can sign.
Pick the rules that apply with `--policy` (repeatable). Each one turns on what it needs and is quoted in the report:

| `--policy` | Hides | To leave a track sharp, the reviewer must record |
|---|---|---|
| `no-releases` | every face | the release, or another reason the person may be shown |
| `mx-minors` | faces of minors (Mexico, INE guidelines on minors in political and electoral content) | consent of parents or guardians, and the minor's opinion from age 6 |
| `gdpr` | faces, plates, name tags, house numbers (EU) | the lawful basis, e.g. consent |
| `eo` | logos, brands, screens (E&O insurers and broadcasters) | the clearance or license reference |

Every track is blurred by default. A reviewer marks a track Cleared and writes the reason (`--track-note T02="Release
#0142"`); under a rule that needs a reason, the tool refuses to leave the track sharp without one. The report then
lists, for each track: thumbnail, what it is (MINOR flagged), rule, TC in and out, decision, reason, reviewer; plus
a decision log, the SHA-256 of the original and of the blurred clip, how the finder ran (model, frames checked, no
network), and sign-off lines. The PDF is printed locally with a headless browser when one is installed.

The rule texts are short summaries to make the report readable, not legal advice.

## Install on the GB10

```bash
git clone https://github.com/balderasmx2/portable-clearance-blur ~/offline-clearance-blur
bash ~/offline-clearance-blur/scripts/install_gb10.sh
```

The script makes a virtual env (with `--copies`, which the Perplexity sandbox needs), installs PyTorch for CUDA on
ARM64, `transformers`, downloads d1-2B once (about 4 GB; the only step that uses the network) and runs
`clearance-blur doctor`, which loads the model and times a test frame.

After pulling an update: `cd ~/offline-clearance-blur && git pull && .venv/bin/pip install -e .`

Everything lives in that one folder, Python included (`.python/`, fetched with uv): Perplexity's sandbox only sees
the folder, so a venv built on miniconda or the system Python makes it ask to run "outside the sandbox". An install
made before this change moves over with `bash ~/offline-clearance-blur/scripts/own_python.sh` (keeps the installed
packages, no big download).

### GPU speed from Perplexity: the finder service

Perplexity's sandbox does not expose the GPU, so a run started from the chat would load d1 on the CPU (about 10 min
for a short clip instead of seconds). Start the finder once, from a normal Terminal; it keeps d1 loaded on the GB10's
GPU and answers only on `127.0.0.1:8777`. Every run (from Perplexity, the UI or a Terminal) uses it automatically:

```bash
~/offline-clearance-blur/.venv/bin/clearance-blur finder              # leave this Terminal open
bash ~/offline-clearance-blur/scripts/finder_service.sh install       # or: start it at every login (systemd user service)
```

The run's JSON then says `... via local finder service (127.0.0.1)` in `detector.detail`, and `doctor` shows
`finder_service.running`. Without it, runs still work, on the GPU from a Terminal or on the CPU inside the sandbox.

## Use

```bash
B=~/offline-clearance-blur/.venv/bin/clearance-blur
$B run CLIP --preset faces                       # find, blur, report, in one go
$B run CLIP --preset minors --preset plates --blur "Every bottle label" --keep "The man in the grey suit"
$B run CLIP --policy no-releases --policy mx-minors --reviewer "Gilberto B."
$B render CLIP --cleared T02,T05 --track-note T02="Release #0142" --track-note T05="Release #0150"   # leave those sharp
$B scan CLIP --preset logos                      # only find and list, no render
$B ui --clip CLIP                                # local page: Scan, mark Cleared, Render, before/after wipe
$B presets                                       # the ready-made descriptions
$B doctor                                        # GPU and model check
$B finder                                        # keep d1 on the GPU for Perplexity runs (leave open)
```

Every command prints one JSON object. Options: `--style blur|pixelate|solid`, `--codec h264|prores`,
`--every 0.1` for fast motion, `-o FOLDER`. Output goes to a folder `<clip>_clearance/` next to the clip.

Presets: `faces`, `minors` (faces of minors), `minors-body`, `people` (whole bodies), `plates`, `logos`, `screens`, `documents`
(documents, ID cards, name tags, house numbers).

If the d1 weights are not installed yet, `--backend auto` (the default) falls back to OpenCV's face detector,
which only finds faces and ignores descriptions. The JSON says so in `notes`.

## With Perplexity Portable Computer (local mode)

1. Plugins > Add custom > Import from GitHub, with the folder URL
   `https://github.com/balderasmx2/portable-clearance-blur/tree/main/perplexity-plugin`.
2. New chat, choose **PPLX 27B** in the model selector (not "Standard"), check it says "You're working locally",
   and add the folder `~/offline-clearance-blur` through the chat's folder chip (the chat takes one folder, and
   the sandbox only sees that one). Put your clips in `~/offline-clearance-blur/demo/` (git-ignored); the tool, its
   venv and the model copy in `models/` are already there.
3. Prompt that names the skill and the exact command, for example:

   > Use the clearance-blur skill. Run exactly: `~/offline-clearance-blur/.venv/bin/clearance-blur run ~/offline-clearance-blur/demo/street.mp4 --preset faces --preset logos`

   Then: "T02 has a release, leave them sharp" and it re-renders with `--cleared T02`.

## Limits

- AI-assisted. d1 checks sampled frames and can miss a face or box something that is not one. Watch the
  blurred clip in full before delivery. Fast motion: use `--every 0.1`.
- The "minors" preset blurs people who *look* under 18. It is a safety net, not age verification.
- d1 does not know who has a release. You decide per track in the UI or with `--cleared`; `--keep` with a
  description ("the woman in the yellow dress") also works.
- The report's thumbnails show the unblurred subject so a person can match them to releases. Keep it internal.

## Tests

```bash
.venv/bin/python -m pytest -q
```

The tests make a synthetic clip with moving patterned "faces" and a "logo", replay known boxes (no model needed),
and check that no hidden pattern survives in any frame, that a cleared track stays sharp, that a missed sample
is bridged, and that frame count, audio and timecode are kept.

## License and credits

- This code: Apache-2.0 (see `LICENSE`).
- Model: [LiquidAI/d1-2B](https://huggingface.co/LiquidAI/d1-2B), under the LFM Open License v1.0 (free commercial
  use under USD 10M annual revenue; see the model page). The weights are not part of this repository; the install
  script downloads them from Hugging Face.
- Method: inspired by Liquid AI's cookbook example
  [video-blur](https://github.com/Liquid4All/cookbook/tree/main/examples/video-blur). No code was copied.
