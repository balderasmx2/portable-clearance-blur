"""Clearance report for legal / E&O review: what was hidden, under which rule, at which timecodes, who decided
what, and the file hashes. HTML (also printed to PDF when a browser is available) and CSV."""

from __future__ import annotations

import csv
import html
import os
import shutil
import subprocess
from pathlib import Path

from .presets import DISCLAIMER

DECISION_TEXT = {"blur": "Blurred", "cleared": "Left sharp (cleared)", "kept": "Left sharp (kept)",
                 "pending": "Not rendered yet"}


def _csv(path: Path, data: dict) -> None:
    rows = data["tracks"]
    render = data.get("render") or {}
    with path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["# clip", data["clip"]["path"]])
        for p in data.get("policies") or []:
            w.writerow(["# rule", p["label"], p["text"]])
        for k, v in (render.get("hashes") or {}).items():
            w.writerow([f"# sha256 {k}", v["file"], v["sha256"]])
        w.writerow(["track", "what", "rule", "minor", "tc_in", "tc_out", "seconds", "decision", "note",
                    "decided_by", "sightings", "confirmed", "confidence_max"])
        for t in rows:
            w.writerow([t["id"], "; ".join(t["what"]), "; ".join(t.get("rules") or []),
                        "yes" if t.get("minor") else "no", t["tc_in"], t["tc_out"], t["seconds"],
                        DECISION_TEXT.get(t["decision"], t["decision"]), t.get("note", ""), t.get("decided_by", ""),
                        t["sightings"], "yes" if t["confirmed"] else "no (single sighting)",
                        t["conf_max"] if t["conf_max"] is not None else ""])


def _html(data: dict) -> str:
    e = html.escape
    clip = data["clip"]
    det = data["detector"]
    rows = data["tracks"]
    render = data.get("render") or {}
    final = bool(render)
    n_blur = sum(t["decision"] == "blur" for t in rows)
    n_clear = sum(t["decision"] in ("cleared", "kept") for t in rows)
    n_minor = sum(bool(t.get("minor")) for t in rows)
    n_review = sum(not t["confirmed"] for t in rows)
    pct = f"{100 * render['frames_with_blur'] / max(1, render['frames']):.0f}%" if final else "–"

    trs = []
    for t in rows:
        tags = []
        if t.get("minor"):
            tags.append('<span class="tag minor">MINOR</span>')
        if not t["confirmed"]:
            tags.append('<span class="tag rev">SEEN ONCE · REVIEW</span>')
        cls = {"blur": "b", "cleared": "c", "kept": "c"}.get(t["decision"], "p")
        note = f'<div class="n">{e(t["note"])}</div>' if t.get("note") else ""
        trs.append(
            f'<tr><td><img src="{e(t["thumb"])}" alt=""></td><td><b>{e(t["id"])}</b></td>'
            f'<td>{e(", ".join(t["what"]))}<div>{"".join(tags)}</div></td>'
            f'<td class="rule">{e("; ".join(t.get("rules") or []))}</td>'
            f'<td class="tc">{e(t["tc_in"])}<br>{e(t["tc_out"])}</td><td>{t["seconds"]:.1f}s</td>'
            f'<td><span class="d {cls}">{e(DECISION_TEXT.get(t["decision"], t["decision"]))}</span>{note}</td>'
            f'<td>{e(t.get("decided_by") or "–")}</td></tr>')
    pols = "".join(f'<div class="pol"><b>{e(p["label"])}</b><br>{e(p["text"])}</div>' for p in data.get("policies") or [])
    if not pols:
        pols = '<div class="pol">No rule preset chosen: the user asked directly for what is listed below.</div>'
    asked = "".join(f"<li>{e(v)}</li>" for k, v in data["asked"].items() if k.startswith("blur"))
    kept = "".join(f"<li>{e(v)}</li>" for k, v in data["asked"].items() if k.startswith("keep")) or "<li>nothing</li>"
    log = "".join(
        f'<tr><td class="tc">{e(x["time"])}</td><td>{e(x["reviewer"])}</td><td>{e(x["action"])}</td>'
        f'<td>blurred {e(", ".join(x["blurred"]) or "none")}; cleared {e(", ".join(x["cleared"]) or "none")}'
        f'{"; kept by description " + e(", ".join(x["kept"])) if x.get("kept") else ""}'
        f'{" · " + e(x["note"]) if x.get("note") else ""}</td></tr>' for x in data.get("log") or [])
    hashes = "".join(f'<tr><td>{e(k)}</td><td>{e(v["file"])}</td><td class="h">{e(v["sha256"])}</td></tr>'
                     for k, v in (render.get("hashes") or {}).items())
    status = "FINAL" if final else "DRAFT · not rendered yet"

    return f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>Clearance report: {e(Path(clip['path']).name)}</title>
<style>
@page{{size:Letter;margin:14mm 12mm}}
body{{font:11.5px/1.45 Inter,system-ui,-apple-system,"Segoe UI",Arial,sans-serif;color:#17202a;margin:24px auto;max-width:980px;-webkit-print-color-adjust:exact;print-color-adjust:exact}}
@media print{{body{{margin:0;max-width:none}}tr,.pol,.sign{{break-inside:avoid}}h2{{break-after:avoid}}}}
.top{{display:flex;justify-content:space-between;align-items:flex-end;background:linear-gradient(120deg,#00447c 0%,#0076ce 75%);color:#fff;padding:16px 20px 14px;border-radius:8px}}
.top .sub{{color:#cfe6f8}}.brand{{font-size:10.5px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;color:#9fd3ff}}
h1{{font-size:24px;margin:2px 0 2px;color:#fff}}h2{{font-size:13px;color:#00447c;margin:18px 0 6px;text-transform:uppercase;letter-spacing:.05em}}
.sub{{color:#5b6270}}.status{{font-weight:800;color:{'#00447c' if final else '#7a4a00'};background:{'#fff' if final else '#ffe1a8'};border-radius:4px;padding:3px 10px;font-size:11px}}
.tiles{{display:grid;grid-template-columns:repeat(6,1fr);gap:8px;margin-top:12px}}
.tile{{background:#e6f2fb;border-top:4px solid #0076ce;border-radius:6px;padding:8px 10px}}.tile b{{display:block;font-size:21px;color:#00447c}}.tile span{{color:#3b4f63;font-size:10.5px}}
.pol{{margin:6px 0;padding:8px 10px;border-left:4px solid #0076ce;background:#eef6fc;border-radius:3px}}
table{{border-collapse:collapse;width:100%}}td,th{{border-bottom:1px solid #dde3ea;padding:5px 6px;text-align:left;vertical-align:middle}}
th{{background:#0076ce;color:#fff;font-weight:700;font-size:10.5px;text-transform:uppercase}}tbody tr:nth-child(even) td{{background:#f4f9fd}}img{{height:46px;border-radius:3px}}
.tc{{font-family:ui-monospace,Menlo,monospace;font-size:11px;white-space:nowrap}}.h{{font-family:ui-monospace,monospace;font-size:10px;word-break:break-all}}
.rule{{font-size:10.5px;color:#3b4150;max-width:170px}}
.d{{padding:2px 7px;border-radius:9px;font-size:10.5px;white-space:nowrap}}.d.b{{background:#e3f1ea;color:#1d6b4c}}.d.c{{background:#fff1d1;color:#7a5600}}.d.p{{background:#eef0f3}}
.tag{{display:inline-block;font-size:9px;font-weight:700;padding:1px 6px;border-radius:7px;margin:2px 4px 0 0}}.minor{{background:#fde2e1;color:#9b1c1c}}.rev{{background:#fff1d1;color:#7a4a00}}
.n{{font-size:10.5px;color:#5b6270;margin-top:2px}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:4px 24px}}ul{{margin:2px 0 0 16px;padding:0}}
.sign{{display:grid;grid-template-columns:1fr 1fr;gap:28px;margin-top:10px}}.line{{border-bottom:1px solid #17202a;height:30px}}.lab{{color:#5b6270;font-size:10.5px}}
.foot{{margin-top:14px;padding:10px 12px;background:#00447c;border-radius:6px;color:#e8f2fb;font-size:10.5px}}
</style></head><body>
<div class="top"><div><div class="brand">Portable Clearance Blur · Dell GB10</div><h1>Clearance report</h1><div class="sub">{e(Path(clip['path']).name)} · made locally on the Dell GB10, nothing uploaded</div></div>
<div style="text-align:right"><span class="status">{status}</span><div class="sub">{e(render.get('created') or data['created'])}</div></div></div>

<div class="tiles">
<div class="tile"><b>{len(rows)}</b><span>tracks found</span></div><div class="tile"><b>{n_blur if final else '–'}</b><span>blurred</span></div>
<div class="tile"><b>{n_clear if final else '–'}</b><span>left sharp by reviewer</span></div><div class="tile"><b>{n_minor}</b><span>minors</span></div>
<div class="tile"><b>{n_review}</b><span>seen once, review</span></div><div class="tile"><b>{pct}</b><span>frames with a blur</span></div></div>

<h2>Rules applied</h2>{pols}
<div class="grid" style="margin-top:6px"><div><b>Asked to hide</b><ul>{asked}</ul></div><div><b>Asked to keep sharp</b><ul>{kept}</ul></div></div>

<h2>Tracks</h2>
<table><thead><tr><th></th><th>Track</th><th>What</th><th>Rule</th><th>TC in / out</th><th>On screen</th><th>Decision</th><th>Decided by</th></tr></thead>
<tbody>{''.join(trs) or '<tr><td colspan=8>Nothing found.</td></tr>'}</tbody></table>

<h2>Decision log</h2>
<table><thead><tr><th>Time</th><th>Reviewer</th><th>Action</th><th>Detail</th></tr></thead>
<tbody>{log or '<tr><td colspan=4>No render yet.</td></tr>'}</tbody></table>

<h2>Chain of custody</h2>
<table><tbody>{hashes or '<tr><td colspan=3>Hashes are added when the clip is rendered.</td></tr>'}
<tr><td>clip</td><td colspan=2>{e(clip['path'])} · {clip['width']}x{clip['height']} · {e(clip['fps'])} fps · {clip['frames']} frames · starts {e(clip['tc_start'])}</td></tr>
<tr><td>finder</td><td colspan=2>{e(det['detail'])} · {det['samples']} frames checked, one every {det['every_s']} s · network: {e(det.get('network', ''))}</td></tr>
<tr><td>tool</td><td colspan=2>{e(data.get('tool', ''))} {e(data.get('version', ''))}{(' · output ' + e(render.get('style', '')) + ', ' + e(render.get('codec', ''))) if final else ''}</td></tr></tbody></table>

<h2>Sign-off</h2>
<div class="sign"><div><div class="line"></div><div class="lab">Editor / post supervisor · name, signature, date</div></div>
<div><div class="line"></div><div class="lab">Legal / clearance · name, signature, date</div></div></div>

<div class="foot">AI-assisted: the finder checks sampled frames and can miss a face or a logo, or box something that is not
one. Watch the blurred clip in full before delivery. Voice, names said aloud and other non-visual identifiers are not
processed. Thumbnails show the unblurred subject so a person can match it to releases: keep this report internal.
{e(DISCLAIMER)}</div>
</body></html>"""


def to_pdf(html_path: Path) -> Path | None:
    """Print the report to a Letter PDF with a local headless browser, if one is installed."""
    pdf = html_path.with_suffix(".pdf")
    # the browser lives inside the tool folder (scripts/get_pdf_browser.sh), where Perplexity's sandbox can reach it
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", str(Path(__file__).resolve().parents[1] / ".browsers"))
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            b = p.chromium.launch()
            page = b.new_page()
            page.goto(html_path.resolve().as_uri())
            page.pdf(path=str(pdf), format="Letter", print_background=True,
                     margin={"top": "12mm", "bottom": "12mm", "left": "10mm", "right": "10mm"})
            b.close()
        return pdf
    except Exception:  # noqa: BLE001
        pass
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "microsoft-edge"):
        exe = shutil.which(name)
        if not exe:
            continue
        r = subprocess.run([exe, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
                            f"--print-to-pdf={pdf}", html_path.resolve().as_uri()], capture_output=True, timeout=120)
        if r.returncode == 0 and pdf.is_file():
            return pdf
    return None


def write(out: Path, data: dict, pdf: bool = False) -> dict:
    csv_path = out / "clearance_report.csv"
    _csv(csv_path, data)
    html_path = out / "clearance_report.html"
    html_path.write_text(_html(data))
    res = {"report_html": str(html_path), "report_csv": str(csv_path)}
    if pdf:
        p = to_pdf(html_path)
        res["report_pdf"] = str(p) if p else "not made: no local browser found (open report_html and print to PDF)"
    return res
