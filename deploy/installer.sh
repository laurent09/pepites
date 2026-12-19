#!/bin/bash
# Installe ou met a jour les pepites sur le VPS a partir du code deja present dans /opt/pepites (depot git).
#  - robot (pepites.service + pepites.timer, toutes les 5 min, pas de port)
#  - commandes Telegram (pepites-tg.service)
#  - tableau de bord web (pepites-web.service, port 3004+, https://pepite-lolo.duckdns.org)
# Lance par l'amorce (premiere fois, a la main) puis par pepites-update (MAJ=1, automatique, sans question).
# Ne touche qu'aux fichiers des pepites (regle du serveur : chaque appli chez elle).
set -euo pipefail
APP=pepites
PORT=3004
ADRESSE=pepite-lolo.duckdns.org
MAJ=${MAJ:-0}
[ "$MAJ" = 1 ] || echo "== Installation des pepites (robot + tableau de bord) =="
id -u $APP >/dev/null 2>&1 || useradd --system --home /var/lib/$APP --shell /usr/sbin/nologin $APP
mkdir -p /var/lib/$APP /var/lib/$APP/demandes
chown $APP:$APP /var/lib/$APP /var/lib/$APP/demandes

# Demandes depuis le telephone (tableau de bord, Telegram) : le tableau de bord depose un fichier dans
# /var/lib/pepites/demandes, systemd le voit et lance le service correspondant. Aucun droit en plus pour l'appli.
for D in passage:$APP.service maj:$APP-update.service; do
  NOM=${D%%:*}; CIBLE=${D#*:}
  cat > /etc/systemd/system/$APP-demande-$NOM.path <<UNIT
[Unit]
Description=Pepites : demande « $NOM » depuis le telephone

[Path]
PathExists=/var/lib/$APP/demandes/$NOM
Unit=$APP-demande-$NOM.service

[Install]
WantedBy=multi-user.target
UNIT
  cat > /etc/systemd/system/$APP-demande-$NOM.service <<UNIT
[Unit]
Description=Pepites : execute la demande « $NOM »

[Service]
Type=oneshot
ExecStart=/bin/sh -c 'rm -f /var/lib/$APP/demandes/$NOM; systemctl start --no-block $CIBLE'
UNIT
done
systemctl daemon-reload
systemctl enable --now $APP-demande-passage.path $APP-demande-maj.path >/dev/null 2>&1 || true
# Verifie que le code se lit sans erreur avant de redemarrer quoi que ce soit
python3 -m py_compile /opt/$APP/*.py || { echo "ERREUR : le code a une faute, on ne redemarre rien."; exit 1; }
chmod -R a+rX /opt/$APP
# ancienne version : le dossier des donnees s'appelle maintenant PEPITES_DIR
[ -s /etc/$APP.env ] && ! grep -q PEPITES_DIR /etc/$APP.env && echo "PEPITES_DIR=/var/lib/$APP" >> /etc/$APP.env

if [ ! -s /etc/$APP.env ]; then
  [ "$MAJ" = 1 ] && { echo "Fichier /etc/$APP.env manquant : relance l'installation a la main."; exit 1; }
  echo
  echo "Colle le jeton de ton robot (donne par @BotFather), puis Entree."
  echo "(Rien ne s'affiche quand tu colles : c'est normal, c'est secret.)"
  read -rs TOKEN < /dev/tty; echo
  [ -n "$TOKEN" ] || { echo "Jeton vide, on arrete."; exit 1; }
  echo
  echo "Maintenant, dans Telegram : ajoute le robot a ton groupe, puis ecris /start dans le groupe."
  read -rp "Quand c'est fait, appuie sur Entree... " _ < /dev/tty
  CHATS=$(TELEGRAM_TOKEN="$TOKEN" python3 /opt/$APP/bot.py --chats | grep -E ' (group|supergroup|channel) : ' || true)
  if [ -z "$CHATS" ]; then
    echo "Je ne vois aucun groupe. Verifie que le robot est bien dans le groupe et que tu as ecrit /start, puis relance l'installation."
    exit 1
  fi
  echo "Groupes trouves :"; echo "$CHATS" | nl
  N=$(echo "$CHATS" | wc -l)
  CHOIX=1
  if [ "$N" -gt 1 ]; then read -rp "Numero du groupe a utiliser : " CHOIX < /dev/tty; fi
  CHAT_ID=$(echo "$CHATS" | sed -n "${CHOIX}p" | cut -d' ' -f1)
  umask 077
  printf 'TELEGRAM_TOKEN=%s\nTELEGRAM_CHAT_ID=%s\nPEPITES_DIR=/var/lib/%s\n' "$TOKEN" "$CHAT_ID" "$APP" > /etc/$APP.env
  chmod 600 /etc/$APP.env
  unset TOKEN
fi

cat > /etc/systemd/system/$APP.service <<EOF
[Unit]
Description=Robot Telegram des pepites (un passage)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$APP
EnvironmentFile=/etc/$APP.env
WorkingDirectory=/opt/$APP
ExecStart=/usr/bin/python3 /opt/$APP/bot.py
TimeoutStartSec=900
EOF

cat > /etc/systemd/system/$APP.timer <<EOF
[Unit]
Description=Robot des pepites toutes les minutes

[Timer]
OnBootSec=2min
OnUnitActiveSec=1min
Persistent=true

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
if [ "$MAJ" != 1 ]; then
  echo "Envoi d'un message d'essai dans le groupe..."
  set -a; . /etc/$APP.env; set +a
  sudo -u $APP --preserve-env=TELEGRAM_TOKEN,TELEGRAM_CHAT_ID python3 /opt/$APP/bot.py --test
fi
systemctl enable $APP.timer >/dev/null 2>&1
systemctl restart $APP.timer   # prend en compte un changement de rythme (ex. 10 min -> 5 min)
if [ "$MAJ" != 1 ]; then
  systemctl start $APP.service || true
  echo
  journalctl -u $APP -n 5 --no-pager || true
  echo
fi

# ---------- Guetteur de reveils rapides (observation, toutes les minutes, ne publie rien) ----------
cat > /etc/systemd/system/$APP-veille.service <<EOF
[Unit]
Description=Guetteur de reveils rapides des pepites (observation)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$APP
EnvironmentFile=/etc/$APP.env
Environment=PEPITES_DIR=/var/lib/$APP
WorkingDirectory=/opt/$APP
ExecStart=/usr/bin/python3 /opt/$APP/veille.py
TimeoutStartSec=50
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/var/lib/$APP
ProtectHome=true
PrivateTmp=true
EOF
cat > /etc/systemd/system/$APP-veille.timer <<EOF
[Unit]
Description=Guetteur des pepites toutes les minutes

[Timer]
OnBootSec=3min
OnUnitActiveSec=1min
AccuracySec=5s

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now $APP-veille.timer >/dev/null 2>&1 || true

# ---------- Radar (2e robot, toutes les minutes) : note chaque token qui sort de pump.fun ----------
cat > /etc/systemd/system/$APP-radar.service <<EOF
[Unit]
Description=Radar des pepites (tokens qui sortent de pump.fun)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$APP
EnvironmentFile=/etc/$APP.env
Environment=PEPITES_DIR=/var/lib/$APP
WorkingDirectory=/opt/$APP
ExecStart=/usr/bin/python3 /opt/$APP/radar.py
TimeoutStartSec=55
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/var/lib/$APP
ProtectHome=true
PrivateTmp=true
EOF
cat > /etc/systemd/system/$APP-radar.timer <<EOF
[Unit]
Description=Radar des pepites toutes les minutes

[Timer]
OnBootSec=4min
OnUnitActiveSec=1min
AccuracySec=5s

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now $APP-radar.timer >/dev/null 2>&1 || true

# ---------- PumpPortal (flux en direct des tokens qui sortent de pump.fun, pour le radar) ----------
cat > /etc/systemd/system/$APP-pumpportal.service <<EOF
[Unit]
Description=Flux PumpPortal des pepites (tokens qui sortent de pump.fun, en direct)
After=network-online.target
Wants=network-online.target

[Service]
User=$APP
Environment=PEPITES_DIR=/var/lib/$APP
WorkingDirectory=/opt/$APP
ExecStart=/usr/bin/python3 /opt/$APP/pumpportal.py
Restart=always
RestartSec=30
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/var/lib/$APP
ProtectHome=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable $APP-pumpportal.service >/dev/null 2>&1
systemctl restart $APP-pumpportal.service

# ---------- Robot d'achat (wallet du patron) : compte systeme a part, cle lisible par lui seul ----------
python3 -c "import cryptography" 2>/dev/null || DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3-cryptography >/dev/null || echo "ATTENTION : python3-cryptography pas installe, nouvel essai a la prochaine mise a jour."
id -u $APP-achat >/dev/null 2>&1 || useradd --system --home /var/lib/$APP-achat --shell /usr/sbin/nologin $APP-achat
usermod -aG $APP $APP-achat
install -d -m 700 -o $APP-achat -g $APP-achat /var/lib/$APP-achat
install -d -m 755 -o $APP-achat -g $APP /var/lib/$APP/achats
install -d -m 2770 -o $APP -g $APP /var/lib/$APP/achats/demandes
cat > /etc/systemd/system/$APP-achat.service <<EOF
[Unit]
Description=Robot d'achat des pepites (wallet du patron ; simulation tant que le mode reel n'est pas coche)
After=network-online.target
Wants=network-online.target

[Service]
User=$APP-achat
EnvironmentFile=/etc/$APP.env
Environment=PEPITES_DIR=/var/lib/$APP
WorkingDirectory=/opt/$APP
ExecStart=/usr/bin/python3 /opt/$APP/achat.py
Restart=always
RestartSec=15
UMask=0022
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/var/lib/$APP-achat /var/lib/$APP/achats
ProtectHome=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable $APP-achat.service >/dev/null 2>&1
systemctl restart $APP-achat.service

# ---------- Guetteur longue duree « tendance » (test, toutes les heures) ----------
cat > /etc/systemd/system/$APP-tendance.service <<EOF
[Unit]
Description=Guetteur longue duree des pepites (tendance sur plusieurs jours, test)
After=network-online.target
Wants=network-online.target

[Service]
Type=oneshot
User=$APP
EnvironmentFile=/etc/$APP.env
Environment=PEPITES_DIR=/var/lib/$APP
WorkingDirectory=/opt/$APP
ExecStart=/usr/bin/python3 /opt/$APP/tendance.py
TimeoutStartSec=900
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/var/lib/$APP
ProtectHome=true
PrivateTmp=true
EOF
cat > /etc/systemd/system/$APP-tendance.timer <<EOF
[Unit]
Description=Guetteur longue duree des pepites toutes les heures

[Timer]
OnBootSec=10min
OnUnitActiveSec=1h

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now $APP-tendance.timer >/dev/null 2>&1 || true

# ---------- Commandes Telegram (/analyse, /regles, /etat, /bilan, /aide) ----------
cat > /etc/systemd/system/$APP-tg.service <<EOF
[Unit]
Description=Commandes Telegram du robot des pepites
After=network-online.target
Wants=network-online.target

[Service]
User=$APP
EnvironmentFile=/etc/$APP.env
WorkingDirectory=/opt/$APP
ExecStart=/usr/bin/python3 /opt/$APP/ecoute.py
Restart=always
RestartSec=10
NoNewPrivileges=true
ProtectSystem=strict
ReadOnlyPaths=/var/lib/$APP
ReadWritePaths=/var/lib/$APP/demandes
ProtectHome=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable $APP-tg.service >/dev/null 2>&1
systemctl restart $APP-tg.service
sleep 3
if systemctl is-active --quiet $APP-tg.service; then echo "Commandes Telegram : en marche (/analyse, /passage, /regles, /etat, /bilan, /aide)."; else echo "ATTENTION : les commandes Telegram ne demarrent pas."; journalctl -u $APP-tg -n 15 --no-pager; fi

# ---------- 🛡 Gardien IA (toutes les minutes) : analyse les ventes perdantes avec Claude, propose sur Telegram, ne change rien ----------
# Environnement Python a part (/opt/$APP-ia) pour le SDK officiel anthropic : les autres robots n'en dependent pas.
if ! /opt/$APP-ia/bin/python -c "import anthropic" 2>/dev/null; then
  python3 -m venv /opt/$APP-ia 2>/dev/null || { DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3-venv >/dev/null 2>&1 || true; rm -rf /opt/$APP-ia; python3 -m venv /opt/$APP-ia 2>/dev/null || true; }
  /opt/$APP-ia/bin/pip install -q "anthropic>=2,<3" >/dev/null 2>&1 || echo "ATTENTION : SDK anthropic pas installe (gardien IA en pause), nouvel essai a la prochaine mise a jour."
fi
cat > /etc/systemd/system/$APP-gardien.service <<EOF
[Unit]
Description=Gardien IA des pepites (analyse les pertes, propose sur Telegram, ne change rien)
After=network-online.target
Wants=network-online.target
ConditionPathExists=/opt/$APP-ia/bin/python

[Service]
Type=oneshot
User=$APP
EnvironmentFile=/etc/$APP.env
Environment=PEPITES_DIR=/var/lib/$APP
WorkingDirectory=/opt/$APP
ExecStart=/opt/$APP-ia/bin/python /opt/$APP/gardien.py
TimeoutStartSec=600
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/var/lib/$APP
ProtectHome=true
PrivateTmp=true
EOF
cat > /etc/systemd/system/$APP-gardien.timer <<EOF
[Unit]
Description=Gardien IA des pepites toutes les minutes

[Timer]
OnBootSec=6min
OnUnitActiveSec=1min
AccuracySec=5s

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now $APP-gardien.timer >/dev/null 2>&1 || true

# ---------- Tableau de bord web ----------
systemctl stop $APP-web.service 2>/dev/null || true
while ss -ltn "sport = :$PORT" | grep -q LISTEN; do
  echo "Le port $PORT est deja pris par une autre appli, on essaie le suivant."
  PORT=$((PORT+1))
  [ $PORT -le 3020 ] || { echo "Aucun port libre trouve."; exit 1; }
done
cat > /etc/systemd/system/$APP-web.service <<EOF
[Unit]
Description=Tableau de bord des pepites (port $PORT)
After=network-online.target
Wants=network-online.target

[Service]
User=$APP
Environment=PEPITES_DIR=/var/lib/$APP
EnvironmentFile=-/etc/$APP-mail.env
WorkingDirectory=/opt/$APP
ExecStart=/usr/bin/python3 /opt/$APP/web.py $PORT
Restart=always
RestartSec=5
NoNewPrivileges=true
ProtectSystem=strict
ReadWritePaths=/var/lib/$APP
ProtectHome=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable $APP-web.service >/dev/null 2>&1
systemctl restart $APP-web.service
sleep 2
if PAGE=$(curl -fsS http://127.0.0.1:$PORT/) && [[ "$PAGE" == *"tableau de bord"* ]]; then echo "Tableau de bord : demarre sur le port $PORT."; else echo "ATTENTION : le tableau de bord ne repond pas."; journalctl -u $APP-web -n 20 --no-pager; exit 1; fi

if [ "$MAJ" = 1 ]; then
  SITE=/etc/caddy/sites/$APP.caddy
  if [ -f $SITE ] && ! grep -q "127.0.0.1:$PORT" $SITE; then   # le port a change : on suit
    cp $SITE /tmp/$APP.caddy.avant
    sed -i "s/127\.0\.0\.1:[0-9]*/127.0.0.1:$PORT/" $SITE
    if caddy validate --config /etc/caddy/Caddyfile >/dev/null 2>&1; then systemctl reload caddy; else cp /tmp/$APP.caddy.avant $SITE; fi
  fi
  # Annonce dans le groupe Telegram (le texte = les titres des changements depuis la version installee)
  ANCIEN=$(cat /etc/$APP-deploy/version_installee 2>/dev/null || true)
  if [ -n "$ANCIEN" ] && git -C /opt/$APP cat-file -e "$ANCIEN" 2>/dev/null; then
    MAJ_LISTE=$(git -C /opt/$APP log --no-merges --format=%s "$ANCIEN..HEAD" 2>/dev/null | head -8 || true)
    if [ -n "$MAJ_LISTE" ]; then
      ( set -a; . /etc/$APP.env; set +a; export MAJ_LISTE
        sudo -u $APP --preserve-env=TELEGRAM_TOKEN,TELEGRAM_CHAT_ID,PEPITES_DIR,MAJ_LISTE python3 /opt/$APP/bot.py --maj ) || true
    fi
  fi
  echo "== Mise a jour terminee =="
  exit 0
fi
echo "Verification de l'adresse $ADRESSE ..."
IP_ADR=$(getent ahostsv4 $ADRESSE | awk 'NR==1{print $1}' || true)
echo "  l'adresse pointe vers : ${IP_ADR:-rien}"
if [ "$IP_ADR" != "57.131.201.112" ]; then
  echo "  ATTENTION : $ADRESSE ne pointe pas (encore) vers ce serveur (57.131.201.112)."
  echo "  Va sur duckdns.org, cree le nom pepite-lolo avec l'adresse 57.131.201.112, puis relance cette ligne."
  echo "  (Le robot Telegram, lui, est deja installe et tourne.)"
  exit 1
fi

SITE=/etc/caddy/sites/$APP.caddy
# Le mot de passe est maintenant gere par le tableau de bord lui-meme (comptes patron / lecteur) :
# le fichier d'adresse ne contient plus de mot de passe.
printf '%s {\n\tencode gzip\n\treverse_proxy 127.0.0.1:%s\n}\n' "$ADRESSE" "$PORT" > $SITE
chmod 644 $SITE
if caddy validate --config /etc/caddy/Caddyfile >/dev/null 2>&1; then
  systemctl reload caddy
  echo "Caddy recharge."
else
  echo "ERREUR dans la configuration de Caddy : on retire le fichier des pepites pour ne rien casser."
  caddy validate --config /etc/caddy/Caddyfile 2>&1 | tail -5
  rm -f $SITE
  exit 1
fi

COMPTES=$(sudo -u $APP env PEPITES_DIR=/var/lib/$APP python3 /opt/$APP/comptes.py --liste)
echo
echo "================================================================"
echo " Tableau de bord : https://$ADRESSE"
if [ -z "$COMPTES" ]; then
  CODE=$(sudo -u $APP env PEPITES_DIR=/var/lib/$APP python3 /opt/$APP/comptes.py --code)
  echo
  echo " CODE DE CREATION : $CODE"
  echo
  echo " Ouvre l'adresse et tape ce code dans la page."
  echo " Tu choisis toi-meme ton identifiant et ton mot de passe."
  echo " Le code ne sert qu'une fois et expire dans 24 h."
else
  echo " Comptes deja crees :"
  echo "$COMPTES" | sed 's/^/   - /'
  echo " Mot de passe patron oublie ? Lance :"
  echo "   sudo -u $APP env PEPITES_DIR=/var/lib/$APP python3 /opt/$APP/comptes.py --code"
  echo " puis, sur la page, clique sur J'ai un code de creation."
fi
echo "================================================================"
echo "== Termine : robot toutes les 5 minutes + tableau de bord en ligne. =="
