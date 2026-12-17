#!/usr/bin/env bash
# Fetch captions + metadata for every video in data/00_videolisting/videos.tsv. No video/audio is downloaded.
# Safe to re-run: videos already recorded in data/01_caption_and_metadata/done.txt are skipped.
set -uo pipefail
list="$(realpath "${1:-data/00_videolisting/videos.tsv}")"   # optional: another list file, same format
cd "$(dirname "$0")/.."

mkdir -p data/01_caption_and_metadata/vtt data/01_caption_and_metadata/transcripts

# Optional: YT_COOKIES in .local.env names a cookies file of a YouTube account (as in step 02); the requests are then
# made signed in, which YouTube asks for some videos (age check). Without it nothing changes.
[ -f .local.env ] && . ./.local.env
COOKIES=()
if [ -n "${YT_COOKIES:-}" ] && [ -f "$YT_COOKIES" ]; then COOKIES=(--cookies "$YT_COOKIES"); fi
awk '{print $1}' "$list" | sed 's|^|https://www.youtube.com/watch?v=|' > data/01_caption_and_metadata/urls.txt

yt-dlp "${COOKIES[@]}" --skip-download \
  --write-subs --write-auto-subs --sub-langs "fr.*" --sub-format vtt \
  --print-to-file "%(.{id,title,upload_date,duration,view_count,webpage_url,description})+j" data/01_caption_and_metadata/metadata.jsonl \
  --download-archive data/01_caption_and_metadata/done.txt --force-write-archive \
  --sleep-requests 1 --sleep-interval 2 --max-sleep-interval 6 \
  -o "data/01_caption_and_metadata/vtt/%(upload_date)s_%(id)s.%(ext)s" \
  -a data/01_caption_and_metadata/urls.txt
status=$?

# One row per video, newest first, real UTF-8 (an interrupted run can leave a duplicate row).
if [ -s data/01_caption_and_metadata/metadata.jsonl ]; then
  jq -c -s 'group_by(.id) | map(last) | sort_by(.upload_date) | reverse | .[]' data/01_caption_and_metadata/metadata.jsonl > data/01_caption_and_metadata/metadata.jsonl.tmp \
    && mv data/01_caption_and_metadata/metadata.jsonl.tmp data/01_caption_and_metadata/metadata.jsonl
fi

python3 -I 01_caption_and_metadata/vtt2txt.py data/01_caption_and_metadata/vtt data/01_caption_and_metadata/transcripts

echo "videos listed:      $(wc -l < "$list")"
echo "metadata rows:      $(wc -l < data/01_caption_and_metadata/metadata.jsonl 2>/dev/null || echo 0)"
echo "transcripts:        $(find data/01_caption_and_metadata/transcripts -name '*.txt' | wc -l)"
[ "$status" -eq 0 ] || echo "yt-dlp reported errors (exit $status); re-run to retry the missing ones." >&2
exit "$status"
