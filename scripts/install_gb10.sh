#!/usr/bin/env bash
# Install offline-clearance-blur on the Dell GB10 (ARM64, NVIDIA GB10, DGX OS / Ubuntu).
#   git clone https://github.com/balderasmx2/portable-clearance-blur ~/offline-clearance-blur
#   bash ~/offline-clearance-blur/scripts/install_gb10.sh
set -euo pipefail
cd "$(dirname "$0")/.."
command -v ffmpeg >/dev/null || sudo apt-get install -y ffmpeg
# The venv runs on the tool's own Python in .python/ (scripts/own_python.sh): Perplexity's sandbox only sees this
# folder, so it can neither exec nor read the stdlib of miniconda or /usr/lib.
step() { echo; echo "==> [$1/6] $2"; }
step 1 "Virtual env (.venv)"
bash scripts/own_python.sh
.venv/bin/pip install -q --upgrade pip
step 2 "This tool"
.venv/bin/pip install -q -e '.[test]'
# PyTorch with CUDA for ARM64 (sbsa). If this index has no wheel for your Python, try cu128, or plain `pip install torch`.
step 3 "PyTorch for the GPU (about 3 GB, progress bar below)"
.venv/bin/pip install --progress-bar on torch torchvision --index-url https://download.pytorch.org/whl/cu130 \
  || .venv/bin/pip install --progress-bar on torch torchvision
step 4 "transformers"
# d1-2B's own code breaks with transformers 5.25+, which pulls in the `kernels` package ("apply_rotary_pos_emb is
# not decorated with @use_kernel_forward_from_hub"). Below 5.25 kernels is optional; remove it if present.
.venv/bin/pip install --progress-bar on 'transformers>=5.19,<5.25' huggingface_hub
.venv/bin/pip uninstall -y -q kernels 2>/dev/null || true
step 5 "d1-2B model (about 4 GB, once; resumes if stopped)"
bash scripts/get_model.sh
echo; echo "==> Browser for the PDF report (.browsers/, about 150 MB)"
bash scripts/get_pdf_browser.sh || echo "No PDF browser: reports stay HTML + CSV."
step 6 "Check: GPU and model"
.venv/bin/clearance-blur doctor
echo; echo "==> Done. Safe to re-run this script: finished steps are skipped or fast."
