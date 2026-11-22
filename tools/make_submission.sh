#!/usr/bin/env bash
# Build the hackathon zip: the committed tree (git archive HEAD, so no .env, server/data, seed.local.json,
# node_modules, venvs, build output or media caches), plus the untracked files listed in EXTRA.
# Usage: tools/make_submission.sh [out.zip]   (default ~/Desktop/maga-submission.zip)
set -euo pipefail
cd "$(dirname "$0")/.."
OUT="${1:-$HOME/Desktop/maga-submission.zip}"
EXTRA=(  # untracked must-haves, relative to the repo root (copied to the same path in the zip)
  # submission/maga-demo.mp4 is committed (005d30a), so git archive includes it
)

[ -z "$(git status --porcelain -- AGENTS.md server web tools android bench context)" ] \
  || echo "warning: uncommitted changes are NOT in the zip (it is built from HEAD $(git rev-parse --short HEAD))" >&2
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
git archive --format=tar --prefix=maga/ HEAD | tar -x -C "$tmp"
for f in ${EXTRA[@]+"${EXTRA[@]}"}; do
  [ -e "$f" ] || { echo "missing EXTRA file: $f" >&2; exit 1; }
  mkdir -p "$tmp/maga/$(dirname "$f")" && cp -a "$f" "$tmp/maga/$f"
done

bad=0  # refuse to ship env files, the real family's seed, runtime data or anything that looks like a key
if find "$tmp/maga" \( -name '.env' -o -name '.env.local' -o -name 'seed.local.json' -o -name '*.db' -o -path '*/server/data/*' \) | grep .; then
  echo "private file in the archive" >&2; bad=1
fi
if grep -rIlE 'sk-(proj-)?[A-Za-z0-9_-]{32,}|AKIA[0-9A-Z]{16}|[0-9]{8,10}:AA[A-Za-z0-9_-]{30,}' "$tmp/maga"; then
  echo "key-shaped string in the files above" >&2; bad=1
fi
if [ -f .env ]; then  # every real value from .env (12+ chars), matched literally; prints only the variable name
  while IFS='=' read -r k v; do
    v="${v%\"}"; v="${v#\"}"
    [ "${#v}" -ge 12 ] && grep -rqF -- "$v" "$tmp/maga" && { echo "value of $k found in the archive" >&2; bad=1; }
  done < <(grep -E '^[A-Z0-9_]+=' .env)
fi
[ "$bad" = 0 ] || { echo "REFUSING to write $OUT" >&2; exit 1; }

rm -f "$OUT"
(cd "$tmp/maga" && zip -qr -9 "$OUT" .)  # AGENTS.md at the zip root, no wrapper folder
echo "$OUT $(du -h "$OUT" | cut -f1), $(unzip -l "$OUT" | tail -1 | awk '{print $2}') files, from $(git rev-parse --short HEAD)"
