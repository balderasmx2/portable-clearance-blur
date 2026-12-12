#!/usr/bin/env bash
# Headless Chromium for the PDF report, kept inside the tool folder (.browsers/) so runs from Perplexity's
# sandbox can print the report too. About 150 MB, once.
set -euo pipefail
cd "$(dirname "$0")/.."
export PLAYWRIGHT_BROWSERS_PATH="$PWD/.browsers"
.venv/bin/python -m pip install -q 'playwright>=1.45'
.venv/bin/python -m playwright install chromium || {
  echo "Chromium needs some system libraries; installing them (asks for your password):"
  sudo .venv/bin/python -m playwright install-deps chromium && .venv/bin/python -m playwright install chromium; }
echo "PDF browser ready in .browsers/"
