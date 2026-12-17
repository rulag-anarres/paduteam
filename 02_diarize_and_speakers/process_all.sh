#!/usr/bin/env bash
# Process every remaining video, one after the other, until none is left.
#
#   02_diarize_and_speakers/process_all.sh
#   02_diarize_and_speakers/process_all.sh --no-suggest     # options are passed to 02_diarize_and_speakers/process.sh
#
# Downloading is the slow part (one video every PAUSE_MIN to PAUSE_MAX seconds,
# to stay under YouTube's limit), so the waiting time is used for the rest:
# as soon as a video's audio is here it goes to the GPU PC, is merged with its
# captions and gets its voices matched and named. A labelled transcript
# arrives every few minutes.
#
# - YouTube refuses downloads: waits BLOCK_WAIT, then goes on.
# - The GPU PC does not answer: downloads go on, and the videos waiting are
#   processed together when it is back.
# - Stop with Ctrl-C and restart at any time: finished work is skipped.
# The output is also appended to data/02_diarize_and_speakers/process_all.log.
set -uo pipefail
cd "$(dirname "$0")/.."
PAUSE_MIN="${PAUSE_MIN:-300}"     # seconds from the start of one download to the next:
PAUSE_MAX="${PAUSE_MAX:-420}"     # 300-420 = 1,060 videos in about 4.5 days
BLOCK_WAIT="${BLOCK_WAIT:-3600}"  # seconds to wait when YouTube refuses downloads (1 hour)
MAX_FAILURES=3                    # same value as in process.sh
mkdir -p data/02_diarize_and_speakers/audio data/02_diarize_and_speakers/diarized

say() { echo "#### [$(date '+%a %H:%M:%S')] $*"; }
has() { local f; for f in $1; do case "$f" in *.part|*.ytdl) continue ;; esac; [ -e "$f" ] && return 0; done; return 1; }

# IDs in data/00_videolisting/videos.tsv order, with captions, without a labelled transcript:
#   $1 = audio   -> those whose audio is already here (waiting for the GPU)
#   $1 = noaudio -> those still to download, minus the ones that failed too often
pending() {
  local id fails
  while read -r id; do
    [ -e "data/02_diarize_and_speakers/diarized/$id.json" ] && continue
    has "data/01_caption_and_metadata/vtt/*_$id.fr*.vtt" || continue
    if has "data/02_diarize_and_speakers/audio/$id.*"; then
      [ "$1" = audio ] && echo "$id"
    elif [ "$1" = noaudio ]; then
      fails=$(grep -c -x -F -e "$id" data/02_diarize_and_speakers/audio_failed.txt 2>/dev/null || true)
      [ "${fails:-0}" -ge "$MAX_FAILURES" ] || echo "$id"
    fi
  done < <(awk '{print $1}' data/00_videolisting/videos.tsv)
}

main() {
  local next_download=0 stuck=0
  while :; do
    mapfile -t todo < <(pending noaudio)
    mapfile -t waiting < <(pending audio)
    if [ "${#todo[@]}" -eq 0 ] && [ "${#waiting[@]}" -eq 0 ]; then say "all done"; break; fi
    say "${#todo[@]} to download, ${#waiting[@]} downloaded and waiting for the GPU"

    if [ "${#todo[@]}" -gt 0 ] && [ "$(date +%s)" -ge "$next_download" ]; then
      next_download=$(( $(date +%s) + PAUSE_MIN + RANDOM % (PAUSE_MAX - PAUSE_MIN + 1) ))
      02_diarize_and_speakers/process.sh --download-only "${todo[0]}"
      if [ $? -eq 4 ]; then
        next_download=$(( $(date +%s) + BLOCK_WAIT ))
        say "YouTube refused the download: next try at $(date -d "@$next_download" '+%a %H:%M')"
      fi
      mapfile -t waiting < <(pending audio)
    fi

    if [ "${#waiting[@]}" -gt 0 ]; then
      02_diarize_and_speakers/process.sh --no-download "$@" "${waiting[@]}"
      case $? in
        0|4) stuck=0 ;;
        5) say "GPU PC unreachable: ${#waiting[@]} video(s) wait for it" ;;
        *) stuck=$((stuck + 1))
           if [ "$stuck" -ge 5 ]; then say "processing failed 5 times in a row: stopping. Fix the cause and re-run."; return 1; fi ;;
      esac
    fi

    # nothing can be downloaded before next_download: wait for it (at most 10 minutes
    # at a time, so that videos waiting for the GPU are retried meanwhile)
    wait=$(( next_download - $(date +%s) ))
    [ "${#todo[@]}" -eq 0 ] && wait=600
    [ "$wait" -gt 600 ] && [ "${#waiting[@]}" -gt 0 ] && wait=600
    [ "$wait" -gt 0 ] && sleep "$wait"
  done
}

main "$@" 2>&1 | tee -a data/02_diarize_and_speakers/process_all.log
