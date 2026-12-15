#!/bin/bash
# pepites-update : met les pepites a jour depuis GitHub (laurent09/pepites, branche main).
# Lance toutes les 5 minutes par pepites-update.timer, ou a la demande depuis le tableau de bord.
# Ne fait rien s'il n'y a rien de nouveau. Ecrit son etat dans /var/lib/pepites/maj.json (lu par le tableau de bord).
# A la main : sudo pepites-update          (forcer : sudo pepites-update --force)
set -euo pipefail
APP=pepites
CLE=/etc/$APP-deploy/id_ed25519
OK=/etc/$APP-deploy/version_installee
export GIT_SSH_COMMAND="ssh -i $CLE -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=/etc/$APP-deploy/known_hosts"

# statut <ok:1|0|-> <message> : met a jour /var/lib/pepites/maj.json ("-" = simple verification, rien d'installe)
statut() {
  python3 - "$@" <<'PY' || true
import json, os, subprocess, sys, time
f = "/var/lib/pepites/maj.json"
try:
    d = json.load(open(f))
except Exception:
    d = {}
d["verifie"] = time.time()
if sys.argv[1] != "-":
    d.update(ok=sys.argv[1] == "1", t=time.time(), message=sys.argv[2])
try:
    d["version"] = subprocess.run(["git", "-C", "/opt/pepites", "log", "-1", "--format=%h %s"],
                                  capture_output=True, text=True).stdout.strip()
except Exception:
    pass
json.dump(d, open(f + ".tmp", "w"), ensure_ascii=False)
os.chmod(f + ".tmp", 0o644)
os.replace(f + ".tmp", f)
PY
}
trap 'statut 0 "La mise a jour a echoue : nouvel essai automatique dans 5 minutes."' ERR

cd /opt/$APP
git fetch -q origin main
NOUVELLE=$(git rev-parse origin/main)
if [ "${1:-}" != "--force" ] && [ "$(cat $OK 2>/dev/null)" = "$NOUVELLE" ]; then
  statut - ""
  exit 0
fi
git reset -q --hard origin/main
install -m 755 deploy/maj.sh /usr/local/bin/$APP-update
MAJ=1 bash deploy/installer.sh
echo "$NOUVELLE" > $OK
statut 1 "Mise a jour installee."
echo "Pepites a jour : $(git log -1 --format='%h %s')"
