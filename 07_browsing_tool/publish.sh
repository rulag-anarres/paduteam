#!/usr/bin/env bash
# Publish the site built in docs/ on the branch gh-pages of the remote `origin`, as a single commit that replaces
# the previous one: the pages are rewritten at each build, and keeping their history would make the repository
# grow by tens of MB each time. The branch main holds the code only (docs/ is in .gitignore).
#
#   python3 -I 07_browsing_tool/build.py --no-transcript --out docs <run>
#   07_browsing_tool/publish.sh            # checks, then asks before pushing
#   07_browsing_tool/publish.sh --check    # checks only
#
# Checks before anything is sent: no transcript in the pages, none of the names of .hidden-names.txt, none of
# the values of .local.env (model, API address, machine name...). The commit takes the author of this repository
# (git config user.name / user.email) and is dated at midnight UTC of the day.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -f docs/index.html ] || { echo "no site in docs/: build it first" >&2; exit 1; }
touch docs/.nojekyll   # GitHub Pages serves the files as they are

python3 -I - <<'PY'
import re, sys
from pathlib import Path
sys.path.insert(0, "05_canonical_names")
sys.dont_write_bytecode = True
import hidden
patterns = [(p, "a hidden name") for p, _ in hidden.rules()]
local = Path(".local.env")
if local.exists():
    for line in local.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            name, value = line.split("=", 1)
            value = value.strip().strip("'\"")
            if len(value) >= 6 and not value.startswith("."):  # a short or file-name value would match by chance
                patterns.append((re.compile(re.escape(value), re.I), f"the value of {name.strip()}"))
bad = 0
for path in sorted(Path("docs").rglob("*.html")):
    text = path.read_text(encoding="utf-8", errors="replace")
    for pattern, what in patterns:
        if pattern.search(text):
            print(f"{path}: contains {what}", file=sys.stderr)
            bad += 1
    if "<summary>Transcription de ce segment</summary>" in text:
        print(f"{path}: looks built with the transcript (use --no-transcript)", file=sys.stderr)
        bad += 1
sys.exit(1 if bad else 0)
PY
echo "checks passed: $(find docs -type f | wc -l) files, $(du -sh docs | cut -f1)"
[ "${1:-}" = "--check" ] && exit 0

remote=$(git remote get-url origin)
name=$(git config user.name); email=$(git config user.email)
read -r -p "Replace gh-pages on $remote as $name <$email>? [y/N] " answer
[ "$answer" = y ] || { echo "nothing sent"; exit 0; }
store=$(mktemp -d); trap 'rm -rf "$store"' EXIT
day="$(date -u +%Y-%m-%d)T00:00:00+0000"
export GIT_DIR="$store" GIT_WORK_TREE="$PWD/docs" GIT_AUTHOR_DATE="$day" GIT_COMMITTER_DATE="$day"
git init -q -b gh-pages
git -c user.name="$name" -c user.email="$email" add -A
git -c user.name="$name" -c user.email="$email" commit -q -m "Site"
git push --force "$remote" gh-pages
echo "published: branch gh-pages of $remote"
