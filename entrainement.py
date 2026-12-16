#!/usr/bin/env python3
"""Entrainement : un portefeuille FICTIF qui « achete » chaque alerte publiee et revend avec les regles
de sortie, aux prix notes par le robot, frais compris. Aucun argent, aucun wallet : juste des calculs.
Regles simulees (les memes que les alertes de sortie) :
  - achat de `entr_mise` euros au prix de l'alerte ;
  - palier x2 (reglage sortie_x) : vend la moitie ; chaque palier plus haut (x5, x10...) : vend la moitie du reste ;
  - chute, retombe ou rug : vend tout le reste au prix de ce moment ;
  - apres `sortie_jours` jours : vend le reste au dernier prix connu ; avant : le reste est compte au prix actuel.
Frais a chaque achat et chaque vente : `entr_frais_pct` % (frais d'echange + glissement de prix) + `entr_frais_fixe` €.
Usage : entrainement.py   (affiche le resultat avec le journal du serveur)"""
import html, json, os, time
import reglages

CATEGORIES = {"TOT (<100k)": "tôt", "LANCE": "lancé", "REVEIL": "réveil"}

def x_actuel(j):
    for k in ("p_actuel", "p24h", "p6h", "p1h"):
        if j.get(k) is not None and j.get("p0"):
            return j[k] / j["p0"]
    return 1.0

def simuler(j, c, now):
    """Renvoie {mise, encaisse, reste_valeur, ventes, ferme} pour une alerte publiee."""
    pct, fixe, mise = c["entr_frais_pct"] / 100, c["entr_frais_fixe"], c["entr_mise"]
    q = max(mise - fixe, 0) * (1 - pct)     # valeur des tokens au prix d'achat (x1)
    encaisse, ventes = 0.0, []

    def vendre(part, xv, pourquoi):
        nonlocal q, encaisse
        v = part * xv * (1 - pct) - fixe
        encaisse += max(v, 0)
        q -= part
        ventes.append({"pourquoi": pourquoi, "x": round(xv, 2), "euros": round(max(v, 0), 2)})

    for s in sorted(j.get("sorties", []), key=lambda s: s["t"]):
        if q <= 1e-9:
            break
        g = s["genre"]
        if g in ("chute", "retombe", "rug"):
            vendre(q, s["x"], g)
        else:
            try:
                palier = float(g)
            except ValueError:
                continue
            if palier >= c["sortie_x"]:
                vendre(q / 2, s["x"], f"x{palier:g}")
    ferme = q <= 1e-9
    reste = 0.0
    if not ferme:
        xa = x_actuel(j)
        if now - j["t0"] > c["sortie_jours"] * 86400:
            vendre(q, xa, "fin du suivi")
            ferme = True
        else:
            reste = q * xa * (1 - pct) - fixe if q * xa * (1 - pct) > fixe else 0.0
    return {"mise": mise, "encaisse": round(encaisse, 2), "reste_valeur": round(reste, 2),
            "total": round(encaisse + reste, 2), "ventes": ventes, "ferme": ferme}

def resultats(journal, c=None, now=None, depuis=0):
    """Resultat du portefeuille fictif pour les alertes publiees depuis `depuis` (seulement celles qui ont
    les alertes de sortie, c.-a-d. qui ont « liq0 »)."""
    c, now = c or reglages.lire(), now or time.time()
    lignes, cats = [], {}
    for j in sorted(journal, key=lambda j: j["t0"]):
        if not j.get("publie") or "liq0" not in j or j["t0"] < depuis or not j.get("p0"):
            continue
        r = simuler(j, c, now)
        cat = CATEGORIES.get(j.get("tag"), j.get("tag") or "?")
        r.update(symbol=j["symbol"], categorie=cat, t0=j["t0"], addr=j["addr"])
        lignes.append(r)
        k = cats.setdefault(cat, {"n": 0, "mise": 0.0, "total": 0.0})
        k["n"] += 1; k["mise"] += r["mise"]; k["total"] += r["total"]
    mise = sum(r["mise"] for r in lignes)
    total = sum(r["total"] for r in lignes)
    return {"n": len(lignes), "mise": round(mise, 2), "total": round(total, 2), "lignes": lignes,
            "categories": {k: {"n": v["n"], "mise": round(v["mise"], 2), "total": round(v["total"], 2)} for k, v in cats.items()},
            "frais": {"pct": c["entr_frais_pct"], "fixe": c["entr_frais_fixe"], "mise": c["entr_mise"]}}

def euros(v):
    return f"{v:,.2f} €".replace(",", " ").replace(".", ",")

def signe(total, mise):
    d = total - mise
    return ("🟢 +" if d >= 0 else "🔴 −") + euros(abs(d))

def telegram(journal, c=None, now=None):
    """Message du bilan d'entrainement : dernieres 24 h + depuis le debut."""
    c, now = c or reglages.lire(), now or time.time()
    e = html.escape
    jour, tout = resultats(journal, c, now, now - 24 * 3600), resultats(journal, c, now)
    out = [f"🎮 <b>ENTRAÎNEMENT — portefeuille fictif</b>",
           f"<i>{euros(c['entr_mise'])} « achetés » à chaque alerte publiée, revendus avec les règles de sortie, "
           f"frais comptés ({c['entr_frais_pct']:g} % + {euros(c['entr_frais_fixe'])} par opération). Aucun argent réel.</i>"]
    for titre, r in (("Alertes des dernières 24 h", jour), ("Depuis le début", tout)):
        out.append(f"\n<b>{titre}</b> : {r['n']} alerte{'s' if r['n'] > 1 else ''}")
        if not r["n"]:
            continue
        out.append(f"{euros(r['mise'])} misés → <b>{euros(r['total'])}</b> ({signe(r['total'], r['mise'])})")
        for cat, k in sorted(r["categories"].items()):
            out.append(f"• {e(cat)} : {k['n']} alerte{'s' if k['n'] > 1 else ''}, {euros(k['mise'])} → {euros(k['total'])} ({signe(k['total'], k['mise'])})")
    if jour["n"]:
        out.append("")
        for r in jour["lignes"][-15:]:
            etat = "vendu" if r["ferme"] else "en cours"
            out.append(f"{e(r['symbol'])} [{e(r['categorie'])}] : {euros(r['mise'])} → {euros(r['total'])} ({etat})")
    out.append("\n<i>Ce sont des calculs sur les prix passés, pas une promesse.</i>")
    return "\n".join(out)

if __name__ == "__main__":
    with open(os.path.join(reglages.DIR, "journal.json")) as f:
        print(telegram(json.load(f)))
