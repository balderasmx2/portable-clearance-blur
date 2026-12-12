#!/usr/bin/env bash
# Download the open-weight d1-2B decision model (LiquidAI/d1-2B, about 4 GB) into the Hugging Face cache.
# This is the only step that uses the network. After it, every run is offline (the tool loads the model with
# local_files_only and never downloads on its own).
# License: LFM Open License v1.0 (free commercial use under USD 10M annual revenue). Read it on the model page.
set -euo pipefail
cd "$(dirname "$0")/.."
MODEL="${CLEARANCE_BLUR_MODEL:-LiquidAI/d1-2B}"
# Same pinned revision as clearance_blur/detect.py (weights AND the model's Python code).
REV="${CLEARANCE_BLUR_MODEL_REVISION:-8d1a2371d74692795ed438fef5c425f2978c80f0}"
.venv/bin/python - "$MODEL" "$REV" <<'PY'
import shutil, sys
from pathlib import Path
from huggingface_hub import snapshot_download
path = snapshot_download(sys.argv[1], revision=sys.argv[2])
# Copy it inside this folder too: Perplexity's sandbox only sees folders you add to the chat, not ~/.cache.
dest = Path("models") / sys.argv[1].split("/")[-1]
def copy(src, dst):  # skip files already copied; plain copy, so the copy stays writable (cache files are read-only)
    d = Path(dst)
    if d.is_file() and d.stat().st_size == Path(src).stat().st_size:
        return dst
    if d.exists():
        d.chmod(0o644)
    shutil.copyfile(src, dst)
    return dst
shutil.copytree(path, dest, symlinks=False, dirs_exist_ok=True, copy_function=copy)
(dest / "REVISION").write_text(sys.argv[2] + "\n")
print("model ready:", dest.resolve())
PY
