#!/bin/bash
# pepites-update : met les pepites a jour depuis GitHub (laurent09/pepites, branche main).
# Lance toutes les 5 minutes par pepites-update.timer. Ne fait rien s'il n'y a rien de nouveau.
# A la main : sudo pepites-update          (forcer : sudo pepites-update --force)
set -euo pipefail
APP=pepites
CLE=/etc/$APP-deploy/id_ed25519
OK=/etc/$APP-deploy/version_installee
export GIT_SSH_COMMAND="ssh -i $CLE -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/etc/$APP-deploy/known_hosts"
cd /opt/$APP
git fetch -q origin main
NOUVELLE=$(git rev-parse origin/main)
if [ "${1:-}" != "--force" ] && [ "$(cat $OK 2>/dev/null)" = "$NOUVELLE" ]; then
  exit 0
fi
git reset -q --hard origin/main
install -m 755 deploy/maj.sh /usr/local/bin/$APP-update
MAJ=1 bash deploy/installer.sh
echo "$NOUVELLE" > $OK
echo "Pepites a jour : $(git log -1 --format='%h %s')"
