#!/usr/bin/env bash
set -euo pipefail

if [[ "$(uname -s)" == "Darwin" ]]; then
  ncpu=$(sysctl -n hw.ncpu 2>/dev/null || echo 1)
  cpu=$(ps -A -o %cpu 2>/dev/null | awk -v n="$ncpu" 'NR>1 {s+=$1} END {v=s/n; if (v>100) v=100; printf "%.0f", v}')

  total_bytes=$(sysctl -n hw.memsize 2>/dev/null || echo 0)
  mem=$(vm_stat 2>/dev/null | awk -v total="$total_bytes" '
    NR==1 {
      if (match($0, /[0-9]+/)) pagesize = substr($0, RSTART, RLENGTH) + 0
      else pagesize = 16384
    }
    /^Anonymous pages:/ { gsub(/[^0-9]/, "", $3); anon = $3 + 0 }
    /^Pages purgeable:/ { gsub(/[^0-9]/, "", $3); purge = $3 + 0 }
    /^Pages wired down:/ { gsub(/[^0-9]/, "", $4); wired = $4 + 0 }
    /^Pages occupied by compressor:/ { gsub(/[^0-9]/, "", $5); comp = $5 + 0 }
    END {
      used = (anon - purge + wired + comp) * pagesize
      if (used < 0) used = 0
      used_gb = used / 1073741824
      total_gb = total / 1073741824
      if (total_gb > 0) printf "%.1f/%.0fG", used_gb, total_gb
      else printf "%.1fG", used_gb
    }
  ')
  printf "CPU %s%% RAM %s\n" "${cpu:-0}" "${mem:-?}"
else
  # Linux fallback
  cpu=$(awk '/^cpu / {u=$2+$4; t=$2+$4+$5; if (t>0) printf "%.0f", u*100/t}' /proc/stat 2>/dev/null || echo 0)
  mem=$(free -b 2>/dev/null | awk '/^Mem:/ {printf "%.1f/%.0fG", $3/1073741824, $2/1073741824}')
  printf "CPU %s%% RAM %s\n" "${cpu:-0}" "${mem:-?}"
fi
