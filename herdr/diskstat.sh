#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" == "Darwin" ]]; then
  target="/System/Volumes/Data"
  [[ -d "$target" ]] || target="/"
  df -k "$target" 2>/dev/null | awk 'NR==2 {
    avail_gb = $4 / 1048576
    pct = $5
    if (avail_gb >= 100) printf "Disk %s (%.0fG free)\n", pct, avail_gb
    else printf "Disk %s (%.1fG free)\n", pct, avail_gb
  }'
else
  df -k / 2>/dev/null | awk 'NR==2 {
    avail_gb = $4 / 1048576
    pct = $5
    printf "Disk %s (%.0fG free)\n", pct, avail_gb
  }'
fi
