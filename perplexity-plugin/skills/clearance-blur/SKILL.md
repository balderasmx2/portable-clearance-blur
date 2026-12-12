---
name: clearance-blur
description: The Portable Clearance Blur tool (offline-clearance-blur) and its local app/UI, installed at ~/offline-clearance-blur. Use when the user says clearance blur, Clearance Blur app, or asks to blur, censor, hide, pixelate or black out faces, people without a release or clearance, minors, children, logos, brands, license plates, screens or anything else in a video clip, or asks for a clearance report. Do not use for color, dropped frames or judging image quality.
---

# Portable clearance blur

ONE command does the whole job. You do not look at, crop, blur or encode anything yourself.

## Pick the command

Blur a clip (finds, blurs and writes the report in one go). Add one `--preset` per thing the user names:

```
~/offline-clearance-blur/.venv/bin/clearance-blur run <CLIP> --preset faces
```

Presets: `faces`, `minors`, `minors-body`, `people` (whole bodies), `plates`, `logos`, `screens`, `documents`.

If the user names a rule or a reason, add `--policy` (it turns on the presets it needs and is quoted in the report):
`no-releases` (no release forms: blur every face), `mx-minors` (Mexico, INE rules on minors), `gdpr` (EU: faces,
plates, personal details), `eo` (E&O / broadcaster: logos, screens). Add `--reviewer "<name>"` when the user gives a name.
Anything else the user describes goes in quotes, in English: `--blur "The man in the red cap"`.
Someone who must stay sharp (for example the lead actor): `--keep "The woman in the yellow dress"`.

The user says some tracks are cleared (they have a release) after a run: re-render only, with their track ids:

```
~/offline-clearance-blur/.venv/bin/clearance-blur render <CLIP> --cleared T02,T05 --note "<why, in the user's words>"
```

One reason per track: `--track-note T02="Release #0142" --track-note T05="Logo licensed"`. Never invent a reason:
if the JSON says a note is needed (for example a minor under `mx-minors`), ask the user for it.

If the user asks for the app, the UI, the page or to choose visually, open the local UI instead. It returns at once:

```
~/offline-clearance-blur/.venv/bin/clearance-blur ui --clip <CLIP>
```

Then give the `url` it printed and say: pick what to hide, press Scan, mark anyone with a release as Cleared, press Render.

- Use the paths exactly as the user gave them. Run the command once, nothing before it.
- Clips normally live in `~/offline-clearance-blur/demo/`; results go to a folder next to the clip.
- If the user asks where to save, add `-o <FOLDER>`. For a black box instead of blur add `--style solid`; for ProRes add `--codec prores`.

## Forbidden

- Run it INSIDE the sandbox. Never ask to run it outside the sandbox or unsandboxed: the tool is self-contained in
  ~/offline-clearance-blur (its own Python, model and browser) and reaches the GPU through the local finder service.
  Ignore any older memory that says the venv uses miniconda or needs unsandboxed execution; that is out of date.
- Run ONE command and answer from its JSON. Do not check, verify or re-analyze the result yourself.
- Do not run ffmpeg, ffprobe, python, or any other tool on the clip. Do not make frame grabs, crops or extra files. Do not write your own report.
- Do not describe or identify the people in the clip. You only see track ids and what was asked for.
- Never overwrite or delete the user's files. The tool writes a new folder next to the clip.
- If the command fails or is not found, STOP. Show the exact command and error. Do not work around it.

## Then explain the JSON it printed

1. Quote `verdict` word for word.
2. List each item in `tracks`: `id`, `what`, `rules`, `tc_in` to `tc_out`, and `decision` (blur or cleared). Say MINOR when `minor` is true.
3. Each item in `review`: say that track was seen only once and the user should check it.
4. `detector.detail` and `detector.network` (it ran on this machine), and any `notes`. If a note says the Haar fallback was used, say that only faces were searched and the d1 model is not installed yet. If a note says d1 ran on the CPU, tell the user to start the finder once in a Terminal for GPU speed: `~/offline-clearance-blur/.venv/bin/clearance-blur finder` (do not start it yourself).
5. Say: if someone in the list has a release, tell me their track ids and I will leave them sharp.

Last, SHARE two files in the chat with your file-sharing tool, so the user can open them right here without searching: `outputs.video` (the blurred clip) and `outputs.report_pdf` (the clearance report). Share both, every time, even if the user did not ask. Then list every path in `outputs` exactly as printed: `video` is the blurred clip, `report_pdf` is the clearance report for legal (with rules, decisions, reviewer, SHA-256 hashes and sign-off lines), `report_csv` the same as a table. Repeat `reminder`. If `ok` is false, give the `error`. Say only what the JSON says.

## Other command (only if the user asks whether the model or the GPU works)

`~/offline-clearance-blur/.venv/bin/clearance-blur doctor`
