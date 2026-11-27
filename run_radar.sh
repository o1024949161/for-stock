#!/usr/bin/env bash
# run_radar.sh D — ★v69.1 돌파 레이더 단독 PDF: 스캔(screen_plus) → PDF(radar_pdf) → 게이트(radar_gate)
#   D = 직전 완료 세션(python3 asof.py 마감). 예) bash run_radar.sh 2026-11-27
set -e
D="${1:?기준일 필요: YYYY-MM-DD (python3 asof.py 마감)}"
cd "$(dirname "$0")"
export BRIEF_QUIET=1 YF_ASOF="$D"
python3 screen_plus.py "$D" || { echo "⚠ 스캔 1차 실패 — 재실행"; sleep 5; python3 screen_plus.py "$D"; }
python3 radar_pdf.py "$D"
python3 radar_gate.py "$D"
echo "✅ radar_${D}.pdf — 게이트 전면 통과"
