#!/usr/bin/env bash
set -eu

if command -v nvidia-smi >/dev/null 2>&1; then
  nvidia-smi --query-gpu=utilization.gpu,memory.used,memory.total --format=csv,noheader,nounits 2>/dev/null \
    | awk -F', ' 'NR==1 {printf "GPU %d%% %.1f/%.0fG\n", $1, $2/1024, $3/1024}'
  exit 0
fi

if [[ "$(uname -s)" == "Darwin" ]]; then
  ioreg -r -d 1 -w 0 -c IOAccelerator 2>/dev/null | awk '
    !found && /"PerformanceStatistics"/ {
      util = -1
      mem = 0
      if (match($0, /"Device Utilization %"=([0-9]+)/)) {
        s = substr($0, RSTART, RLENGTH)
        sub(/.*=/, "", s)
        util = s + 0
      }
      if (match($0, /"In use system memory"=([0-9]+)/)) {
        s = substr($0, RSTART, RLENGTH)
        sub(/.*=/, "", s)
        mem = s + 0
      }
      if (util >= 0) {
        mem_gb = mem / 1073741824
        if (mem_gb >= 0.1) printf "GPU %d%% %.1fG\n", util, mem_gb
        else printf "GPU %d%%\n", util
        found = 1
      }
    }
  '
fi
