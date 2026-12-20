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
from datetime import datetime, timedelta, timezone
import reglages
try:
    from zoneinfo import ZoneInfo
    PARIS = ZoneInfo("Europe/Paris")
except Exception:
    PARIS = timezone(timedelta(hours=1))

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

# ---------- Comparaison de facons de vendre (calculees a chaque passage, en parallele, sans rien changer) ----------
VARIANTES = {   # cle: (nom, regle) ; regle vide = regle actuelle du robot
    "actuelle": ("Règle actuelle (½ à ×2, tout à −50 %)", {}),
    "x1_13": ("×2 + revente à ×1 si ça chute, dès ×1,3", {"x1": 1.3}),
    "x1_15": ("×2 + revente à ×1 si ça chute, dès ×1,5", {"x1": 1.5}),
    "temps1h": ("Actuelle + on sort si pas +30 % après 1 h", {"temps": 3600, "temps_x": 1.3}),
    "x2_2h": ("Tout à ×2, sinon on sort après 2 h", {"tout": 2.0, "temps": 7200, "temps_x": 99}),
    "petits": ("Petits gains : tout à ×1,3, stop −30 %", {"tout": 1.3, "stop": 0.7}),
    "x15_1h": ("Tout à ×1,5, stop −30 %, sinon on sort après 1 h", {"tout": 1.5, "stop": 0.7, "temps": 3600, "temps_x": 99}),
}

def avancer(j, px, liq, now, c, cles=None):
    """Fait avancer les portefeuilles fictifs de chaque variante pour cette alerte (appele a chaque passage).
    Une variante ne demarre que sur une alerte toute fraiche (moins de 15 min), pour que tout le monde
    « achete » au meme prix."""
    ev = []
    if not j.get("publie") or "liq0" not in j or not j.get("p0") or not px:
        return ev
    strat = j.get("strat")
    if strat is None:
        strat = j["strat"] = {}
    if strat.get("exclu"):
        return ev
    pct, fixe = c["entr_frais_pct"] / 100, c["entr_frais_fixe"]
    q = max(c["entr_mise"] - fixe, 0) * (1 - pct)
    x = px / j["p0"]
    rug = j.get("liq0") and liq < j["liq0"] * (1 - c["sortie_rug"] / 100)
    for cle, (_, R) in VARIANTES.items():
        if cles is not None and cle not in cles:
            continue
        if j.get("regle"):   # regle propre a ce token (ex. 🪜 escalier : tout vendre a x1,6)
            R = dict(R, **j["regle"])
        if cle not in strat:
            if cles is None and c.get("eteint_" + cle):   # wallet éteint (tri) : n'achète plus, garde ses anciens achats
                strat[cle] = {"exclu": True}
                continue
            if now - j["t0"] > 900:
                strat[cle] = {"exclu": True}
                continue
            strat[cle] = {"reste": 1.0, "recu": 0.0, "max": 1.0, "paliers": [], "ferme": False,
                          "mise": c["entr_mise"], "ventes": []}
            ev.append((cle, "achat", None, None))
        st = strat[cle]
        if st.get("exclu") or st["ferme"]:
            continue

        def vendre(part, pourquoi):
            f = st["reste"] * part
            recu = max(q * f * x * (1 - pct) - fixe, 0)
            st["recu"] += recu
            st["reste"] -= f
            st["ventes"].append([pourquoi, round(x, 2), round(now), round(recu / st["mise"], 4)])   # [raison, ×, heure, part de la mise récupérée]
            if part >= 1 or st["reste"] <= 1e-9:
                st["ferme"] = True
            ev.append((cle, "vente", part, pourquoi))

        st["rug_vu"] = st.get("rug_vu", 0) + 1 if rug else 0
        stop = R.get("stop", 1 - c["sortie_chute"] / 100)
        if rug and st["rug_vu"] < 2:
            continue   # caisse (liquidité) vidée ? on attend la confirmation ; le prix affiché ne veut plus rien dire (pas d'« objectif » sur un faux prix)
        if st["rug_vu"] >= 2:
            x = min(x, liq / j["liq0"])   # caisse vidée : on ne peut pas revendre plus cher que ce qu'il reste dedans
            vendre(1, "rug")
        elif x <= stop:
            vendre(1, "chute")
        elif R.get("tout") and x >= R["tout"]:
            vendre(1, f"objectif ×{R['tout']:g}")
        elif R.get("moitie") and x >= R["moitie"] and "m1" not in st["paliers"]:
            st["paliers"].append("m1")   # 🧪 test « moitié tôt » : la moitié tout de suite, le reste suit la règle normale
            vendre(0.5, f"moitié ×{R['moitie']:g}")
        elif R.get("temps") and now - j["t0"] >= R["temps"] and st["max"] < R["temps_x"] and not st["paliers"]:
            vendre(1, "temps")
        elif R.get("x1") and st["max"] >= R["x1"] and x <= 1.0:
            vendre(1, "x1")
        elif "x2" in st["paliers"] and x <= (1 - R.get("recul", 0.5)) * st["max"]:
            vendre(1, "retombe")   # recul depuis le plus haut : 50 % par defaut, 20 % pour le TOP (regle « recul »)
        elif now - j["t0"] > c["sortie_jours"] * 86400:
            vendre(1, "fin")
        elif not R.get("tout"):
            for m in (c["sortie_x"], 5, 10, 50, 100):
                if m >= c["sortie_x"] and x >= m and f"x{m:g}" not in st["paliers"]:
                    st["paliers"].append(f"x{m:g}")
                    if m == c["sortie_x"]:
                        st["paliers"].append("x2")
                    vendre(0.5, f"x{m:g}")
                    if st["ferme"]:
                        break
        st["max"] = max(st["max"], x)
        st["x"] = round(x, 4)
    return ev

NUMEROS = {"actuelle": "1️⃣", "x1_13": "2️⃣", "x1_15": "3️⃣", "temps1h": "4️⃣", "x2_2h": "5️⃣", "petits": "6️⃣", "x15_1h": "7️⃣"}
COURTS = {"actuelle": "Patient ×2", "x1_13": "Prudent ×1,3", "x1_15": "Prudent ×1,5",
          "temps1h": "Patient · 1 h", "x2_2h": "Tout à ×2 · 2 h", "petits": "Rapide +30 %",
          "x15_1h": "Rapide ×1,5 · 1 h"}   # noms courts des 7 façons de revendre (wallets 1 à 7)

def messages_wallets(j, ev, c, journal=None):
    """Un message par passage et par alerte : quels wallets fictifs (numero + methode) achetent ou vendent."""
    import bot
    if not ev:
        return []
    nom = f"💎 <b>{html.escape(j['symbol'])}</b> {bot.rond(j.get('tag'))}"
    out = []
    achats = [k for k, t, _, _ in ev if t == "achat"]
    if achats:
        out.append(f"🛒 <b>{len(achats)} WALLETS FICTIFS · ACHAT</b>\n{nom}\nChacun mise {sol(c['test_mise'])} (fictif) et revendra à sa façon :\n"
                   + "\n".join(f"{NUMEROS.get(k, '▫️')} {html.escape(COURTS.get(k, k))}" for k in achats))
    ventes = [(k, part, pq) for k, t, part, pq in ev if t == "vente"]
    if ventes:
        st, x = j["strat"], ventes and j["strat"][ventes[0][0]].get("x")
        so = soldes(journal or [j], c)
        lignes, gain = [], 0
        for k, part, pq in ventes:
            v = st[k]
            xv = v["ventes"][-1][1]
            ligne = f"{NUMEROS.get(k, '▫️')} {html.escape(COURTS.get(k, k))} : {'tout' if part >= 1 else f'{part * 100:.0f} %'} à <b>{bot.xx(xv)}</b> ({html.escape(raison(pq))})"
            if v["ferme"]:
                r = (v["recu"] / v["mise"] - 1) * 100
                gain += r
                ligne += (f" → {'✅' if r >= 0 else '❌'} <b>{sol(r / 100 * c['test_mise'], True)}</b> ({'+' if r >= 0 else '−'}{abs(r):.0f} %)"
                          + (f"\n      💼 solde {sol(so[k]['solde'])}" if journal else ""))
            lignes.append(ligne)
        hauts = [j["strat"][k]["ventes"][-1][1] >= 1 for k, _, _ in ventes]
        icone = "🟩" if all(hauts) else "🟥" if not any(hauts) else "🟨"
        out.append(f"{icone} <b>WALLETS FICTIFS · VENTE</b>\n{nom}\n" + "\n".join(lignes))
    return out

def lignes_wallets(j, ev, c):
    """Version courte des messages des 7 wallets, pour le résumé de l'heure : [(ligne, genre)]."""
    import bot
    out, nom = [], f"{html.escape(j['symbol'])} {bot.rond(j.get('tag'))}"
    if any(t == "achat" for _, t, _, _ in ev):
        codes = ", ".join(f"A{list(VARIANTES).index(k) + 1}" for k, t, _, _ in ev if t == "achat")
        out.append((f"🛒 {nom} : {codes} achètent", "achat"))
    for k, t, part, pq in ev:
        if t != "vente":
            continue
        s = j["strat"][k]
        xv = s["ventes"][-1][1]
        ligne = f"<b>A{list(VARIANTES).index(k) + 1}</b> {html.escape(COURTS.get(k, k))} · {nom} : {'tout' if part >= 1 else f'{part * 100:.0f} %'} à {bot.xx(xv)}"
        if s["ferme"]:
            r = (s["recu"] / s["mise"] - 1)
            ligne = f"{'🟩' if r >= 0 else '🟥'} " + ligne + f" → <b>{sol(r * c['test_mise'], True)}</b>"
            out.append((ligne, "gain" if r >= 0 else "perte"))
        else:
            out.append(("🟨 " + ligne, "info"))
    return out

RAISONS = {"chute": "stop", "retombe": "ça retombe", "rug": "rug", "fin": "fin du suivi", "temps": "pas monté à temps",
           "x1": "revenu au prix d'achat", "objectif": "objectif atteint"}

def raison(pq):
    if pq == "x1":
        return RAISONS["x1"]
    if pq.startswith("moitié"):
        return pq.replace(".", ",")
    if pq.startswith("x") and pq[1:2].isdigit():
        return "objectif ×" + pq[1:]
    return RAISONS.get(pq.split(" ")[0], pq)

def message_methodes(j, c):
    """Quand toutes les methodes ont tout revendu une alerte : un seul message avec le classement. None sinon."""
    st = j.get("strat") or {}
    if j.get("strat_annonce") or st.get("exclu") or not all(k in st and not st[k].get("exclu") and st[k]["ferme"] for k in VARIANTES):
        return None
    j["strat_annonce"] = True
    import bot
    pct, fixe = c["entr_frais_pct"] / 100, c["entr_frais_fixe"]
    res = sorted(((st[k]["recu"] / st[k]["mise"] - 1) * 100, NUMEROS.get(k, "") + " " + COURTS.get(k, nom)) for k, (nom, _) in VARIANTES.items())[::-1]
    med = ["🏆", "🥈", "🥉"]
    lignes = [f"{med[i] if i < 3 else '▫️'} {'+' if v >= 0 else '−'}{abs(v):.0f} % · {nom}" for i, (v, nom) in enumerate(res)]
    return (f"⚖️ <b>CLASSEMENT DES 7 WALLETS FICTIFS</b>\n💎 <b>{html.escape(j['symbol'])}</b> {bot.rond(j.get('tag'))} — "
            f"les {len(VARIANTES)} wallets ont tout revendu :\n" + "\n".join(lignes) +
            "\n<i>Mêmes achats, même prix. Classement général : dashboard → Portefeuille.</i>")

def variantes(journal, c=None):
    """Resultat de chaque variante sur les memes alertes (celles suivies depuis l'arrivee de la comparaison)."""
    c = c or reglages.lire()
    pct, fixe = c["entr_frais_pct"] / 100, c["entr_frais_fixe"]
    # comparaison juste : seulement les alertes suivies par TOUTES les facons de vendre
    alertes = [j for j in journal if all(not (j.get("strat") or {}).get(k, {"exclu": True}).get("exclu") for k in VARIANTES)]
    out = {"n": len(alertes), "depuis": min((j["t0"] for j in alertes), default=None), "variantes": {}}
    for cle, (nom, _) in VARIANTES.items():
        r = {"nom": NUMEROS.get(cle, "") + " " + nom, "mise": 0.0, "total": 0.0, "categories": {}}
        for j in alertes:
            st = j["strat"].get(cle)
            if not st:
                continue
            q = max(st["mise"] - fixe, 0) * (1 - pct)
            val = st["recu"] + (max(q * st["reste"] * st.get("x", 1) * (1 - pct) - fixe, 0) if not st["ferme"] else 0)
            cat = CATEGORIES.get(j.get("tag"), j.get("tag") or "?")
            k = r["categories"].setdefault(cat, {"n": 0, "mise": 0.0, "total": 0.0})
            k["n"] += 1; k["mise"] += st["mise"]; k["total"] += val
            r["mise"] += st["mise"]; r["total"] += val
        r["mise"], r["total"] = round(r["mise"], 2), round(r["total"], 2)
        for k in r["categories"].values():
            k["mise"], k["total"] = round(k["mise"], 2), round(k["total"], 2)
        out["variantes"][cle] = r
    return out

def soldes(journal, c=None):
    """Solde en SOL de chacun des 7 wallets de test : capital de depart + gains − pertes (+ valeur des achats en cours).
    Chaque achat compte « test_mise » SOL ; le resultat garde le meme % que la simulation (frais compris)."""
    c = c or reglages.lire()
    pct, fixe, mise = c["entr_frais_pct"] / 100, c["entr_frais_fixe"], c["test_mise"]
    out = {}
    for cle in VARIANTES:
        s = {"capital": c["test_capital"], "n": 0, "ouverts": 0, "gagnants": 0, "perdants": 0, "gains": 0.0, "pertes": 0.0, "en_cours": 0.0}
        for j in journal:
            st = (j.get("strat") or {}).get(cle)
            if not st or st.get("exclu") or not st.get("mise"):
                continue
            q = max(st["mise"] - fixe, 0) * (1 - pct)
            val = st["recu"] + (max(q * st["reste"] * st.get("x", 1) * (1 - pct) - fixe, 0) if not st["ferme"] else 0)
            res = (val / st["mise"] - 1) * mise
            s["n"] += 1
            if not st["ferme"]:
                s["ouverts"] += 1
                s["en_cours"] += res
            elif res > 0:
                s["gagnants"] += 1; s["gains"] += res
            else:
                s["perdants"] += 1; s["pertes"] += res
        s["resultat"] = s["gains"] + s["pertes"]
        s["solde"] = s["capital"] + s["resultat"] + s["en_cours"]
        out[cle] = {k: round(v, 6) if isinstance(v, float) else v for k, v in s.items()}
    return out

def sol(v, signe=False):
    t = f"{abs(v):.3f}".replace(".", ",") + " SOL"
    return (("+" if v >= 0 else "−") if signe else ("−" if v < 0 else "")) + t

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
    v = variantes(journal, c)
    if v["n"]:
        out.append(f"\n⚖️ <b>Comparaison des façons de vendre</b> (mêmes {v['n']} alerte{'s' if v['n'] > 1 else ''}, "
                   f"depuis le {datetime.fromtimestamp(v['depuis'], PARIS).strftime('%d/%m %H:%M')})")
        for r in v["variantes"].values():
            cats = " · ".join(f"{e(k)} {euros(x['total'])}/{euros(x['mise'])}" for k, x in sorted(r["categories"].items()))
            out.append(f"• {e(r['nom'])} : <b>{euros(r['total'])}</b> ({signe(r['total'], r['mise'])})" + (f"\n   {cats}" if cats else ""))
    out.append("\n<i>Ce sont des calculs sur les prix passés, pas une promesse.</i>")
    return "\n".join(out)

if __name__ == "__main__":
    with open(os.path.join(reglages.DIR, "journal.json")) as f:
        print(telegram(json.load(f)))
