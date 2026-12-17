# paduteam

Turn the videos of <https://www.youtube.com/@PaduTeam> into speaker-labelled transcripts and structured extractions, without downloading the video.

## Pipeline

The work is split into steps, one folder each, to run in this order. Each step writes into its own folder of the same name under `data/` and reads what the previous steps wrote there.

| Folder | What it does | Main command | Writes in `data/<folder>/` |
| --- | --- | --- | --- |
| `00_videolisting/` | lists the channel's videos | `00_videolisting/list.sh` | `videos.tsv` |
| `01_caption_and_metadata/` | fetches the French captions and the metadata of each listed video | `01_caption_and_metadata/fetch.sh` | `vtt/`, `metadata.jsonl`, `transcripts/` |
| `02_diarize_and_speakers/` | downloads the audio, finds who speaks when on the GPU PC, attaches speakers to the captions, recognises and names the voices | `02_diarize_and_speakers/process_all.sh` | `audio/`, `turns/`, `diarized/`, `speakers.json` |
| `03_extraction/` | extracts entities, events, concepts and claims with a language model | `03_extraction/extract.py <video-id>` | `extract/`, `batches/` |
| `04_enrichment_and_checks/` | adds to each extraction what code can compute from the transcript (who speaks in each segment and how much, what falls in it) and checks quotes, timestamps and links | `04_enrichment_and_checks/enrich.py <run>` | one folder per extraction run |
| `05_canonical_names/` | gives one identity to each entity, concept and event across videos, without a model | `05_canonical_names/canon.py <run>` | `data/05_canonical_names/<run>/canon.json` |
| `06_cross_video/` | regroups what all videos say about each entity, concept and event, without a model | `06_cross_video/aggregate.py <run>` | `data/06_cross_video/<run>/aggregate.json` |
| `07_browsing_tool/` | builds static pages to read the result: one page per video and an index | `07_browsing_tool/build.py <run>` | one folder per extraction run |

To redo one step from scratch, delete its folder under `data/` and run it again. Be careful with `data/02_diarize_and_speakers/audio/`: downloading it again takes days. `data/pilot/` holds the outputs of the first WhisperX tests and belongs to no step.

Step 02 only handles videos that step 01 found captions for. Step 03 reads the speaker-labelled transcript of step 02 when a video has one, and the plain captions of step 01 otherwise.

All commands are run from this folder.

## Setup

Requires [Nix](https://nixos.org/) with flakes enabled. `flake.nix` provides a dev shell with `yt-dlp` and `jq`.

With direnv (the shell loads automatically when you `cd` here):

```sh
direnv allow    # once, and again whenever .envrc changes
```

Without direnv:

```sh
nix develop
```

Check it works:

```sh
yt-dlp --version
```

## 00 Video listing

`00_videolisting/list.sh` writes `data/00_videolisting/videos.tsv` with the first command below; `00_videolisting/list.sh shorts` lists another tab into `shorts.tsv`.

Print ID, upload date, duration and title for every video (tab-separated, nothing is downloaded):

```sh
yt-dlp --flat-playlist \
  --print "%(id)s	%(upload_date|)s	%(duration_string|)s	%(title)s" \
  "https://www.youtube.com/@PaduTeam/videos"
```

Shorts and live streams are separate tabs; replace `/videos` with `/shorts` or `/streams`.

Save to a file:

```sh
yt-dlp --flat-playlist \
  --print "%(id)s	%(upload_date|)s	%(duration_string|)s	%(title)s" \
  "https://www.youtube.com/@PaduTeam/videos" > data/00_videolisting/videos.tsv
```

A video's URL is `https://www.youtube.com/watch?v=<id>`.

### Full metadata

`--flat-playlist` is fast but often leaves the upload date empty. To get complete metadata, query each video (much slower):

```sh
yt-dlp --skip-download \
  --print "%(id)s	%(upload_date)s	%(duration_string)s	%(view_count)s	%(title)s" \
  "https://www.youtube.com/@PaduTeam/videos"
```

Or as JSON, one object per line, for use with `jq`:

```sh
yt-dlp --flat-playlist --dump-json "https://www.youtube.com/@PaduTeam/videos" \
  | jq -r '[.id, .title] | @tsv'
```

## 01 Captions and metadata

With `data/00_videolisting/videos.tsv` in this folder, fetch the French captions and the metadata of every video (no video or audio is downloaded):

```sh
01_caption_and_metadata/fetch.sh
```

It produces:

| Path | Content |
| --- | --- |
| `data/01_caption_and_metadata/transcripts/<date>_<id>.txt` | plain-text transcript, one file per video |
| `data/01_caption_and_metadata/metadata.jsonl` | one JSON object per video: `id`, `title`, `upload_date`, `duration`, `view_count`, `webpage_url`, `description` |
| `data/01_caption_and_metadata/vtt/` | raw caption files as served by YouTube (with timestamps) |
| `data/01_caption_and_metadata/done.txt` | IDs already fetched |

The run is slow on purpose (a few seconds between videos) to avoid YouTube rate limits. It can be interrupted and re-run: videos listed in `data/01_caption_and_metadata/done.txt` are skipped. To fetch everything again from scratch, delete `data/01_caption_and_metadata/`.

Manually written captions are used when a video has them, otherwise YouTube's automatic ones (no punctuation, names often wrong). Videos with no captions get a metadata row but no transcript.

To rebuild the text files from the raw captions only:

```sh
python3 -I 01_caption_and_metadata/vtt2txt.py data/01_caption_and_metadata/vtt data/01_caption_and_metadata/transcripts
```

Query the metadata with `jq`, for example date and title as TSV:

```sh
jq -r '[.upload_date, .id, .title] | @tsv' data/01_caption_and_metadata/metadata.jsonl
```

Find the videos that have no transcript:

```sh
jq -r '.id' data/01_caption_and_metadata/metadata.jsonl | while read -r id; do
  ls data/01_caption_and_metadata/transcripts/*_"$id".txt >/dev/null 2>&1 || echo "$id"
done
```

## 02 Diarization and speakers

YouTube captions do not say who speaks, and the videos mix the hosts with the clips they comment on. This step adds a speaker to every caption word and gives the voices names.

### Process a few videos

```sh
02_diarize_and_speakers/process.sh -n 5              # the next 5 videos of data/00_videolisting/videos.tsv not processed yet
02_diarize_and_speakers/process.sh <video-id> ...    # these videos
02_diarize_and_speakers/process.sh --no-suggest -n 5 # without the naming step (no model call)
```

Run it from the dev shell (it needs `yt-dlp`). It can be re-run at any time: every step skips what already exists. The steps:

| Step | What happens | Output |
| --- | --- | --- |
| 1. Audio | `yt-dlp` downloads the audio track only (about 13 MB per half hour) | `data/02_diarize_and_speakers/audio/<id>.webm` |
| 2. Speaker turns | the audio is copied to the GPU PC, where `02_diarize_and_speakers/diarize.py --diarize-only` (pyannote, through WhisperX) finds who speaks when; about 55 times faster than real time | `data/02_diarize_and_speakers/turns/<id>.json` |
| 3. Merge | `02_diarize_and_speakers/merge_captions.py` gives each caption word the speaker of the turn covering its time | `data/02_diarize_and_speakers/diarized/<id>.json` and `.txt` |
| 4. Voices | `02_diarize_and_speakers/speakers.py update` compares each speaker's voice print with the known voices | `data/02_diarize_and_speakers/speakers.json` |
| 5. Names | `02_diarize_and_speakers/speakers.py suggest` asks a model to name the new voices | `data/02_diarize_and_speakers/speakers.json` |

YouTube refuses downloads after too many in a row ("Sign in to confirm you're not a bot"; it happened after about 65 videos in 25 minutes with a 5 to 15 second pause). The script then stops downloading, processes what it has, and can be re-run later for the rest. When several videos are downloaded in one run of `02_diarize_and_speakers/process.sh`, the pause between them is therefore 300 to 420 seconds (`AUDIO_PAUSE_MIN`, `AUDIO_PAUSE_MAX`), which spreads the 1,120 remaining videos over about 2.8 days. A video whose download failed 3 times (listed in `data/02_diarize_and_speakers/audio_failed.txt`) is no longer picked by `-n`.

### Process everything

```sh
02_diarize_and_speakers/process_all.sh                # until no video is left
02_diarize_and_speakers/process_all.sh --no-suggest   # without the naming step
```

Downloading is the slow part, so the waiting time between two downloads is used for everything else: as soon as a video's audio is here, it goes to the GPU PC (about one minute, model loading included), is merged with its captions and gets its voices matched and named. A labelled transcript arrives every 5 to 7 minutes (about 4.5 days for the 1,060 videos left on 2026-12-10; at one every 3 to 4 minutes YouTube refused again after about 50 videos).

- When YouTube refuses downloads, it waits 1 hour (`BLOCK_WAIT`, in seconds) and goes on.
- When the PC does not answer, downloads go on and the waiting videos are processed together once it is back.
- It can be stopped with Ctrl-C and restarted; finished work is skipped. The output is also written to `data/02_diarize_and_speakers/process_all.log`. Run it inside `tmux` or `screen` so it survives a closed terminal.
- The pace is set by `PAUSE_MIN` and `PAUSE_MAX` (seconds from one download to the next).

The audio is kept in `data/02_diarize_and_speakers/audio/` (about 42 MB per video, 50 GB for the corpus): downloading it again would take days. The copy on the PC is deleted once its speaker turns are back.

If the PC is off, the script sends a Wake-on-LAN packet and waits up to 5 minutes. It never powers the PC off.

### Voices and names

Speaker labels in `data/02_diarize_and_speakers/diarized/` (`SPEAKER_00`, ...) are local to one video. `data/02_diarize_and_speakers/speakers.json` is the registry that links them across videos: each voice has an ID (`V0001`, ...), a name once known, and for every video the mapping from local label to voice.

```sh
02_diarize_and_speakers/speakers.py list                   # voices, unnamed first, with links to listen
02_diarize_and_speakers/speakers.py list --all             # also the excerpts of named voices
02_diarize_and_speakers/speakers.py show <video-id>        # who is who in one video
02_diarize_and_speakers/speakers.py name V0004 "Some Name" # name or rename by hand
02_diarize_and_speakers/speakers.py accept V0004           # take the model's suggestion
02_diarize_and_speakers/speakers.py merge V0007 V0001      # V0007 is the same person as V0001
02_diarize_and_speakers/speakers.py category V0004 politician  # set the category by hand
02_diarize_and_speakers/speakers.py categorize             # ask the model for the missing categories
```

Each named voice also has a `category`, the kind of public figure the person is: `channel_team`, `politician`, `journalist_media`, `influencer_creator`, `activist_union`, `expert_academic`, `other` or `unknown`. It describes the person, not the video, so it is stored once. `suggest` fills it together with the name. The list of values is read from `03_extraction/extract_schema.json`, where the extraction uses the same ones for the people it lists in `entities`, heard or only talked about (`not_applicable` for what is not a person).

- A speaker matches a known voice when the similarity of the voice prints is at least 0.65. An unknown speaker with less than 30 seconds of speech is not registered and stays "other".
- `suggest` applies a name only when the model reports that the transcript states it and its quote is found word for word in the transcript; otherwise the name is kept as a suggestion. The evidence (video, timestamp, quote, reason) is stored with the name.
- An unnamed voice is asked about again in the next videos where it appears, three times at most.

### Known limits

- Caption word times are approximate, so words around a change of speaker can land on the wrong side. Against a full WhisperX transcription of the same 3 videos, the speaker label agreed 90 to 96% of the time.
- Manually written captions time whole lines, not words; a speaker change inside a line is missed.
- Names of clip speakers rest on what the hosts say around the clip and are not checked by ear.

### GPU PC setup

The speaker turns are computed on a Windows PC with an NVIDIA GPU, reached with `ssh $GPU_HOST`. Put its name and, for Wake-on-LAN, its network address in `.local.env` at the project root (`GPU_HOST=…`, `GPU_MAC=…`; the file is not in version control); `HF_TOKEN_FILE` overrides where the Hugging Face token is read. One-time setup on the PC, in PowerShell:

```powershell
mkdir D:\paduteam\audio; cd D:\paduteam
uv venv --python 3.12 .venv
uv pip install --python .venv\Scripts\python.exe whisperx imageio-ffmpeg
# replace the CPU build of torch by the CUDA one, same version as installed above
uv pip install --python .venv\Scripts\python.exe --reinstall-package torch --reinstall-package torchaudio "torch==2.8.0" "torchaudio==2.8.0" --index-url https://download.pytorch.org/whl/cu128
# WhisperX calls ffmpeg: put the one shipped by imageio-ffmpeg next to python.exe
copy (.venv\Scripts\python.exe -c "import imageio_ffmpeg; print(imageio_ffmpeg.get_ffmpeg_exe())") .venv\Scripts\ffmpeg.exe
```

The pyannote model is gated: with a Hugging Face account, accept the conditions of [pyannote/speaker-diarization-community-1](https://huggingface.co/pyannote/speaker-diarization-community-1), create a read token and save it in `~/.hugginface-token` on the Linux machine. The token is passed to the PC at run time and not stored there.

`02_diarize_and_speakers/diarize.py` without `--diarize-only` also transcribes with Whisper large-v3 (better text and word times, 7 to 22 times faster than real time instead of 55). It was used for the pilot, output in `data/pilot/whisperx/`.

## 03 Extraction (pilot)

`03_extraction/extract.py` sends one video's transcript and metadata to a language model and writes a structured extraction: speakers (who is heard in this video, and whether as host, guest or in a clip), segments, entities, events, concepts, claims (who says what about whom, with stance, argument and a verbatim quote) and references to other videos or sources.

It reads the speaker-labelled transcript of step 02 when the video has one: each line is `[h:mm:ss] Name: text`, with names taken from the voice registry (`V0042` for a voice not named yet, `?` for unattributed speech), and the list of speakers is sent along with each one's category and role ("Raphaël Glucksmann: politician, heard in a clip"). Claims by the hosts then say which host is speaking. A video that has not been through step 02 is read from its plain captions, as before. `--source diarized` or `--source captions` forces one or the other, and the result records which was used in `transcript_source`. Names added to the registry later only appear in extractions made after that.

```sh
python3 -I 03_extraction/extract.py --dry-run <video-id> ...   # sizes only, no API call
python3 -I 03_extraction/extract.py <video-id> ...             # writes data/03_extraction/extract/<model>/<date>_<id>.json
python3 -I 03_extraction/extract.py --model <model-id> <video-id> ...      # another model than the one of .local.env
```

The model and its API are settings of `.local.env` at the project root, which is not in version control: `LLM_MODEL` (the model id), `LLM_API` (the address of an OpenAI-compatible API, ending in `/v1`) and `LLM_KEY_FILE` (the file holding the key, `.llm-token` by default; or the key in the environment variable `LLM_API_KEY`). The same settings serve every model step of the project. The script prints the tokens used and the cost the API reports. Results are stored per model, so the same videos can be extracted with several models and compared. Videos already extracted with a model are skipped unless `--force` is given.

Items refer to each other by id, not by name. Every item has an `id` made of a letter for its list and a number: `p` speakers, `s` segments, `e` entities, `v` events, `c` concepts, `k` claims, `r` references. A claim's `about` lists the ids of the entities, events and concepts it is about, and its `speaker_id` is the id of who makes it; a speaker's `entity` is the id of the same person in `entities`. The script checks that every id used exists and records what is wrong in `link_problems` (also printed). It adds `about_names` to each claim, the names behind the ids, to make the file readable; that field is not written by the model.

To change what is extracted, edit `03_extraction/extract_prompt.md` (instructions) and `03_extraction/extract_schema.json` (output shape); the two must stay consistent. In the prompt, the passage between `<!-- captions -->` and `<!-- diarized -->` is sent only with plain captions, and the passage between `<!-- diarized -->` and `<!-- end -->` only with speaker-labelled transcripts.

Use `--tag` to keep extractions made from the two kinds of transcript in separate folders, for example `--tag diarized`. 

A call that fails for a reason that may not last (answer cut off, provider or network error) is tried again, twice by default (`--retries`); the videos that still failed are listed at the end.

For many videos, the batch mode is asynchronous: the answers come when the whole batch is done.

```sh
python3 -I 03_extraction/extract_batch.py submit --tag diarized_v3 --source diarized VIDEO_ID …   # prints a batch id
python3 -I 03_extraction/extract_batch.py fetch BATCH_ID --wait
```

With the same `--tag` it writes the same files in the same folder as `extract.py`, so both can fill one run. A batch does not retry: `fetch` lists the videos without a usable answer and the `extract.py` command to redo them.

## 04 Enrichment and checks

`04_enrichment_and_checks/enrich.py` completes the extractions of step 03 with figures and checks computed from the transcript. It calls no model and can be re-run at any time.

```sh
python3 -I 04_enrichment_and_checks/enrich.py <run>               # every extraction of that run
python3 -I 04_enrichment_and_checks/enrich.py --show <run> <video-id>   # with a summary per segment
```

The argument is a folder of `data/03_extraction/extract/`; the result goes to `data/04_enrichment_and_checks/<same folder>/<date>_<id>.json`. That file is the whole extraction with the additions in place, so it is the one to read: the step 03 file is not needed next to it. Its `about_this_file` field says which fields the model wrote and which were computed. To each segment it adds:

| Field | Content |
| --- | --- |
| `speakers` | who speaks in the segment: `seconds`, `share` of the speech, `turns`, `interjections`, `words` |
| `claims`, `references`, `events`, `concepts` | the items whose timestamp falls in the segment: id and a short label (the claim's speaker and sentence, the name); the full item is in the list of the same name further down |
| `discussed` | entities, events and concepts the segment's claims are about, with the number of claims |
| `mentions` | entities named in the segment's text, by name or by a spelling listed in `aliases_in_transcript`, with a count |

The same speaker figures are added to each entry of `speakers` for the whole video, and each claim gets the id of its `segment`. `checks` reports:

- quotes: how many are found word for word in the transcript, at the time of their claim, and on a line of the speaker the claim names;
- timestamps: whether every `start` and `end` is a time marker of the transcript;
- segments in order without gap, claims that fall in no segment, speakers missing from the extraction;
- the id problems recorded by step 03.

Each failed check is listed in `checks.problems` with the id of the item.

A turn is a run of consecutive lines by one speaker with at least 4 words; shorter runs ("ouais", "c'est ça") count as interjections. Speaker figures need an extraction made from the speaker-labelled transcript and inherit its errors: a speaker with a share of 1% and no turn in a segment is usually a few words given to the wrong voice.

## 05 Canonical names

```sh
python3 -I 05_canonical_names/canon.py --show <run>
```

Each video names things on its own. This step groups the entities, events and concepts of all videos of a run into one list each, without a model. Two names are one thing when:

- they are equal after removing case, accents, punctuation and a leading article ("La prophétie" and "Prophétie");
- they are equal once the spaces are removed too ("BFM TV" and "BFMTV");
- for concepts and events, they differ only by a plural ("Noisette" and "Noisettes");
- they are two people heard with the same voice of the registry;
- one is a single word and exactly one person's name ends with it ("Mélenchon" and "Jean-Luc Mélenchon"); an initial is never treated as a surname;
- a line of `05_canonical_names/merges.txt` says so (`Name to keep = other name | other name`).

Names that must never be shown (a civil name read in a video description, when the person is known by a pseudonym) go in `.hidden-names.txt` at the root, in the form `Name to show = name to hide | other name to hide`. The file is not published. Steps 05 and 06 replace these names when they read the videos, and step 07 replaces them again in every page it writes (`05_canonical_names/hidden.py`).

`canon.json` holds, for each thing, an id (a slug of the name, such as `jean-luc-melenchon`), the name kept, the variants, the videos where it appears with its local id, and totals (claims about it, times named). `map` gives the canonical id of every local id of every video. `candidates` lists names that look alike and were not merged: read them and add lines to `merges.txt`. For entities, `disagreements` shows where videos gave different types or categories.

Names that differ in wording are not merged by these rules. For events and concepts, a model can propose such merges:

```sh
python3 -I 05_canonical_names/suggest_merges.py <run>
python3 -I 05_canonical_names/canon.py <run>            # again, to apply them
```

It writes `data/05_canonical_names/<run>/merges_model.txt`, in the format of `merges.txt`, one line per group with the model's reason. Read it and delete what is wrong; a group of events whose years differ is refused. Each run adds its proposals to the file (the names it sees already have the earlier proposals applied, so replacing the file would undo them); lasting decisions go in `merges.txt`, whose lines also decide the name kept.

### Concepts by meaning

```sh
uv run 05_canonical_names/embed_concepts.py <run>
```

A multilingual embedding model that runs on this machine (`EMBED_MODEL` of `.local.env`, a model that fastembed knows, downloaded once; nothing is sent anywhere) turns each concept, described by its name and its definition, into a vector. This is the only script that needs libraries: `uv run` installs them apart from the system (fastembed, umap-learn, numpy). The first run takes about eight minutes on a processor; the vectors are kept in `concept_vectors.npz`, so later runs compute the new concepts only. It writes `concept_map.json` with three things:

- `near`: the eight nearest concepts of each concept, shown on its page as "Proches par le sens";
- `x`, `y`: a position on a 2D map (UMAP), shown in the "Carte" tab; a new map starts from the positions of the previous one, to move as little as possible;
- `pairs`: the pairs close enough to be the same concept. `suggest_merges.py` then judges those pairs only (similarity of 0.93 or more, or 0.90 when each is among the three nearest of the other; calls of 200 pairs) instead of one call with every name, which was unsteady from one run to the next and missed duplicates. Pairs judged different are remembered in `merge_judged.json` and not asked again.

Nearness is no proof of identity: the model judges, and its merges are to be read. The order for concepts is `canon.py`, `embed_concepts.py`, `suggest_merges.py`, `canon.py`, `embed_concepts.py` again (the ids changed), `classify_concepts.py`, then step 06.

## 06 Cross-video

### Videos by subject

```sh
uv run 06_cross_video/embed_videos.py <run>
```

The same local model as for the concepts (step 05, "Concepts by meaning") gives each video a vector, from its title, its summary, the titles of its segments and the names of its concepts. It writes `data/06_cross_video/<run>/video_map.json`: the six nearest videos of each video and a position on a 2D map. `07_browsing_tool/build.py` reads it for the "Carte des vidéos" tab of the channel page (coloured by the theme most of the video's concepts belong to, or by year) and for the "Vidéos proches par le sujet" line of each video page. About ten minutes on a processor the first time; later runs compute the new videos only. Videos and concepts are not placed on one map: the model sets a summary and a definition apart whatever they say.


```sh
python3 -I 06_cross_video/aggregate.py <run>
```

Using the identities of step 05, it regroups for each entity the videos it is in, its role in each, the claims about it and the claims it makes; for each concept the explanation given in each video (the lexicon of the Concepts menu); for each event its date and descriptions (the timeline). Nothing is summarised or rewritten, so every line traces back to a claim of a video. Thin version: no synthesis per person, and the stance counts are indicative only, because a claim has one stance but can be about several things.

### Forecasts

Step 03 also lists the forecasts the hosts and guests make (`forecasts` of the extraction: the forecast as one sentence, the quote, the horizon in words, a `due` date when one can be given, and a `commitment`: firm, hedged, conditional or ironic). Two model steps then say what became of them:

```sh
python3 -I 06_cross_video/forecasts.py channel <run>   # from the later videos of the channel
python3 -I 06_cross_video/forecasts.py web <run>       # web search, for what the channel does not say
python3 -I 06_cross_video/forecasts.py show <run>
```

Both write `data/06_cross_video/<run>/forecasts.json`, with a verdict (confirmed, refuted, partly, void, open, unknown), the fact relied on and where it comes from. `channel` gives the model the summary and events of every video and counts only videos published after the forecast. `web` runs only for the forecasts the channel did not settle whose date is passed, or that have no date and no follow-up; ironic forecasts are never judged. A settled verdict is kept only with a later video (`channel`) or a page returned by the search (`web`); otherwise it becomes `unknown` and the refused verdict is kept in `dropped`. Both steps skip what they have already judged, so they can be rerun after new videos; delete an entry to have it judged again. No verdict is checked by hand.

The `channel` step sends the summary of every video with each call, so its cost grows with the number of videos: try it with `--limit` first. Run them after `aggregate.py` and before `build.py`.

## 07 Browsing tool

The site has seven parts, in the menu at the top of every page:

The main pages are at the root of the site folder; the pages of videos, entities and concepts are in the folders `video/`, `entite/` and `concept/`.

- **La Chaîne** (`index.html`): the channel as a whole. Key figures, then four tabs: what a video is made of (commentary, own analysis, promotion; overall and video by video), who is talked about and when (entities by month), positions over time (monthly for/against score of the same entities), what the channel watches (voices heard in clips, media cited), vocabulary and reference events.
- **L'équipe** (`equipe.html`): the members of the channel, one card each (videos, speaking time, who they talk about most and with what stance). Also a sketch.
- **Entités** (`entites.html`): how the team as a whole treats the people and organisations it talks about. Five tabs: ranking with a for/against scale (filter by type), a map of friends and enemies, treatment by category, nature of the claims (mocking, argued, outside clips), heard or only talked about. Each entity has a page (`entite/<id>.html`) with the team's position, video by video, what it is associated with, and its claims filtered by position.
- **Concepts** (`concepts.html`): the language of the channel. Nine tabs: most used (with definitions), videos that teach (ranked by the time they spend on developed or extended explanations of concepts: fields `explanation` and `end` of each concept in the extraction, `explanation_seconds` added by step 04; a bar chart at the top gives, month by month, the share of the videos' running time spent on such explanations), by theme, by nature, a map ("Carte": one point per concept, near when near in meaning, coloured by theme, sized by videos, with zoom, search and filters; positions `xy` and neighbours `near` carried into `aggregate.json` from `concept_map.json` of step 05), families (concepts kept apart but named with the same word, such as "Noisette", "Alerte noisette" and "Gauche noisette": `concept_families` of `aggregate.json`, computed by step 06 from the names alone, without a model; a word shared by more than 30 concepts makes no family; each concept page lists its families), when (concept by video, marking the videos that explain it), linked to what (entities and concepts in the same claims), and a searchable lexicon with definition and source. Each concept has a page (`concept/<id>.html`) with its usage in each video and the claims about it, so that the lexicon stays light. Themes and natures come from `05_canonical_names/classify_concepts.py RUN` (about $0.02 per hundred concepts; writes `concept_classes.json`, editable by hand; it classifies only the concepts the file lacks, in calls of 800 concepts, and keeps the rest: `--all` redoes everything); run it after `canon.py` and before `06_cross_video/aggregate.py`. Without it every concept is "autre".
- **Pronostics** (`pronostics.html`): what the hosts announce and what came of it. Four tabs: a record per member and per degree of commitment (settled forecasts only), the forecasts that are due (filters by verdict and by member; each with the fact relied on and its source), those still ahead by month, and those without a date. Video pages get a "Pronostics" tab. Without `forecasts.json` the page lists the forecasts without verdicts.
- **Œuvres et références** (`references.html`): what the channel reads, watches and cites. Six tabs: books and works, creators (channels, accounts), media and journalists, authors and experts, articles and other documents, and pointers to the channel's own earlier videos. Entities (type `work`, `media`, categories `influencer_creator`, `journalist_media`, `expert_academic`) come with the team's for/against scale; the passing references of each video (`references` of the extraction, carried into `aggregate.json` by step 06) are listed as the video names them, not merged. `06_cross_video/link_own_videos.py RUN` (one model call, about $0.07; after `aggregate.py`, before `build.py`) guesses which video of the channel each own-video reference means, from the titles in `data/01_caption_and_metadata/metadata.jsonl`; it writes `own_video_links.json` (editable by hand) and the tab then shows the video meant with a confidence level and a ranking of the most referenced videos.
- **Données** (`donnees.html`): the data as extracted, in three tabs — the table of videos (each leading to the page of the video with its own tabs), people and organisations (filter by type), and the timeline of events (filter by period).

To rebuild everything after new extractions, run steps 04, 05, 06 and 07 in that order with the same run name. When step 06 has been run, the entities and concepts have a page each and the video pages link to them.

```sh
python3 -I 07_browsing_tool/build.py <run>
xdg-open data/07_browsing_tool/<run>/index.html
```

It turns each file of `data/04_enrichment_and_checks/<run>/` into one HTML page: the speakers with their speaking time, then each segment with who speaks in it, its claims (speaker, stance, tone, argument, quote, what they are about), what is named in it and its transcript, then the entities, events, concepts and references, and the checks. Every timestamp opens the video on YouTube at that moment. `index.html` lists the videos.

The result is a static site: plain HTML files with no external resource, no server and no build tool, linked to each other with relative links. To publish it on GitHub Pages, build it into `docs/` and send that folder to the branch `gh-pages`:

```sh
python3 -I 07_browsing_tool/build.py --no-transcript --out docs <run>
07_browsing_tool/publish.sh --check     # checks only
07_browsing_tool/publish.sh             # checks, asks, then replaces the branch gh-pages of `origin`
```

`docs/` is not in the branch `main` (it is in `.gitignore`): the pages are rewritten at each build, and their history would make the repository grow by tens of MB each time. `publish.sh` sends them as a single commit that replaces the previous one. Before sending, it refuses a site built with the transcripts, or a page holding a name of `.hidden-names.txt` or a value of `.local.env`. In the settings of the repository, GitHub Pages serves the branch `gh-pages`, folder `/`.

The published site is always built with `--no-transcript`: the channel's videos are not republished in full, only the quotes that back each claim. It leaves the transcript text out of the pages, which brings a page from about 230 KB to about 90 KB and republishes only the quotes of the claims.

Every page ends with a short disclaimer (independent site, automatic content) and carries a panel that slides up from the bottom at the first visit: the text of `07_browsing_tool/about.fr.html` (why the site exists; edit it by hand), the disclaimer and the date the pages were generated. It is a mock cookie banner: the site sets no cookie and loads nothing from outside; only the fact that the panel was closed is kept, in the browser's `localStorage`. The info icon at the right of the menu opens it again.

## Updating yt-dlp

YouTube changes often and old yt-dlp releases stop working. If listing fails, update the pinned nixpkgs:

```sh
nix flake update
```
