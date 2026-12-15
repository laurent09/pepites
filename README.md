# Pépites

Robot qui repère les nouveaux tokens Solana prometteurs, les vérifie (sécurité Rugcheck, engouement, analyse complète)
et les publie dans un groupe Telegram, avec un tableau de bord web (https://pepite-lolo.duckdns.org).

- `scanner.py` grille de sélection (DexScreener) · `securite.py` Rugcheck · `engouement.py` hausse des détenteurs
- `analyse.py` analyse complète et note sur 10 · `bot.py` passage toutes les 10 min, alertes, suivi, bilan
- `ecoute.py` commandes Telegram · `web.py` tableau de bord · `comptes.py` comptes patron/lecteur
- `reglages.py` réglages · `regles.py` explication des règles

## Serveur
- `deploy/amorce.sh` : à lancer une seule fois à la main sur le VPS (clé de lecture GitHub + mise à jour automatique).
- `deploy/maj.sh` : installé en `pepites-update`, lancé toutes les 5 minutes : applique ce qui est publié sur `main`.
- `deploy/installer.sh` : services systemd, port (3004+), Caddy. Ne touche qu'aux fichiers des pépites.
