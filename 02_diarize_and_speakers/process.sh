#!/usr/bin/env bash
# Speaker-labelled transcripts for a few videos, end to end:
#   download audio -> speaker turns on the GPU PC -> merge with the YouTube
#   captions -> match voices with the registry -> ask a model to name new voices
#
#   02_diarize_and_speakers/process.sh -n 5            # the next 5 videos of data/00_videolisting/videos.tsv not done yet
#   02_diarize_and_speakers/process.sh ID [ID ...]     # these videos
#   02_diarize_and_speakers/process.sh --no-suggest …  # skip the naming step (no model call)
#   02_diarize_and_speakers/process.sh --download-only …   # stop after the audio download
#   02_diarize_and_speakers/process.sh --no-download …     # only videos whose audio is already here
#
# Safe to re-run: every step skips what already exists.
# Exit status: 0 done, 3 nothing left to do, 4 YouTube refused downloads,
# 5 the GPU PC does not answer, 1 other failure.
set -euo pipefail
cd "$(dirname "$0")/.."

# the name and network address of the GPU PC are settings of one's own network: they are read from the
# environment or from .local.env at the project root (GPU_HOST=..., GPU_MAC=...), which is not in version control
[ -f .local.env ] && { set -a; . ./.local.env; set +a; }
GPU_HOST="${GPU_HOST:?set GPU_HOST in .local.env: the GPU PC, as in ssh GPU_HOST}"
GPU_MAC="${GPU_MAC:-}"                         # for Wake-on-LAN; empty: the PC is not woken up
GPU_DIR='D:\paduteam'                          # holds .venv (see README)
HF_TOKEN_FILE="${HF_TOKEN_FILE:-$HOME/.hugginface-token}"
AUDIO_PAUSE_MIN="${AUDIO_PAUSE_MIN:-300}"      # seconds between two audio downloads: YouTube blocks
AUDIO_PAUSE_MAX="${AUDIO_PAUSE_MAX:-420}"      # after too many in a row. 300-420 = 1,060 videos in about 4.5 days
MAX_FAILURES=3                                 # a video whose download failed this often is left out of -n
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=6 -o ServerAliveInterval=30 "$GPU_HOST")

step() { echo "== [$(date +%H:%M:%S)] $*"; }

# first existing file matching a glob pattern, or nothing
first() { local f; for f in $1; do case "$f" in *.part|*.ytdl) continue ;; esac; [ -e "$f" ] && { echo "$f"; return 0; }; done; return 1; }

count=0; suggest=1; blocked=0; download=1; download_only=0; ids=()
while [ $# -gt 0 ]; do
  case "$1" in
    -n) count="$2"; shift 2 ;;
    --no-suggest) suggest=0; shift ;;
    --download-only) download_only=1; shift ;;
    --no-download) download=0; shift ;;
    -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
    *) ids+=("$1"); shift ;;
  esac
done
if [ "$count" -gt 0 ]; then
  # data/00_videolisting/videos.tsv order, with captions, without a labelled transcript yet
  while read -r id; do
    [ -e "data/02_diarize_and_speakers/diarized/$id.json" ] && continue
    fails=$(grep -c -x -F -e "$id" data/02_diarize_and_speakers/audio_failed.txt 2>/dev/null || true)
    [ "${fails:-0}" -ge "$MAX_FAILURES" ] && continue
    first "data/01_caption_and_metadata/vtt/*_$id.fr*.vtt" > /dev/null || continue
    ids+=("$id"); [ "${#ids[@]}" -ge "$count" ] && break
  done < <(awk '{print $1}' data/00_videolisting/videos.tsv)
fi
[ "${#ids[@]}" -gt 0 ] || { echo "nothing left to do (give -n N or video IDs)"; exit 3; }
echo "videos: ${ids[*]}"
mkdir -p data/02_diarize_and_speakers/audio data/02_diarize_and_speakers/turns data/02_diarize_and_speakers/diarized

# 1. audio
# Optional: YT_COOKIES in .local.env names a cookies file (Netscape format) of a YouTube account; the downloads are
# then made signed in. yt-dlp rewrites that file. Without it, or when the file is missing, nothing changes.
COOKIES=()
if [ -n "${YT_COOKIES:-}" ] && [ -f "$YT_COOKIES" ]; then COOKIES=(--cookies "$YT_COOKIES"); fi
need=()
for id in "${ids[@]}"; do
  [ -e "data/02_diarize_and_speakers/turns/$id.json" ] && continue
  first "data/02_diarize_and_speakers/audio/$id.*" > /dev/null || need+=("$id")
done
if [ "${#need[@]}" -gt 0 ] && [ "$download" -eq 1 ]; then
  step "downloading audio for ${#need[@]} video(s), ${AUDIO_PAUSE_MIN} to ${AUDIO_PAUSE_MAX} s pause between videos"
  k=0
  for id in "${need[@]}"; do
    k=$((k + 1))
    if out=$(yt-dlp "${COOKIES[@]}" -f "bestaudio[ext=webm]/bestaudio" --no-progress --quiet \
        --print "after_move:%(duration_string)s  %(title).60s" \
        -o "data/02_diarize_and_speakers/audio/%(id)s.%(ext)s" -- "$id" 2>&1); then
      f=$(first "data/02_diarize_and_speakers/audio/$id.*" || true)
      printf '  [%d/%d] %s  %s  %3d MB  %s\n' "$k" "${#need[@]}" "$(date +%H:%M:%S)" "$id" \
        "$(( $(stat -c %s "$f" 2>/dev/null || echo 0) / 1048576 ))" "$(echo "$out" | tail -1)"
    else
      printf '  [%d/%d] %s  %s  FAILED: %s\n' "$k" "${#need[@]}" "$(date +%H:%M:%S)" "$id" \
        "$(echo "$out" | grep -m1 ERROR | cut -c1-160)"
      if echo "$out" | grep -q "not a bot"; then
        echo "  YouTube is refusing further downloads for now: stopping the downloads here." >&2
        echo "  The videos already downloaded are processed; re-run later for the other $(( ${#need[@]} - k + 1 ))." >&2
        blocked=1
        break
      fi
      echo "$id" >> data/02_diarize_and_speakers/audio_failed.txt
    fi
    [ "$k" -lt "${#need[@]}" ] && sleep $(( AUDIO_PAUSE_MIN + RANDOM % (AUDIO_PAUSE_MAX - AUDIO_PAUSE_MIN + 1) ))
  done
fi

if [ "$download_only" -eq 1 ]; then
  [ "$blocked" -eq 0 ] || exit 4
  exit 0
fi

# 2. speaker turns on the GPU PC
todo=()
for id in "${ids[@]}"; do
  [ -e "data/02_diarize_and_speakers/turns/$id.json" ] && continue
  f=$(first "data/02_diarize_and_speakers/audio/$id.*" || true)
  [ -n "$f" ] && todo+=("$f") || echo "$id: no audio, skipped" >&2
done
if [ "${#todo[@]}" -gt 0 ]; then
  [ -s "$HF_TOKEN_FILE" ] || { echo "no Hugging Face token in $HF_TOKEN_FILE" >&2; exit 1; }
  if ! "${SSH[@]}" "echo up" > /dev/null 2>&1; then
    step "waking $GPU_HOST (up to 5 minutes)"
    [ -z "$GPU_MAC" ] || wakeonlan "$GPU_MAC" > /dev/null || true
    for _ in $(seq 1 60); do "${SSH[@]}" "echo up" > /dev/null 2>&1 && break; sleep 5; done
    "${SSH[@]}" "echo up" > /dev/null 2>&1 || { echo "$GPU_HOST does not answer SSH: power it on and re-run" >&2; exit 5; }
  fi
  step "copying ${#todo[@]} audio file(s) to $GPU_HOST"
  scp -q -o BatchMode=yes 02_diarize_and_speakers/diarize.py "$GPU_HOST:D:/paduteam/diarize.py"
  k=0
  for f in "${todo[@]}"; do
    k=$((k + 1)); printf '\r  [%d/%d] %s   ' "$k" "${#todo[@]}" "${f##*/}"
    scp -q -o BatchMode=yes "$f" "$GPU_HOST:D:/paduteam/audio/"
  done; echo
  step "diarizing ${#todo[@]} video(s) on $GPU_HOST (models take about 30 s to load)"
  names=$(printf '"audio\\%s" ' "${todo[@]##*/}")
  {
    printf '$env:HF_TOKEN = "%s"\n' "$(tr -d '\r\n ' < "$HF_TOKEN_FILE")"
    printf '$env:PYTHONIOENCODING = "utf-8"\nSet-Location %s\n' "$GPU_DIR"
    printf '& .venv\\Scripts\\python.exe diarize.py %s --out turns --diarize-only 2>&1 | ForEach-Object { "$_" } | Where-Object { $_ -match "real time|already done|models loaded|Error|Traceback|gated|HF_TOKEN" -and $_ -notmatch "torchcodec" }\n' "$names"
  } | "${SSH[@]}" 'powershell -NoProfile -Command -' 2>&1 | sed -u -E 's/hf_[A-Za-z0-9]+/hf_<redacted>/g; s/^/  /' | grep --line-buffered -v '^\s*$' || true
  for f in "${todo[@]}"; do
    id="${f##*/}"; id="${id%.*}"
    scp -q -o BatchMode=yes "$GPU_HOST:D:/paduteam/turns/$id.json" "data/02_diarize_and_speakers/turns/$id.json" 2>/dev/null \
      || echo "$id: no result came back from the GPU PC" >&2
  done
fi

# the PC's copy of an audio file is not needed once its turns are here (data/02_diarize_and_speakers/audio/ keeps the audio)
if "${SSH[@]}" "echo up" > /dev/null 2>&1; then
  gone=()
  while read -r name; do
    name="${name%$'\r'}"; id="${name%.*}"
    [ -n "$name" ] && [ -e "data/02_diarize_and_speakers/turns/$id.json" ] && gone+=("$name")
  done < <(printf '%s\n' 'Get-ChildItem D:\paduteam\audio -File | ForEach-Object { $_.Name }' \
             | "${SSH[@]}" 'powershell -NoProfile -Command -' 2>/dev/null || true)
  if [ "${#gone[@]}" -gt 0 ]; then
    printf 'Remove-Item -LiteralPath "D:\\paduteam\\audio\\%s"\n' "${gone[@]}" \
      | "${SSH[@]}" 'powershell -NoProfile -Command -' > /dev/null 2>&1 || true
    echo "  removed ${#gone[@]} processed audio file(s) from $GPU_HOST"
  fi
fi

# 3. captions + turns -> labelled transcript
step "merging captions and speaker turns"
done_ids=()
for id in "${ids[@]}"; do [ -e "data/02_diarize_and_speakers/turns/$id.json" ] && done_ids+=("$id"); done
if [ "${#done_ids[@]}" -eq 0 ]; then
  echo "no video got speaker turns" >&2
  [ "$blocked" -eq 1 ] && exit 4 || exit 1
fi
python3 -I 02_diarize_and_speakers/merge_captions.py "${done_ids[@]}" || true

# 4. voices
step "matching voices"
files=(); for id in "${done_ids[@]}"; do [ -e "data/02_diarize_and_speakers/diarized/$id.json" ] && files+=("data/02_diarize_and_speakers/diarized/$id.json"); done
python3 02_diarize_and_speakers/speakers.py update "${files[@]}"
if [ "$suggest" -eq 1 ]; then
  step "naming new voices (one model call per video with unnamed voices)"
  python3 02_diarize_and_speakers/speakers.py suggest
fi
step "done"
echo "data/02_diarize_and_speakers/diarized/<id>.txt, registry in data/02_diarize_and_speakers/speakers.json (02_diarize_and_speakers/speakers.py list)"
[ "$blocked" -eq 0 ] || exit 4
