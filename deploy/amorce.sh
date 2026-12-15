#!/bin/bash
# Amorce, a lancer UNE SEULE FOIS a la main : relie le serveur au depot GitHub laurent09/pepites,
# installe la mise a jour automatique (toutes les 5 minutes), puis installe les pepites.
# Ensuite, tout ce qui est publie sur la branche main arrive tout seul sur le serveur.
set -euo pipefail
APP=pepites
DEPOT=git@github.com:laurent09/pepites.git
D=/etc/$APP-deploy
CLE=$D/id_ed25519
echo "== Mise a jour automatique des pepites =="
command -v git >/dev/null || { apt-get update -qq && apt-get install -y -qq git; }
mkdir -p $D && chmod 700 $D
[ -f $CLE ] || ssh-keygen -q -t ed25519 -N "" -C "pepites-vps" -f $CLE
export GIT_SSH_COMMAND="ssh -i $CLE -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o UserKnownHostsFile=$D/known_hosts"

ESSAI=0
until GIT_TERMINAL_PROMPT=0 git ls-remote $DEPOT >/dev/null 2>&1; do
  ESSAI=$((ESSAI+1))
  [ $ESSAI -le 5 ] || { echo "Le serveur n'arrive toujours pas a lire le depot. Verifie la cle, puis relance cette ligne."; exit 1; }
  echo
  echo "Le serveur doit avoir le droit de LIRE ton depot GitHub."
  echo "1. Ouvre : https://github.com/laurent09/pepites/settings/keys/new"
  echo "2. Title : serveur OVH"
  echo "3. Key : copie TOUTE la ligne ci-dessous (elle commence par ssh-ed25519) :"
  echo
  cat $CLE.pub
  echo
  echo "4. NE coche PAS 'Allow write access', puis clique 'Add key'."
  read -rp "Quand c'est fait, appuie sur Entree... " _ < /dev/tty
done
echo "Acces au depot : OK"

if [ ! -d /opt/$APP/.git ]; then
  [ -d /opt/$APP ] && mv /opt/$APP /opt/$APP.ancien-$(date +%Y%m%d-%H%M%S)
  git clone -q --branch main $DEPOT /opt/$APP
fi
cd /opt/$APP
git fetch -q origin main && git reset -q --hard origin/main
install -m 755 deploy/maj.sh /usr/local/bin/$APP-update

cat > /etc/systemd/system/$APP-update.service <<UNIT
[Unit]
Description=Mise a jour des pepites depuis GitHub
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/$APP-update
TimeoutStartSec=600
UNIT
cat > /etc/systemd/system/$APP-update.timer <<UNIT
[Unit]
Description=Mise a jour des pepites toutes les 5 minutes

[Timer]
OnBootSec=3min
OnUnitActiveSec=5min
Persistent=true

[Install]
WantedBy=timers.target
UNIT
systemctl daemon-reload

bash deploy/installer.sh
git rev-parse HEAD > $D/version_installee
systemctl enable --now $APP-update.timer >/dev/null 2>&1
echo
echo "== Mise a jour automatique activee : le serveur verifie GitHub toutes les 5 minutes. =="
echo "   (pour la forcer tout de suite : sudo $APP-update --force)"
