#!/usr/bin/env bash
# Run the d1 GPU finder as a systemd user service, so it starts at login and Perplexity runs use the GPU.
#   bash scripts/finder_service.sh install     # install, start, enable at login
#   bash scripts/finder_service.sh status|stop|uninstall
set -euo pipefail
cd "$(dirname "$0")/.."
UNIT="$HOME/.config/systemd/user/clearance-finder.service"
case "${1:-status}" in
  install)
    mkdir -p "$(dirname "$UNIT")"
    cat > "$UNIT" <<UNITEOF
[Unit]
Description=Portable Clearance Blur: d1-2B finder on the GPU (127.0.0.1 only)

[Service]
WorkingDirectory=$PWD
ExecStart=$PWD/.venv/bin/clearance-blur finder
Restart=on-failure

[Install]
WantedBy=default.target
UNITEOF
    systemctl --user daemon-reload
    systemctl --user enable --now clearance-finder.service
    echo "Started. Waiting for the model to load..."
    for _ in $(seq 60); do curl -s http://127.0.0.1:8777/health && echo && exit 0; sleep 1; done
    echo "Not answering yet: journalctl --user -u clearance-finder -n 50" ;;
  status) systemctl --user status clearance-finder.service --no-pager || true; curl -s http://127.0.0.1:8777/health; echo ;;
  stop) systemctl --user stop clearance-finder.service ;;
  uninstall) systemctl --user disable --now clearance-finder.service || true; rm -f "$UNIT"; systemctl --user daemon-reload ;;
esac
