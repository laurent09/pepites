#!/usr/bin/env python3
"""Test « lancé précoce », en OBSERVATION : rien n'est publié ni acheté.
A chaque passage du robot, note les tokens qui auraient été « lancé » avec des seuils un peu plus bas
(valeur, volume, transactions), puis suit leur prix pendant 24 h et regarde si le vrai robot les a
alertés ensuite, et combien plus cher. But : savoir si baisser un peu les seuils fait acheter plus tôt
et moins cher, sans trop de mauvais tokens, AVANT de changer le vrai robot."""
import json, os, time
import reglages

FICHIER = os.path.join(reglages.DIR, "precoce.json")
SUIVI = 24 * 3600
GARDE = 7 * 86400

def lire():
    try:
        with open(FICHIER) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}

def ecrire(d):
    with open(FICHIER + ".tmp", "w") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(FICHIER + ".tmp", FICHIER)

def passage(tous, journal, now, cfg, marches):
    """tous = tokens examines par le scanner (avec t["precoce"]) ; marches = fonction {addr: (prix, liq)}."""
    d = lire()
    vus = [v for v in d.get("vus", []) if now - v["t"] < GARDE]
    deja = {v["addr"] for v in vus}
    for t in tous or []:
        if t.get("precoce") and t["addr"] not in deja and t.get("price"):
            vus.append({"addr": t["addr"], "symbol": t["symbol"], "t": now, "p": t["price"], "mc": t["mc"],
                        "vol": t["vol"], "tx": t["b"] + t["s"], "url": t["url"], "age_h": round(t["age_h"], 1), "pmax": t["price"], "p_actuel": t["price"]})
            deja.add(t["addr"])
    a_suivre = [v for v in vus if now - v["t"] < SUIVI]
    if a_suivre:
        try:
            res = marches({v["addr"] for v in a_suivre})
        except Exception:
            res = {}
        for v in a_suivre:
            px = (res.get(v["addr"]) or (0, 0))[0]
            if px:
                v["pmax"], v["p_actuel"] = max(v["pmax"], px), px
            elif v["addr"] not in res:
                v["p_actuel"] = 0.0   # plus aucun marche : mort
    for v in vus:   # le vrai robot l'a-t-il alerte ensuite ?
        if "alerte" in v:
            continue
        for j in journal:
            if j.get("addr") == v["addr"] and j["t0"] >= v["t"] - 60 and j.get("p0"):
                v["alerte"] = {"t0": j["t0"], "tag": j.get("tag"), "publie": bool(j.get("publie")),
                               "minutes": round((j["t0"] - v["t"]) / 60), "x": round(j["p0"] / v["p"], 2)}
                break
    d.update(vus=vus, dernier=now)
    ecrire(d)
