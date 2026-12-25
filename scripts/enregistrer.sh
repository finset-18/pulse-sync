#!/usr/bin/env bash
# Enregistre des fichiers dans le dépôt de données. Usage, depuis ce dépôt : enregistrer.sh "message" fichier…
# Les autres fichiers touchés par le passage (domaines.json, écrit aussi par sync) ne sont pas à enregistrer : ils sont remis à
# l'état du dépôt avant de se synchroniser. Avant, ils étaient mis de côté puis réappliqués (--autostash) : en cas de conflit avec
# sync, les essais suivants échouaient tous et le passage entier était perdu (24 et 25/12/2026, lent et linkedin).
msg="$1"; shift
git config user.name "sync-bot"
git config user.email "sync-bot@users.noreply.github.com"
for f in "$@"; do if [ -e "$f" ]; then git add -- "$f"; fi; done
git diff --cached --quiet && exit 0
git commit -q -m "$msg $(date -u +'%Y-%m-%d %H:%M')" || exit 1
git reset -q --hard HEAD
for i in 1 2 3 4 5 6 7 8; do
  git pull -q --rebase -X theirs && git push -q && exit 0
  git rebase --abort 2>/dev/null
  sleep $(( ${ESSAI_PAUSE_S:-5} + RANDOM % (i * ${ESSAI_PAUSE_S:-5} + 1) ))
done
echo "::error title=enregistrement impossible::8 essais sans succès : passage non enregistré"
exit 1
