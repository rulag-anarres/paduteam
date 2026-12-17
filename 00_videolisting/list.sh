#!/usr/bin/env bash
# List the channel's regular videos into data/00_videolisting/videos.tsv (nothing is downloaded).
# One line per video, newest first: id, upload date (often empty), duration, title.
#
#   00_videolisting/list.sh            # https://www.youtube.com/@PaduTeam/videos
#   00_videolisting/list.sh shorts     # another tab: shorts or streams
#
# The other steps read data/00_videolisting/videos.tsv; run this again to pick up new videos.
set -euo pipefail
cd "$(dirname "$0")/.."
tab="${1:-videos}"
mkdir -p data/00_videolisting
out="data/00_videolisting/videos.tsv"; [ "$tab" = videos ] || out="data/00_videolisting/$tab.tsv"

yt-dlp --flat-playlist \
  --print "%(id)s	%(upload_date|)s	%(duration_string|)s	%(title)s" \
  "https://www.youtube.com/@PaduTeam/$tab" > "$out.tmp"
[ -s "$out.tmp" ] || { echo "nothing listed: $out left unchanged" >&2; rm -f "$out.tmp"; exit 1; }
mv "$out.tmp" "$out"
echo "$(wc -l < "$out") videos listed in $out"
