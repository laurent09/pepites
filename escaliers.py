#!/usr/bin/env python3
"""🪜 Guetteur d'escaliers (demande du 19/12).
Le robot voit passer environ 1 000 tokens par jour (📡 radar, 🆕 nouvelle source, entrées plus tôt, vraies alertes),
mais il ne les regarde qu'une fois. Les montées « en escalier » démarrent souvent 20 min à quelques heures après.
Ici, on garde ces tokens en surveillance quelques heures : chaque minute, prix, volume et transactions sur DexScreener
(30 tokens par demande), on fabrique des bougies de 5 min, et on repère le début d'un escalier :
  - au moins N montées sur les 6 dernières bougies de 5 min,
  - une hausse franche mais pas déjà finie (entre +hausse_min et ×hausse_max sur 30 min),
  - pas de saut brutal (une bougie à plus de +saut_max %),
  - peu de mèches (des vendeurs qui attendent en haut), assez de volume, token pas trop vieux ni trop gros.
Chaque escalier repéré devient un « signal » (une seule fois par token) : les stratégies du 🧪 Labo qui ont la
source « 🪜 escaliers » peuvent l'acheter (argent fictif). Ce module n'achète rien et n'envoie aucun message."""
import json, os, statistics, time
import reglages

FICHIER = os.path.join(reglages.DIR, "escaliers.json")
BOUGIE = 300            # bougies de 5 min
GARDE_SUIVI = 12 * 3600  # un token est surveillé 12 h après avoir été vu
GARDE_SIGNAL = 3 * 86400
MAX_SUIVIS = 450        # au plus 15 demandes DexScreener par minute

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

def candidats(journal, now):
    """Tokens vus récemment par le robot : {addr: (symbole, vu_le, source)}."""
    out = {}
    try:
        with open(os.path.join(reglages.DIR, "precoce.json")) as f:
            for v in json.load(f).get("vus", []):
                if now - v["t"] < GARDE_SUIVI:
                    out.setdefault(v["addr"], (v.get("symbol"), v["t"], v.get("src") or "precoce"))
    except (FileNotFoundError, ValueError):
        pass
    for j in journal or []:
        if now - j.get("t0", 0) < GARDE_SUIVI:
            out.setdefault(j["addr"], (j.get("symbol"), j["t0"], "alerte"))
    return out

def releve(addrs):
    """Photo DexScreener de chaque token (paire la plus liquide)."""
    import scanner
    res, addrs = {}, list(addrs)
    for i in range(0, len(addrs), 30):
        try:
            paires = scanner.get("/tokens/v1/solana/" + ",".join(addrs[i:i + 30]))
        except Exception as e:
            print(f"escaliers DexScreener : {type(e).__name__}")
            continue
        for p in paires or []:
            a = (p.get("baseToken") or {}).get("address")
            liq = (p.get("liquidity") or {}).get("usd") or 0
            if a in addrs and liq >= (res.get(a) or {}).get("liq", -1):
                tx = (p.get("txns") or {}).get("m5") or {}
                pc = p.get("priceChange") or {}
                res[a] = {"p": float(p.get("priceUsd") or 0), "liq": liq, "mc": p.get("marketCap") or p.get("fdv") or 0,
                          "v5": (p.get("volume") or {}).get("m5") or 0, "b5": tx.get("buys", 0), "s5": tx.get("sells", 0),
                          "cree": (p.get("pairCreatedAt") or 0) / 1000, "url": p.get("url"),
                          "paire": p.get("pairAddress"), "h1": pc.get("h1") or 0, "m5": pc.get("m5") or 0}
        time.sleep(0.3)
    return res

def bougies(serie, now):
    """Bougies de 5 min [debut, ouverture, haut, bas, cloture, volume] à partir des relevés (une par minute)."""
    out = {}
    for t, p, v5 in serie:
        if not p:
            continue
        k = int(t // BOUGIE) * BOUGIE
        b = out.get(k)
        if b is None:
            out[k] = [k, p, p, p, p, v5]
        else:
            b[2], b[3], b[4], b[5] = max(b[2], p), min(b[3], p), p, max(b[5], v5)
    return [out[k] for k in sorted(out)]

GECKO_PAR_PASSAGE = 3   # GeckoTerminal : peu de demandes par minute, on garde les plus prometteurs

def historique(paire):
    """Bougies de 5 min des 50 dernières minutes sur GeckoTerminal (pour juger tout de suite un token qui monte déjà)."""
    import urllib.request
    req = urllib.request.Request(f"https://api.geckoterminal.com/api/v2/networks/solana/pools/{paire}/ohlcv/minute?aggregate=5&limit=10&currency=usd",
                                 headers={"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.load(r)
    return [[int(b[0]), b[1], b[2], b[3], b[4], b[5]] for b in sorted(((d.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or [])]

def fusion(hist, propres):
    """Historique GeckoTerminal + nos propres relevés (les nôtres priment sur les bougies communes, la dernière est en cours)."""
    out = {b[0]: list(b) for b in hist}
    for b in propres:
        out[b[0]] = b
    return [out[k] for k in sorted(out)]

def juger(c, info, now, cfg):
    """(escalier ?, détails) sur les 7 dernières bougies de 5 min (la dernière peut être en cours)."""
    if len(c) < 7 or now - c[-7][0] > 8 * BOUGIE:
        return False, None
    w = c[-7:]
    cl = [b[4] for b in w]
    if not all(cl) or w[-1][0] - w[0][0] > 7 * BOUGIE:   # trou dans la série : on ne juge pas
        return False, None
    montees = sum(b >= a for a, b in zip(cl, cl[1:]))
    hausse = cl[-1] / cl[0]
    sauts = [b / a - 1 for a, b in zip(cl, cl[1:])]
    meche = statistics.mean((b[2] - max(b[1], b[4])) / b[4] for b in w)
    regul = statistics.pstdev(sauts)
    vol5 = statistics.mean(b[5] for b in w)
    age_h = (now - info["cree"]) / 3600 if info.get("cree") else None
    d = {"montees": montees, "hausse": round(hausse, 2), "saut": round(max(sauts) * 100), "meche": round(meche * 100, 1),
         "regul": round(regul * 100, 1), "vol5": round(vol5), "age_h": round(age_h, 1) if age_h is not None else None,
         "mc": round(info.get("mc") or 0), "liq": round(info.get("liq") or 0)}
    ok = (montees >= cfg["escg_montees"] and 1 + cfg["escg_hausse_min"] / 100 <= hausse <= cfg["escg_hausse_max"]
          and max(sauts) * 100 <= cfg["escg_saut_max"] and meche * 100 <= cfg["escg_meche_max"]
          and regul * 100 <= cfg["escg_regul_max"] and vol5 >= cfg["escg_vol5_min"]
          and (age_h is None or age_h <= cfg["escg_age_max_h"]) and (info.get("mc") or 0) <= cfg["escg_mc_max"]
          and (info.get("liq") or 0) >= cfg["escg_liq_min"])
    return ok, d

# 🪜 escalier « propre » (analyse du 19/12 sur 218 escaliers : 87 % atteignent +50 % sur les tokens jamais vus)
PROPRE = {"hausse": 1.3, "meche": 2, "regul": 5, "vol5": 3000, "age_h": 1}

def propre(det):
    return (det["hausse"] >= PROPRE["hausse"] and det["meche"] <= PROPRE["meche"] and det["regul"] <= PROPRE["regul"]
            and det["vol5"] >= PROPRE["vol5"] and det.get("age_h") is not None and det["age_h"] <= PROPRE["age_h"])

def passage(journal, now, cfg):
    """Appelé à chaque passage du robot (environ 1 fois par minute)."""
    if not cfg.get("escg_actif"):
        return
    d = lire()
    suivis = d.setdefault("suivis", {})
    signaux = [s for s in d.get("signaux", []) if now - s["t"] < GARDE_SIGNAL]
    deja = {s["addr"] for s in signaux if s.get("propre")}   # fini pour ces tokens ; les autres restent suivis (ils peuvent devenir « propres »)

    def signaler(a, s, info, det, rapide=False):
        pr = propre(det)
        if s.get("signale") and not pr:
            return
        signaux.append({"addr": a, "symbol": s["sym"], "t": now, "p": info["p"], "liq": info["liq"], "mc": info["mc"],
                        "url": info.get("url"), "src": s["src"], "vu": s["vu"], "rapide": rapide, "propre": pr, **det})
        s["signale"] = True
        if pr:
            deja.add(a)
        print(f"ESCALIER repéré{' (immédiat)' if rapide else ''}{' PROPRE' if pr else ''} {s['sym']} : ×{det['hausse']} en 30 min, {det['montees']} montées sur 6")
    cands = candidats(journal, now)
    for a, (sym, vu, src) in cands.items():
        if a not in suivis and a not in deja:
            suivis[a] = {"sym": sym, "vu": vu, "src": src, "serie": []}
    # on arrête de suivre les tokens trop vieux, morts ou déjà signalés
    for a in list(suivis):
        s = suivis[a]
        if now - s["vu"] > GARDE_SUIVI or a in deja or s.get("mort"):
            del suivis[a]
    actifs = sorted(suivis, key=lambda a: -suivis[a]["vu"])[:MAX_SUIVIS]
    rel = releve(actifs)
    a_voir = []
    for a in actifs:
        s, info = suivis[a], rel.get(a)
        if not info or not info["p"]:
            s["absent"] = s.get("absent", 0) + 1
            if s["absent"] >= 10:
                s["mort"] = True
            continue
        s["absent"] = 0
        s["serie"] = [x for x in s["serie"] if now - x[0] < 45 * 60] + [[round(now), info["p"], info["v5"]]]
        s["pmax"] = max(s.get("pmax", 0), info["p"])
        if info["liq"] < 1000 or info["p"] < 0.1 * s["pmax"]:   # caisse vide ou effondré : on arrête
            s["mort"] = True
            continue
        c = bougies(s["serie"], now)
        if s.get("hist") and now - s.get("hist_t", 0) < 15 * 60:
            c = fusion(s["hist"], c)
        ok, det = juger(c, info, now, cfg)
        if ok:
            signaler(a, s, info, det)
        elif (len(c) < 7 and not s.get("signale") and info.get("paire") and 1 + cfg["escg_hausse_min"] / 100 <= 1 + info["h1"] / 100 <= cfg["escg_hausse_max"] * 1.5
              and info["m5"] >= 0 and info["liq"] >= cfg["escg_liq_min"] and now - s.get("hist_t", 0) > 10 * 60):
            a_voir.append((info["h1"], a, info))   # ⚡ il monte déjà : on ira chercher son historique pour juger tout de suite
    # ⚡ démarrage immédiat : historique GeckoTerminal des plus prometteurs, puis jugement tout de suite
    for _, a, info in sorted(a_voir, key=lambda x: -x[0])[:GECKO_PAR_PASSAGE]:
        s = suivis[a]
        s["hist_t"] = now
        try:
            s["hist"] = historique(info["paire"])
        except Exception as e:
            print(f"escaliers GeckoTerminal {s['sym']} : {type(e).__name__}")
            continue
        ok, det = juger(fusion(s["hist"], bougies(s["serie"], now)), info, now, cfg)
        if ok:
            signaler(a, s, info, det, rapide=True)
        time.sleep(2)
    d.update(suivis={a: s for a, s in suivis.items() if a not in deja}, signaux=signaux[-500:], t=now,
             nb_suivis=len(actifs))
    ecrire(d)

def signaux_frais(now, age_max=180):
    """Escaliers repérés il y a moins de age_max secondes (pour les stratégies du Labo)."""
    return [s for s in lire().get("signaux", []) if now - s["t"] < age_max]
