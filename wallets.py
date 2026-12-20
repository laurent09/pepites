#!/usr/bin/env python3
"""Tous les wallets fictifs au meme endroit, pour un classement unique (tableau de bord + Telegram),
et le « résumé des tests » : les messages de test (7 methodes, ⏩, radar, guetteurs) ne partent plus un par un
sur Telegram ; ils s'accumulent ici et partent en UN message par heure."""
import fcntl, html, json, os, time
import reglages

FILE = os.path.join(reglages.DIR, "resume_tests.json")

def lire(nom, defaut):
    try:
        with open(os.path.join(reglages.DIR, nom)) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return defaut

# ---------- File d'attente du résumé horaire (plusieurs robots y écrivent : verrou) ----------
def _avec_verrou(fonction):
    with open(FILE + ".lock", "a") as verrou:
        fcntl.flock(verrou, fcntl.LOCK_EX)
        try:
            d = lire("resume_tests.json", {})
            r = fonction(d)
            with open(FILE + ".tmp", "w") as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(FILE + ".tmp", FILE)
            return r
        finally:
            fcntl.flock(verrou, fcntl.LOCK_UN)

def signe(x):
    return f"+{x:.0f}" if x >= 0 else f"−{abs(x):.0f}"

def detail(c=None):
    """True = les messages de test partent un par un (ancien fonctionnement)."""
    return bool((c or reglages.lire()).get("tg_tests_detail"))

def noter(ligne, genre="info"):
    """Ajoute une ligne au prochain résumé. genre : achat, gain, perte, reperage, info."""
    _avec_verrou(lambda d: d.setdefault("lignes", []).append({"t": time.time(), "l": ligne, "g": genre}))

def envoyer_si_l_heure(send, c, journal=None):
    """Envoie le résumé s'il est l'heure (réglage tg_resume_min) et qu'il y a du nouveau."""
    now = time.time()
    d = lire("resume_tests.json", {})
    if now - d.get("dernier", 0) < c["tg_resume_min"] * 60:
        return
    def prendre(d):
        lignes = d.get("lignes") or []
        debut = d.get("dernier") or (lignes[0]["t"] if lignes else now)
        d["lignes"], d["dernier"] = [], now
        return lignes, debut
    lignes, debut = _avec_verrou(prendre)
    if not lignes:
        return
    n = lambda g: sum(1 for l in lignes if l["g"] == g)
    hm = lambda t: time.strftime("%H:%M", time.localtime(t))
    corps = "\n".join(l["l"] for l in lignes[-60:])
    if len(lignes) > 60:
        corps = f"… et {len(lignes) - 60} lignes plus anciennes\n" + corps
    tete = (f"🧪 <b>TESTS · {hm(debut)} → {hm(now)}</b>\n"
            f"🛒 {n('achat')} achat{'s' if n('achat') > 1 else ''} · 🟩 {n('gain')} vente{'s' if n('gain') > 1 else ''} gagnante{'s' if n('gain') > 1 else ''}"
            f" · 🟥 {n('perte')} perdante{'s' if n('perte') > 1 else ''} · 👀 {n('reperage')} repérage{'s' if n('reperage') > 1 else ''}\n")
    top = classement(journal, c)
    tests = [w for w in top if w["groupe"] == "test" and w["n"]]
    podium = ""
    if tests:
        podium = "\n🏆 <b>Les 3 meilleures façons de revendre</b>\n" + "\n".join(
            f"{['🥇', '🥈', '🥉'][i]} {html.escape(w['nom'])} : <b>{signe(w['pct'])} %</b> ({w['n']} achats)"
            for i, w in enumerate(tests[:3]))
    texte = tete + f"<blockquote expandable>{corps}</blockquote>" + podium + "\n<i>Détail : tableau de bord → 🏆 Wallets</i>"
    garde = lignes[-60:]
    while len(texte) > 4000 and len(garde) > 1:   # trop long pour Telegram : on garde les plus récentes, ligne entière
        garde = garde[1:]
        corps = f"… et {len(lignes) - len(garde)} lignes plus anciennes\n" + "\n".join(l["l"] for l in garde)
        texte = tete + f"<blockquote expandable>{corps}</blockquote>" + podium + "\n<i>Détail : tableau de bord → 🏆 Wallets</i>"
    send(texte)

# ---------- ⏩ wallet test (par source) ----------
def wallet_test(c=None):
    c = c or reglages.lire()
    out, cap = {}, c["test_capital"]
    for v in lire("precoce.json", {}).get("vus", []):
        wt = v.get("w") or {}
        if not wt.get("mise"):
            continue
        s = out.setdefault(v.get("src", "precoce"), {"n": 0, "ouverts": 0, "gagnants": 0, "perdants": 0, "total": 0.0, "lignes": [],
                                                     "capital": cap, "gains": 0.0, "pertes": 0.0, "en_cours": 0.0})
        s["n"] += 1
        if wt.get("ouvert"):
            s["ouverts"] += 1
            x = (v.get("p_actuel") or 0) / v["p"] if v.get("p") else 0
            res = None
            s["en_cours"] += wt["mise"] * 0.98 * 0.98 * x - wt["mise"]
        else:
            res = wt["recu"] - wt["mise"]
            s["total"] += res
            s["gagnants" if res > 0 else "perdants"] += 1
            s["gains" if res > 0 else "pertes"] += res
            x = wt.get("x")
        s["lignes"].append({"symbol": v.get("symbol"), "t": wt.get("t") or v["t"], "ouvert": bool(wt.get("ouvert")),
                            "x": x, "resultat": res, "pourquoi": wt.get("pourquoi"), "url": v.get("url")})
    for s in out.values():
        s["solde"] = round(s["capital"] + s["total"] + s["en_cours"], 6)
        s["total"] = round(s["total"], 6)
        s["lignes"] = sorted(s["lignes"], key=lambda l: -l["t"])[:30]
    return out

# ---------- 🧪 wallet principal (robot d'achat, simulation) ----------
def principal(c):
    pos = [p for p in lire("achats/positions.json", []) if not p.get("reel")]
    prix = (lire("achats/etat.json", {}) or {}).get("prix") or {}
    ferme = ouvert = 0.0
    g = pe = ouv = 0
    for p in pos:
        reste = p["tokens_restants"] / p["tokens"] if p.get("tokens") else 0
        v = prix.get(p["addr"])
        v = v[0] if isinstance(v, (list, tuple)) else v
        x = ((v or p.get("px_dernier") or p.get("px0") or 0) / p["px0"]) if p.get("px0") else 0
        res = p["sol_recu"] + (p["mise"] * reste * x if p["ouverte"] else 0) - p["mise"]
        if p["ouverte"]:
            ouvert += res; ouv += 1
        else:
            ferme += res
            if res > 0: g += 1
            else: pe += 1
    cap = c["achat_capital_fictif"]
    return {"capital": cap, "solde": cap + ferme + ouvert, "n": len(pos), "ouverts": ouv, "gagnants": g, "perdants": pe}

# ---------- Les noms des wallets (un code court + ce qu'il achète + sa façon de revendre) ----------
NOM_PRINCIPAL = "💼 PRINCIPAL · copie du vrai wallet"
NOM_SEL = "🎯 TOP ⭐ · meilleures notes"
SRC_NOM = {"alertes": ("A", "🔔 Alertes"), "radar": ("R", "📡 Radar"), "precoce": ("P", "⏩ Avant-alerte"), "nouv": ("N", "🆕 Nouvelle source")}

def nom_methode(src, k):
    """Ex. « A6 · 🔔 Alertes · Rapide +30 % » : A = achète les vraies alertes, 6 = 6e façon de revendre."""
    import entrainement
    lettre, quoi = SRC_NOM[src]
    return f"{lettre}{list(entrainement.VARIANTES).index(k) + 1} · {quoi} · {entrainement.COURTS.get(k, k)}"

def nom_simple(src, c):
    lettre, quoi = SRC_NOM[src]
    return f"{lettre}0 · {quoi} · Tout à ×{c['precoce_w_objectif']:g} · stop −{c['precoce_w_stop']:g} %"

# ---------- Les achats de chaque wallet (même présentation pour tous) ----------
def _l(symbol, t, ouvert, x, res, pourquoi=None, url=None, note=None, tf=None, mise=None):
    return {"symbol": symbol or "?", "t": t, "ouvert": bool(ouvert), "x": None if x is None else round(x, 2),
            "resultat": round(res or 0, 6), "pourquoi": pourquoi, "url": url, "note": note, "tf": tf, "mise": mise}

def _tf(st):
    """Heure de la derniere vente d'une methode (connue depuis le 18/12)."""
    v = (st.get("ventes") or [[None]])[-1]
    return v[2] if len(v) > 2 else None

def _ventes_txt(ventes):
    import entrainement
    return " puis ".join(f"{entrainement.raison(r)} à ×{str(x).replace('.', ',')}" for r, x, *_ in ventes) or None

def lignes_methode(entrees, cle, c):
    """Achats d'une des 7 methodes, avec le meme calcul que entrainement.soldes."""
    pct, fixe, mise = c["entr_frais_pct"] / 100, c["entr_frais_fixe"], c["test_mise"]
    out = []
    for j in entrees:
        st = (j.get("strat") or {}).get(cle)
        if not st or st.get("exclu") or not st.get("mise"):
            continue
        q = max(st["mise"] - fixe, 0) * (1 - pct)
        val = st["recu"] + (max(q * st["reste"] * st.get("x", 1) * (1 - pct) - fixe, 0) if not st["ferme"] else 0)
        x = st.get("x") if not st["ferme"] else (st["ventes"][-1][1] if st.get("ventes") else None)
        out.append(_l(j.get("symbol"), j.get("t0"), not st["ferme"], x, (val / st["mise"] - 1) * mise,
                      _ventes_txt(st.get("ventes") or []), j.get("url"), j.get("note"), _tf(st) if st["ferme"] else None, mise))
    return out

def lignes_principal(c):
    pos = [p for p in lire("achats/positions.json", []) if not p.get("reel")]
    prix = (lire("achats/etat.json", {}) or {}).get("prix") or {}
    out = []
    for p in pos:
        reste = p["tokens_restants"] / p["tokens"] if p.get("tokens") else 0
        v = prix.get(p["addr"])
        v = v[0] if isinstance(v, (list, tuple)) else v
        x = ((v or p.get("px_dernier") or p.get("px0") or 0) / p["px0"]) if p.get("px0") else 0
        res = p["sol_recu"] + (p["mise"] * reste * x if p["ouverte"] else 0) - p["mise"]
        vt = " puis ".join(f"{e.get('raison')} à ×{str(e.get('x')).replace('.', ',')}" for e in p.get("ventes") or []) or None
        out.append(_l(p.get("symbol"), p.get("t"), p["ouverte"], x if p["ouverte"] else (p["ventes"][-1]["x"] if p.get("ventes") else x), res, vt, p.get("url"),
                      None, None if p["ouverte"] or not p.get("ventes") else p["ventes"][-1].get("t"), p.get("mise")))
    return out

def lignes_selection(c, cle="positions"):
    import selection
    out = []
    for p in selection.lire().get(cle) or []:
        st = (p["j"].get("strat") or {}).get(selection.METHODE) or {}
        ouv = selection.ouverte(p)
        x = st.get("x") if ouv else (st["ventes"][-1][1] if st.get("ventes") else st.get("x"))
        out.append(_l(p.get("symbol"), p.get("t"), ouv, x, selection.resultat(p, c), _ventes_txt(st.get("ventes") or []), p.get("url"), p.get("note"),
                      None if ouv else _tf(st), p.get("mise")))
    return out

def lignes_test(src, c):
    out = []
    for v in lire("precoce.json", {}).get("vus", []):
        wt = v.get("w") or {}
        if not wt.get("mise") or v.get("src", "precoce") != src:
            continue
        if wt.get("ouvert"):
            x = (v.get("p_actuel") or 0) / v["p"] if v.get("p") else 0
            res = wt["mise"] * 0.98 * 0.98 * x - wt["mise"]
        else:
            x, res = wt.get("x"), wt["recu"] - wt["mise"]
        out.append(_l(v.get("symbol"), wt.get("t") or v["t"], wt.get("ouvert"), x, res, wt.get("pourquoi"), v.get("url"),
                      None, wt.get("fin"), wt["mise"]))
    return out

# ---------- Historique de tous les mouvements (achats et ventes de tous les wallets) ----------
def _mvts_strat(nom, entrees, cle, mise, c, t_achat=None):
    """Achats et ventes d'une methode ; les ventes n'ont une heure que depuis le 18/12 (avant : non listees)."""
    pct, fixe = c["entr_frais_pct"] / 100, c["entr_frais_fixe"]
    out = []
    for j, ta in entrees:
        st = (j.get("strat") or {}).get(cle)
        if not st or st.get("exclu") or not st.get("mise"):
            continue
        out.append({"t": ta or j.get("t0"), "w": nom, "s": j.get("symbol"), "g": "achat", "sol": mise, "url": j.get("url")})
        vs = st.get("ventes") or []
        for i, v in enumerate(vs):
            if len(v) < 4:
                continue
            fin = st["ferme"] and i == len(vs) - 1
            m = {"t": v[2], "w": nom, "s": j.get("symbol"), "g": "vente", "sol": round(v[3] * mise, 6), "x": v[1],
                 "pq": v[0], "url": j.get("url")}
            if fin:
                m["res"] = round((st["recu"] / st["mise"] - 1) * mise, 6)
            out.append(m)
    return out

def historique(journal=None, c=None, heures=48):
    """Tous les mouvements des wallets fictifs des dernieres heures, du plus recent au plus ancien."""
    import entrainement, selection
    c = c or reglages.lire()
    journal = journal if journal is not None else lire("journal.json", [])
    mise = c["test_mise"]
    ev = []
    for k in entrainement.VARIANTES:
        ev += _mvts_strat(nom_methode("alertes", k), [(j, None) for j in journal], k, mise, c)
    vus = lire("precoce.json", {}).get("vus", [])
    ic = {"radar": "📡", "precoce": "⏩", "nouv": "🆕"}
    for src, i in ic.items():
        ent = [(dict(v["j"], url=v.get("url")), (v.get("w") or {}).get("t")) for v in vus if v.get("j") and v.get("src", "precoce") == src]
        for k in entrainement.VARIANTES:
            ev += _mvts_strat(nom_methode(src, k), ent, k, mise, c)
    for v in vus:
        wt = v.get("w") or {}
        if not wt.get("mise"):
            continue
        nom = nom_simple(v.get("src", "precoce"), c)
        ev.append({"t": wt.get("t") or v["t"], "w": nom, "s": v.get("symbol"), "g": "achat", "sol": wt["mise"], "url": v.get("url")})
        if not wt.get("ouvert") and wt.get("fin"):
            ev.append({"t": wt["fin"], "w": nom, "s": v.get("symbol"), "g": "vente", "sol": wt.get("recu"), "x": wt.get("x"),
                       "pq": wt.get("pourquoi"), "res": round(wt.get("recu", 0) - wt["mise"], 6), "url": v.get("url")})
    try:
        for p in selection.lire().get("positions") or []:
            ev += _mvts_strat(NOM_SEL, [(dict(p["j"], url=p.get("url")), p.get("t"))], selection.METHODE, p.get("mise") or c["sel_mise"], c)
    except Exception:
        pass
    for p in lire("achats/positions.json", []):
        if p.get("reel"):
            continue
        nom = NOM_PRINCIPAL
        ev.append({"t": p.get("t"), "w": nom, "s": p.get("symbol"), "g": "achat", "sol": p.get("mise"), "url": p.get("url")})
        vs = p.get("ventes") or []
        for i, v in enumerate(vs):
            m = {"t": v.get("t"), "w": nom, "s": p.get("symbol"), "g": "vente", "sol": round(v.get("sol") or 0, 6), "x": v.get("x"),
                 "pq": v.get("raison"), "url": p.get("url")}
            if not p.get("ouverte") and i == len(vs) - 1:
                m["res"] = round(p["sol_recu"] - p["mise"], 6)
            ev.append(m)
    limite = time.time() - heures * 3600
    ev = [m for m in ev if (m.get("t") or 0) >= limite]
    for m in ev:
        if m.get("pq"):
            m["pq"] = entrainement.raison(m["pq"]) if not str(m["pq"])[:1] in "🎯🛑⏰🟥" else m["pq"]
    return sorted(ev, key=lambda m: -m["t"])[:400]

# ---------- Classement unique ----------
REVENTE = {   # comment chaque methode revend, en clair
    "actuelle": "Vend la moitié à ×2, puis la moitié du reste à ×5, ×10… Tout vendu si le prix chute de 50 %.",
    "x1_13": "Comme le n° 1 (moitié à ×2, le reste plus haut), mais dès que le prix a fait ×1,3, il revend tout s'il retombe au prix d'achat.",
    "x1_15": "Comme le n° 1 (moitié à ×2, le reste plus haut), mais dès que le prix a fait ×1,5, il revend tout s'il retombe au prix d'achat.",
    "temps1h": "Comme le n° 1 (moitié à ×2, le reste plus haut), mais s'il n'a pas pris +30 % au bout d'1 heure, il revend tout.",
    "x2_2h": "Vend tout à ×2. Sinon, il revend tout au bout de 2 heures.",
    "petits": "Vend tout dès +30 % (×1,3). Stop : revend tout à −30 %.",
    "x15_1h": "Vend tout à ×1,5. Stop à −30 %. Sinon, il revend tout au bout d'1 heure.",
}
SOURCES = {   # ce que chaque groupe achète, en clair
    "alertes": "Chaque vraie alerte publiée sur Telegram (🟡 tôt, 🟢 lancé, 🔵 réveil).",
    "radar": "Les jeunes tokens sortis de pump.fun, suivis par le radar 📡, avant toute vraie alerte.",
    "precoce": "Les tokens qui montent mais pas encore assez pour une vraie alerte (dès 100 k$).",
    "nouv": "Les tokens trouvés par la nouvelle source 🆕 (listes GeckoTerminal), avant toute vraie alerte.",
}

def classement(journal=None, c=None):
    """Tous les wallets fictifs, du meilleur au moins bon (en % du capital de depart).
    groupe : « argent » (ceux qui comptent pour de vrai : 🎯 et 🧪) ou « test ».
    Chaque wallet dit en clair ce qu'il achete (achete), comment il revend (revend) et combien il mise (mise)."""
    import entrainement, precoce, selection
    c = c or reglages.lire()
    journal = journal if journal is not None else lire("journal.json", [])
    out = []
    def ajouter(nom, groupe, quoi, b, lignes=None, cle=None, achete="", revend="", mise=None, role=""):
        if not b:
            return
        cap = b.get("capital") or 1
        lignes = sorted(lignes or [], key=lambda l: -(l["t"] or 0))
        fin = [l for l in lignes if not l["ouvert"]]
        out.append({"nom": nom, "groupe": groupe, "quoi": quoi, "n": b.get("n", 0), "ouverts": b.get("ouverts", 0),
                    "gagnants": b.get("gagnants", 0), "perdants": b.get("perdants", 0),
                    "capital": round(cap, 6), "solde": round(b["solde"], 6), "pct": round((b["solde"] / cap - 1) * 100, 1),
                    "gains": round(sum(l["resultat"] for l in fin if l["resultat"] > 0), 6),
                    "pertes": round(sum(l["resultat"] for l in fin if l["resultat"] <= 0), 6),
                    "en_cours": round(sum(l["resultat"] for l in lignes if l["ouvert"]), 6),
                    "lignes": lignes[:80], "eteint": bool(cle and c.get("eteint_" + cle)),
                    "achete": achete, "revend": revend, "mise": mise, "role": role})
    try:
        ajouter(NOM_SEL, "argent", "les tokens les mieux notés ⭐", selection.bilan(selection.lire(), c), lignes_selection(c),
                achete=f"Seulement les tokens notés ⭐ {c['sel_note_min']}/100 ou plus (petits, jeunes, pas encore partis), "
                       f"vus il y a moins de 15 min, sécurité OK. {c['sel_max']} tokens maximum en même temps."
                       + (f" 🛡 Anti-rug : il n'achète pas un token arrivé depuis moins de {c['antirug_age_min']:g} min, ni si la liquidité est sous {c['antirug_liq']:,.0f} $".replace(",", " ")
                          + f" ou si les insiders ont {c['antirug_seuil']:g} % ou plus." if c.get("antirug_actif") else ""),
                revend=(f"Vend TOUT dès ×{c['top_x']:g}".replace(".", ",") + ". Dès que le prix a fait ×1,5, il revend tout s'il retombe au prix d'achat. Stop : tout vendu à −50 %." if c.get("top_x") else
                        f"Vend la moitié à ×2, puis le reste dès que le prix recule de {c['top_recul']:g} % depuis son plus haut. Dès que le prix a fait ×1,5, il revend tout s'il retombe au prix d'achat. Stop : tout vendu à −50 %.")
                       + (f" 🪜 Token « escalier » (montée lente poussée par un robot) : il revend tout à ×{c['esc_x']:g}." if c.get("esc_actif") else ""),
                mise=c["sel_mise"], role=f"Il ne prend que les tokens les mieux notés ⭐ (test « petit budget » : {c['sel_capital_eur']:g} € de départ).")
    except Exception:
        pass
    try:
        dsel = selection.lire()
        if dsel.get("x16"):
            anc = bool(c.get("top_x"))
            ajouter("🧪 TOP ancienne règle (test)" if anc else "🧪 TOP ×1,6 (test)", "argent", "les mêmes tokens que 🎯 TOP ⭐", selection.bilan(dsel, c, "x16"), lignes_selection(c, "x16"),
                    achete="Exactement les mêmes tokens que le wallet 🎯 TOP ⭐, au même moment et au même prix (depuis le 19/12).",
                    revend=(f"L'ancienne règle du TOP : moitié à ×2, puis le reste dès que le prix recule de {c['top_recul']:g} % depuis son plus haut. Tout au prix d'achat s'il retombe après ×1,5. Stop : tout vendu à −50 %." if anc else
                            f"Vend tout dès ×{selection.X16:g}".replace(".", ",") + ". Tout au prix d'achat s'il retombe après ×1,5. Stop : tout vendu à −50 %, ou s'il y a un rug."),
                    mise=c["sel_mise"], role="Test : est-ce que le TOP gagnait plus avec son ancienne règle (attendre ×2) ?" if anc else "Test : est-ce qu'encaisser tout à ×1,6 rapporte plus que la revente actuelle du TOP ?")
    except Exception:
        pass
    try:
        dsel = selection.lire()
        if False and dsel.get("srad"):   # 🧪 « TOP sans radar » retiré le 20/12
            ajouter("🧪 TOP sans radar (test)", "argent", "les tokens bien notés ⭐, sauf ceux du radar", selection.bilan(dsel, c, "srad"), lignes_selection(c, "srad"),
                    achete=f"Les mêmes règles que le wallet 🎯 TOP ⭐ (note ⭐ {c['sel_note_min']}/100 ou plus, moins de 15 min, sécurité, anti-rug), "
                           f"mais jamais un token trouvé par le 📡 radar : seulement les vraies alertes et la nouvelle source. Ses propres {c['sel_max']} places (depuis le 19/12).",
                    revend="Exactement comme le 🎯 TOP ⭐.", mise=c["sel_mise"],
                    role="Test : le TOP gagne-t-il plus sans les tokens du radar ?")
    except Exception:
        pass
    try:
        dsel = selection.lire()
        if False and (dsel.get("m13") or c.get("moitie_x")):   # 🧪 « TOP moitié tôt » retiré le 20/12 (−62 %)
            mx = f"{c.get('moitie_x') or 1.3:g}".replace(".", ",")
            ajouter("🧪 TOP moitié tôt (test)", "argent", "les mêmes tokens que 🎯 TOP ⭐", selection.bilan(dsel, c, "m13"), lignes_selection(c, "m13"),
                    achete="Exactement les mêmes tokens que le wallet 🎯 TOP ⭐, au même moment et au même prix (depuis le 19/12 après-midi).",
                    revend=f"Vend la MOITIÉ dès ×{mx}, puis le reste comme le 🎯 TOP ⭐" + (f" (tout à ×{c['top_x']:g})".replace(".", ",") if c.get("top_x") else "") + ". Stop : tout vendu à −50 %.",
                    mise=c["sel_mise"], role="Test : sécuriser la moitié tôt limite-t-il les pertes quand un token s'effondre juste après ?")
    except Exception:
        pass
    try:   # 🧪 labo : stratégies avec leurs propres réglages
        import labo
        dsel = selection.lire()
        for st in labo.strats():
            pos = labo.positions(st["id"])
            ach, rev = labo.textes(st, c)
            lig = []
            for p in pos:
                s2 = (p["j"].get("strat") or {}).get(selection.METHODE) or {}
                ouv = selection.ouverte(p)
                x = s2.get("x") if ouv else (s2["ventes"][-1][1] if s2.get("ventes") else s2.get("x"))
                lig.append(_l(p.get("symbol"), p.get("t"), ouv, x, selection.resultat(p, c), _ventes_txt(s2.get("ventes") or []), p.get("url"),
                              p.get("note"), None if ouv else _tf(s2), p.get("mise")))
            b = selection.bilan({"capital_sol": dsel.get("capital_sol"), "p": pos}, c, "p")
            ajouter(labo.PREFIXE + st["nom"], "argent", "stratégie du labo", b, lig, achete=ach, revend=rev, mise=st["regl"]["mise"],
                    role="Labo : une stratégie avec ses propres réglages, pour tester d'autres choix sans toucher à la ×1,6.")
            out[-1].update(labo=st["id"], labo_actif=bool(st.get("actif")), labo_cree=st.get("cree"), labo_zero=st.get("zero"))
    except Exception:
        pass
    try:
        cats = [n for k, n in (("achat_tot", "🟡 tôt"), ("achat_lance", "🟢 lancé"), ("achat_reveil", "🔵 réveil")) if c.get(k)]
        quoi_p = ("les mêmes tokens que 🎯 TOP ⭐" if c.get("achat_top") else "les alertes " + ", ".join(cats)) + " (simulation du robot d'achat)"
        ach_p = (f"Les mêmes tokens que le wallet 🎯 TOP ⭐ (notés ⭐ {c['sel_note_min']}/100 ou plus), {c['achat_max_ouverts']} au maximum en même temps."
                 if c.get("achat_top") else f"Les vraies alertes {', '.join(cats) or '(aucune catégorie cochée)'}, {c['achat_max_jour']:g} achats maximum par jour.")
        import labo
        rob = labo.robot_strat()
        if rob and c.get("achat_top"):   # 🤖 le robot suit une stratégie du labo
            quoi_p = f"les mêmes tokens que {labo.PREFIXE}{rob['nom']} (simulation du robot d'achat)"
            ach_p = f"Les mêmes tokens que la stratégie « {rob['nom']} » du labo, {c['achat_max_ouverts']} au maximum en même temps."
        rev_p = (("Comme la stratégie « " + rob["nom"] + " » : " + labo.textes(rob, c)[1] + " Tout vendu aussi s'il y a un rug.") if rob and c.get("achat_top") else None)
        ajouter(NOM_PRINCIPAL, "argent", quoi_p, principal(c), lignes_principal(c),
                achete=ach_p,
                revend=rev_p or (f"Comme le 🎯 TOP : vend TOUT dès ×{c['top_x']:g}".replace(".", ",") + ". Tout au prix d'achat s'il retombe après ×1,5. Tout vendu s'il perd 50 % ou s'il y a un rug." if c.get("achat_top") and c.get("top_x") else
                        "Vend la moitié à ×2, puis la moitié du reste à chaque palier (×5, ×10…). " + ("Tout au prix d'achat s'il retombe après ×1,5. " if c.get("achat_top") else "") + "Tout vendu s'il perd 50 %, s'il retombe de moitié après ×2, ou s'il y a un rug."),
                mise=c["achat_mise_sol"], role="La copie exacte de ton futur vrai wallet : le jour où tu coches « Mode RÉEL », c'est lui qui achète pour de vrai.")
    except Exception:
        pass
    role7 = ("Wallet d'essai. La lettre dit ce qu'il achète (A = vraies alertes, R = radar, P = avant-alerte, N = nouvelle source), "
             "le chiffre sa façon de revendre (1 à 7). Tous les wallets d'une même lettre achètent les mêmes tokens au même moment.")
    for k, s in entrainement.soldes(journal, c).items():
        ajouter(nom_methode("alertes", k), "test", "toutes les vraies alertes", s, lignes_methode(journal, k, c), k,
                achete=SOURCES["alertes"], revend=REVENTE[k], mise=c["test_mise"], role=role7)
    for k, s in wallet_test(c).items():
        ajouter(nom_simple(k, c), "test", "tokens pas encore alertés", s, lignes_test(k, c),
                achete=SOURCES.get(k, ""), revend=f"Vend tout à ×{c['precoce_w_objectif']:g}. Stop à −{c['precoce_w_stop']:g} %. Sinon, il revend tout au bout de {c['precoce_w_temps_h']:g} h.",
                mise=c["precoce_w_mise"], role="Teste si acheter AVANT les vraies alertes rapporte plus.")
    vus = lire("precoce.json", {}).get("vus", [])
    for src, (ic, quoi) in {"radar": ("📡", "tokens du radar"), "precoce": ("⏩", "entrées plus tôt"),
                            "nouv": ("🆕", "nouvelle source")}.items():
        if any(v.get("j") and v.get("src", "precoce") == src for v in vus):
            for k, s in precoce.soldes_radar(vus, c, src).items():
                ajouter(nom_methode(src, k), "test", quoi, s,
                        lignes_methode([dict(v["j"], url=v.get("url")) for v in vus if v.get("j") and v.get("src", "precoce") == src], k, c), k,
                        achete=SOURCES[src], revend=REVENTE[k], mise=c["test_mise"], role=role7)
    # Tri : visibles = 🎯 TOP + les methodes encore allumees sur les vraies alertes (A…) ;
    # « eteint » = pas rentable (garde pour memoire) ; « pause » = principal (voir 🤖 Robot) et wallets des autres sources
    for x in out:
        if x["nom"] == NOM_PRINCIPAL:
            x["groupe"], x["note_groupe"] = "pause", "C'est la simulation du robot d'achat : tout est sur la page 🤖 Robot."
        elif x["nom"] == NOM_SEL:   # 🎯 TOP mis de côté le 20/12 (−64 %) : il continue de tourner, mais rangé avec les éteints
            x["groupe"], x["note_groupe"] = "eteint", "Mis de côté le 20/12 (−64 %) : il continue de tourner pour mémoire."
        elif x["groupe"] == "test" and x["eteint"]:
            x["groupe"] = "eteint"
        elif x["groupe"] == "test" and not x["nom"].startswith("A"):
            x["groupe"] = "pause"
    ordre = {"argent": 0, "test": 1, "eteint": 2, "pause": 3}
    return sorted(out, key=lambda x: (ordre[x["groupe"]], -x["pct"]))
