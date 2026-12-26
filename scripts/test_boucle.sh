#!/usr/bin/env bash
# Rejoue la panne du 26/12/2026 : un envoi refusé (autre robot au même moment) coupait la boucle de sync. Prend l'étape telle qu'elle est écrite dans sync.yml.
set -e
ICI="$(cd "$(dirname "$0")" && pwd)"; T="$(mktemp -d)"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t ESSAI_PAUSE_S=0
etape="$(sed -n '/if ! bash .*enregistrer.sh sync/,/^ *fi$/p' "$ICI/../.github/workflows/sync.yml")"
[ -n "$etape" ] || { echo "étape d'enregistrement introuvable dans sync.yml"; exit 1; }
cd "$T"; mkdir scripts; cp "$ICI/enregistrer.sh" scripts/
git init -q --bare -b main depot; git clone -q depot store 2>/dev/null; cd store; git checkout -q -b main
mkdir -p data/details; echo 0 > data/offers.json; echo 0 > data/details/ab.json; git add .; git commit -qm 0; git push -q -u origin main
jouer() { printf 'n=1; push_fail=0\n%s\necho "fin $push_fail"\n' "$etape" > "$T/e.sh"; bash -e "$T/e.sh" 2>/dev/null | tail -n 1; }
printf '#!/bin/sh\nif [ ! -e %s/refuse ]; then touch %s/refuse; exit 1; fi\n' "$T" "$T" > "$T/depot/hooks/pre-receive"; chmod +x "$T/depot/hooks/pre-receive"
echo 1 > data/offers.json; echo 1 > data/details/ab.json; echo 1 > data/meta.json
[ "$(jouer)" = "fin 0" ] && [ "$(git --git-dir="$T/depot" show main:data/offers.json main:data/details/ab.json main:data/meta.json | tr -d '\n')" = 111 ] || { echo "ÉCHEC : envoi refusé une fois"; exit 1; }
printf '#!/bin/sh\nexit 1\n' > "$T/depot/hooks/pre-receive"; echo 2 > data/offers.json
[ "$(jouer)" = "fin 1" ] || { echo "ÉCHEC : dépôt injoignable, la boucle s'arrête"; exit 1; }
rm "$T/depot/hooks/pre-receive"; echo 3 > data/meta.json
[ "$(jouer)" = "fin 0" ] && [ "$(git --git-dir="$T/depot" show main:data/offers.json main:data/meta.json | tr -d '\n')" = 23 ] || { echo "ÉCHEC : passage non rattrapé"; exit 1; }
echo "ok : la boucle survit à un envoi refusé et rattrape le passage suivant"
