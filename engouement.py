#!/usr/bin/env python3
"""Engouement mesure sur la blockchain : combien de NOUVEAUX detenteurs le token gagne par heure.
Le nombre de detenteurs vient de Rugcheck (deja appele pour la securite). Le robot garde un historique :
  - s'il a une mesure d'il y a 4 min a 3 h, il calcule la hausse reelle depuis cette mesure ;
  - sinon (premiere fois qu'il voit le token), pas de verdict : la moyenne depuis le lancement est gonflee
    par les robots acheteurs des premieres minutes, donc on attend la mesure suivante.
Un token refuse pour manque d'engouement est re-mesure aux passages suivants (verdict des 4 min apres la premiere mesure)."""
import json, os, time

DIR = os.environ.get("PEPITES_DIR", "/var/lib/pepites")
FICHIER = os.path.join(DIR, "detenteurs.json")
ECART_MIN, ECART_MAX, GARDE = 4 * 60, 3 * 3600, 2 * 86400

def _lire():
    try:
        with open(FICHIER) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}

def _ecrire(d):
    with open(FICHIER + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(FICHIER + ".tmp", FICHIER)

def mesurer(addr, n, age_h, now=None):
    """Enregistre la mesure et renvoie (nouveaux detenteurs par heure ou None si premiere mesure, explication)."""
    now = now or time.time()
    d = {a: pts for a, pts in _lire().items() if pts and now - pts[-1][0] < GARDE}
    pts = d.get(addr, [])
    avant = [p for p in pts if ECART_MIN <= now - p[0] <= ECART_MAX]
    if avant:
        t0, n0 = avant[0]          # la plus ancienne mesure de la fenetre : hausse sur la plus longue duree
        minutes = (now - t0) / 60
        rythme = (n - n0) / (minutes / 60)
        expl = f"{n0} → {n} détenteurs en {minutes:.0f} min"
    else:
        rythme = None
        expl = f"première mesure : {n} détenteurs, hausse mesurée au prochain passage"
    pts = (pts + [[now, n]])[-12:]
    d[addr] = pts
    _ecrire(d)
    return rythme, expl
