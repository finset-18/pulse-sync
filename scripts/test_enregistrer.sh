#!/usr/bin/env bash
# Rejoue la panne du 25/12/2026 : domaines.json modifié des deux côtés, et sync qui enregistre entre la lecture et l'envoi.
set -e
ICI="$(cd "$(dirname "$0")" && pwd)"; T="$(mktemp -d)"; cd "$T"
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t ESSAI_PAUSE_S=0
git init -q --bare -b main depot; git clone -q depot sync 2>/dev/null
(cd sync; git checkout -q -b main; mkdir data; echo '{"a":1}' > data/domaines.json; echo 0 > data/lent.json; git add .; git commit -qm 0; git push -q -u origin main)
git clone -q depot lent
(cd sync; echo '{"a":1,"s":2}' > data/domaines.json; git commit -qam sync; git push -q)
cd lent; echo '{"a":1,"l":3}' > data/domaines.json; echo 1 > data/lent.json
# première tentative d'envoi refusée, comme quand sync passe juste avant
printf '#!/bin/sh\nif [ ! -e %s/refuse ]; then touch %s/refuse; exit 1; fi\n' "$T" "$T" > "$T/depot/hooks/pre-receive"; chmod +x "$T/depot/hooks/pre-receive"
if [ "$1" = ancien ]; then
  git add data/lent.json; git commit -qm lent; ok=0
  for i in 1 2 3; do git pull -q --rebase --autostash -X theirs && git push -q && ok=1 && break; done
  [ "$ok" = 1 ] || { echo "ancienne méthode : passage perdu"; exit 1; }
else
  bash "$ICI/enregistrer.sh" lent data/lent.json
fi
[ "$(git --git-dir="$T/depot" show main:data/lent.json)" = 1 ] && [ "$(git --git-dir="$T/depot" show main:data/domaines.json)" = '{"a":1,"s":2}' ] && echo "ok : passage enregistré, travail de sync intact"
