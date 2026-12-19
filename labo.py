#!/usr/bin/env python3
"""🧪 Labo de stratégies : chaque stratégie a SES propres réglages (sources, note, anti-rug, sécurité, revente, mise).
Elle part d'une copie des réglages de la 🎯 Stratégie ×1,6, puis le patron change ce qu'il veut.
Tout est fictif : aucune ne touche à la ×1,6, aux 3 tests existants, ni au bot (qui ne copie que la ×1,6).
Réglages : labo_conf.json (écrit par le tableau de bord). Achats : labo.json (écrit par le robot, via selection.passage)."""
import json, os, re, secrets, time
import reglages, entrainement

CONF = os.path.join(reglages.DIR, "labo_conf.json")
FICHIER = os.path.join(reglages.DIR, "labo.json")
MAX_STRATS = 8
PREFIXE = "🧪 Labo · "

# (clé, libellé, explication, type b=oui/non n=nombre, unité, pas, min, max, thème, réglage ×1,6 correspondant)
CHAMPS = [
    ("src_alerte", "Acheter les vraies alertes", "Les tokens annoncés dans le groupe Telegram.", "b", "", 0, 0, 0, "🔎 Quels tokens", None),
    ("src_radar", "Acheter les tokens du 📡 radar", "Les tokens qui sortent de pump.fun, repérés par le radar.", "b", "", 0, 0, 0, "🔎 Quels tokens", None),
    ("src_nouv", "Acheter ceux de la 🆕 nouvelle source", "", "b", "", 0, 0, 0, "🔎 Quels tokens", None),
    ("src_precoce", "Acheter les ⏩ entrées plus tôt", "Les tokens repérés avant une vraie alerte.", "b", "", 0, 0, 0, "🔎 Quels tokens", None),
    ("note_min", "Note minimum", "En dessous, elle n'achète pas.", "n", "/100", 5, 0, 100, "🔎 Quels tokens", "sel_note_min"),
    ("frais_min", "Token vu il y a moins de", "Au-delà, elle considère qu'elle arrive trop tard.", "n", "min", 5, 1, 180, "🔎 Quels tokens", None),
    ("securite", "Sécurité Rugcheck", "Oui = elle n'achète pas un token refusé par Rugcheck (mint, freeze, gros portefeuilles…).", "b", "", 0, 0, 0, "🛡 Protection", None),
    ("antirug_actif", "Anti-rug", "Oui = elle n'achète pas un token trop jeune, trop peu liquide ou tenu par les initiés.", "b", "", 0, 0, 0, "🛡 Protection", "antirug_actif"),
    ("antirug_age_min", "Anti-rug : âge minimum sur PumpSwap", "", "n", "min", 1, 0, 1440, "🛡 Protection", "antirug_age_min"),
    ("antirug_liq", "Anti-rug : liquidité minimum", "", "n", "$", 500, 0, 1000000, "🛡 Protection", "antirug_liq"),
    ("antirug_seuil", "Anti-rug : initiés au maximum", "Au-dessus de ce %, elle n'achète pas.", "n", "%", 1, 1, 100, "🛡 Protection", "antirug_seuil"),
    ("esc_actif", "Tokens « escalier » 🪜", "Oui = elle les achète même si l'anti-rug liquidité les bloquerait, et les revend tout à ×1,6.", "b", "", 0, 0, 0, "🛡 Protection", "esc_actif"),
    ("tout_x", "Revendre tout à", "1,6 = +60 %. 0 = ancienne règle (moitié à ×2, le reste s'il recule).", "n", "×", 0.1, 0, 100, "💰 Revente", "top_x"),
    ("moitie_x", "Revendre la moitié à", "0 = non. Ex. 1,3 : la moitié part à +30 %, le reste suit la règle du dessus.", "n", "×", 0.05, 0, 10, "💰 Revente", None),
    ("stop", "Stop : tout vendre si le prix perd", "", "n", "%", 5, 10, 95, "💰 Revente", "sortie_chute"),
    ("mise", "Mise fictive par achat", "", "n", "SOL", 0.01, 0.01, 10, "🎒 Mise", "sel_mise"),
    ("max", "Tokens gardés en même temps, au maximum", "", "n", "", 1, 1, 50, "🎒 Mise", "sel_max"),
]

def defauts(c):
    """Les réglages de la 🎯 Stratégie ×1,6 en ce moment (point de départ d'une nouvelle stratégie)."""
    return {"src_alerte": True, "src_radar": True, "src_nouv": True, "src_precoce": True, "note_min": c["sel_note_min"], "frais_min": 15,
            "securite": True, "antirug_actif": bool(c["antirug_actif"]), "antirug_age_min": c["antirug_age_min"], "antirug_liq": c["antirug_liq"],
            "antirug_seuil": c["antirug_seuil"], "esc_actif": bool(c["esc_actif"]), "tout_x": c["top_x"], "moitie_x": 0,
            "stop": c["sortie_chute"], "mise": c["sel_mise"], "max": c["sel_max"]}

def _lire(f, defaut):
    try:
        with open(f) as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else defaut
    except (FileNotFoundError, ValueError):
        return defaut

def _ecrire(f, d):
    with open(f + ".tmp", "w") as fh:
        json.dump(d, fh, ensure_ascii=False)
    os.replace(f + ".tmp", f)

def strats():
    return _lire(CONF, {}).get("strats") or []

def valider(regl, base):
    """Ne garde que les champs connus, dans les bornes. Renvoie (réglages, erreurs)."""
    out, err = dict(base), []
    for k, lib, _, typ, u, _, mn, mx, _, _ in CHAMPS:
        if k not in regl:
            continue
        if typ == "b":
            out[k] = bool(regl[k])
            continue
        try:
            v = float(regl[k])
        except (TypeError, ValueError):
            err.append(f"{lib} : nombre attendu")
            continue
        if k in ("tout_x", "moitie_x") and v and v < 1.05:
            err.append(f"{lib} : 0 (non) ou au moins 1,05")
            continue
        if v < mn or v > mx:
            err.append(f"{lib} : entre {mn:g} et {mx:g}")
            continue
        out[k] = round(v, 4)
    if not any(out.get(s) for s in ("src_alerte", "src_radar", "src_nouv", "src_precoce")):
        err.append("Il faut au moins une source de tokens.")
    if out.get("moitie_x") and out.get("tout_x") and out["moitie_x"] >= out["tout_x"]:
        err.append("La moitié doit partir AVANT la revente du reste (moitié < tout).")
    return out, err

def nom_propre(nom):
    nom = re.sub(r"\s+", " ", str(nom or "")).strip()[:40]
    return nom

def action(a, donnees, c):
    """Créer, modifier, mettre en pause ou supprimer une stratégie. Renvoie (strats, erreur)."""
    conf = _lire(CONF, {})
    ss = conf.setdefault("strats", [])
    s = next((x for x in ss if x["id"] == donnees.get("id")), None)
    if a == "creer":
        if len(ss) >= MAX_STRATS:
            return ss, f"{MAX_STRATS} stratégies au maximum : supprime-en une d'abord."
        nom = nom_propre(donnees.get("nom")) or f"Test {len(ss) + 1}"
        if any(x["nom"].lower() == nom.lower() for x in ss):
            return ss, "Ce nom existe déjà."
        base = dict(next((x for x in ss if x["id"] == donnees.get("copie")), {}).get("regl") or defauts(c))
        regl, err = valider(donnees.get("regl") or {}, base)
        if err:
            return ss, " ".join(err)
        ss.append({"id": "L" + secrets.token_hex(4), "nom": nom, "cree": time.time(), "actif": True, "regl": regl})
    elif not s:
        return ss, "Stratégie introuvable."
    elif a == "modifier":
        if "nom" in donnees:
            nom = nom_propre(donnees["nom"])
            if not nom:
                return ss, "Il faut un nom."
            if any(x["nom"].lower() == nom.lower() and x is not s for x in ss):
                return ss, "Ce nom existe déjà."
            s["nom"] = nom
        if "actif" in donnees:
            s["actif"] = bool(donnees["actif"])
        if "regl" in donnees:
            regl, err = valider(donnees["regl"] or {}, s["regl"])
            if err:
                return ss, " ".join(err)
            s["regl"] = regl
            s["modifie"] = time.time()
    elif a == "supprimer":
        ss.remove(s)
        d = _lire(FICHIER, {})
        (d.get("pos") or {}).pop(s["id"], None)
        _ecrire(FICHIER, d)
    else:
        return ss, "Action inconnue."
    _ecrire(CONF, conf)
    return ss, None

# ---------- moteur (appelé par selection.passage à chaque passage du robot) ----------
def source(t):
    if t.get("tag"):
        return "alerte"
    return {"radar": "radar", "nouv": "nouv"}.get(t.get("src_test"), "precoce")

NOM_SOURCE = {"alerte": "vraie alerte", "radar": "radar 📡", "nouv": "nouvelle source 🆕", "precoce": "entrée plus tôt ⏩"}

def regle(R, c, esc):
    """La règle de revente d'une stratégie, pour entrainement.avancer."""
    obj = c["esc_x"] if esc else (R["tout_x"] or None)
    g = {"stop": 1 - R["stop"] / 100, "recul": c["top_recul"] / 100}
    if obj:
        g["tout"] = obj
    if R.get("moitie_x") and (not obj or R["moitie_x"] < obj):
        g["moitie"] = R["moitie_x"]
    return g

def passage(tous, dsel, now, c, vus, marches):
    import selection
    ss = strats()
    if not ss:
        return
    d = _lire(FICHIER, {})
    toutes = d.setdefault("pos", {})
    for s in ss:
        if not s.get("actif"):
            continue
        R, pos = s["regl"], toutes.setdefault(s["id"], [])
        c2 = dict(c, antirug_age_min=R["antirug_age_min"], antirug_liq=R["antirug_liq"], antirug_seuil=R["antirug_seuil"], esc_actif=R["esc_actif"])
        deja = {p["addr"] for p in pos if now - p["t"] < 3 * 86400}
        cands = sorted((t for t in tous or [] if (t.get("tag") or t.get("precoce")) and not t.get("attente") and R.get("src_" + source(t))
                        and (t.get("note") or 0) >= R["note_min"] and t.get("price") and t["addr"] not in deja and not t.get("deja")
                        and now - vus.get(t["addr"], now) < R["frais_min"] * 60),
                       key=lambda t: -t["note"])
        for t in cands:
            if sum(1 for p in pos if selection.ouverte(p)) >= R["max"]:
                break
            b = selection.bilan({"capital_sol": dsel.get("capital_sol"), "p": pos}, c, "p")
            if b["capital"] + b["resultat"] - sum(p["mise"] for p in pos if selection.ouverte(p)) < R["mise"]:
                break
            if R["securite"] or R["antirug_actif"]:
                ok = selection.securite_ok(t, dsel, now, c)
                if ok is None or (R["securite"] and not ok):
                    continue
            sec_inf = (t.get("securite") or {}).get("infos") or (dsel.get("sec") or {}).get(t["addr"], {}).get("infos")
            esc = selection.escalier(t, c2)
            if R["antirug_actif"] and not esc:
                raisons, _ = selection.antirug_raisons(sec_inf, t.get("liq") or 0, c2, (t.get("age_h") or 0) * 60)
                if raisons:
                    continue
            j = {"publie": True, "symbol": t["symbol"], "tag": t.get("tag") or t.get("tag_test"), "addr": t["addr"],
                 "t0": now, "p0": t["price"], "liq0": t.get("liq") or 0, "regle": regle(R, c, esc)}
            entrainement.avancer(j, t["price"], t.get("liq") or 0, now, c, cles=[selection.METHODE])
            pos.append({"addr": t["addr"], "symbol": t["symbol"], "t": now, "mise": R["mise"], "note": t["note"],
                        "source": NOM_SOURCE[source(t)], "url": t.get("url"), "j": j, "escalier": esc, "sec": sec_inf})
            deja.add(t["addr"])
    # suivi des achats en cours (un seul appel de prix pour toutes les stratégies du labo)
    ouv = [p for s in ss for p in toutes.get(s["id"]) or [] if selection.ouverte(p)]
    if ouv:
        try:
            res = marches({p["addr"] for p in ouv})
        except Exception:
            res = None
        if res is not None:
            for p in ouv:
                px, liq = res.get(p["addr"]) or (0.0, 0)
                entrainement.avancer(p["j"], px or 1e-30, liq, now, c, cles=[selection.METHODE])
    ids = {s["id"] for s in ss}
    d["pos"] = {k: [p for p in v if selection.ouverte(p) or now - p["t"] < 30 * 86400] for k, v in toutes.items() if k in ids}
    _ecrire(FICHIER, d)

# ---------- pour le classement (wallets.py) ----------
def positions(sid):
    return (_lire(FICHIER, {}).get("pos") or {}).get(sid) or []

def textes(s, c):
    R = s["regl"]
    src = [n for k, n in (("src_alerte", "vraies alertes"), ("src_radar", "📡 radar"), ("src_nouv", "🆕 nouvelle source"), ("src_precoce", "⏩ entrées plus tôt")) if R.get(k)]
    prot = ", ".join(x for x in ("sécurité Rugcheck" if R["securite"] else "", "anti-rug 🛡" if R["antirug_actif"] else "") if x) or "sans protection"
    achete = f"Tokens notés ⭐ {R['note_min']:g}/100 ou plus ({', '.join(src)}), {prot}."
    x = lambda v: f"×{v:g}".replace(".", ",")
    rev = (f"Moitié à {x(R['moitie_x'])}, " if R.get("moitie_x") else "") + (f"tout à {x(R['tout_x'])}" if R["tout_x"] else f"moitié à ×2, le reste s'il recule de {c['top_recul']:g} %") + f". Stop −{R['stop']:g} %."
    return achete, rev
