#!/usr/bin/env python3
"""Guetteur de reveils rapides, en OBSERVATION : il ne publie rien.
Lance toutes les minutes (pepites-veille.timer). Il regarde les tokens qui bougent sur les 5 dernieres
minutes (GeckoTerminal « tendance 5 min » + vieux tokens deja vus aujourd'hui), et note dans veille.json
les vieux tokens qui repartent d'un coup. Ensuite il suit leur prix (+5, +15, +30, +60 min, plus haut)
et regarde si le robot principal les a publies, et a quelle heure. But : savoir combien de minutes on
gagnerait et si ces reperages valent le coup, AVANT de changer quoi que ce soit au robot.
Usage : veille.py            un passage
        veille.py --essai    un passage sans rien enregistrer, affiche ce qu'il voit"""
import json, os, sys, time, urllib.request
import reglages, scanner

FICHIER = os.path.join(reglages.DIR, "veille.json")
GARDE_LISTE = 24 * 3600      # on re-surveille un vieux token vu en tendance pendant 24 h
REPOS = 6 * 3600             # un meme token n'est note qu'une fois toutes les 6 h
SUIVI = 3 * 3600             # on suit le prix pendant 3 h apres le reperage
POINTS = (5, 15, 30, 60)     # minutes
GARDE_VUS = 7 * 86400

def gecko_5min():
    req = urllib.request.Request(scanner.GECKO + "/networks/solana/trending_pools?duration=5m",
                                 headers={"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.load(r)
    out = []
    for p in d.get("data") or []:
        tid = ((((p.get("relationships") or {}).get("base_token") or {}).get("data") or {}).get("id") or "")
        if tid.startswith("solana_"):
            out.append(tid[7:])
    return out

def marches(addrs):
    """Paire la plus liquide de chaque token (DexScreener, par paquets de 30)."""
    best = {}
    addrs = list(addrs)
    for i in range(0, len(addrs), 30):
        for p in scanner.get("/tokens/v1/solana/" + ",".join(addrs[i:i + 30])):
            a = (p.get("baseToken") or {}).get("address")
            if a not in addrs:
                continue
            if a not in best or ((p.get("liquidity") or {}).get("usd") or 0) > ((best[a].get("liquidity") or {}).get("usd") or 0):
                best[a] = p
        time.sleep(0.3)
    return best

def juger(p, c, now):
    """Renvoie la liste des refus (vide = reveil rapide)."""
    r = []
    age_j = (now * 1000 - (p.get("pairCreatedAt") or now * 1000)) / 86400000
    mc = p.get("marketCap") or p.get("fdv") or 0
    liq = (p.get("liquidity") or {}).get("usd") or 0
    vol, pc, tx = p.get("volume") or {}, p.get("priceChange") or {}, (p.get("txns") or {}).get("m5") or {}
    v5, v24, h5 = vol.get("m5") or 0, vol.get("h24") or 0, pc.get("m5") or 0
    if age_j < c["reveil_age_min_j"]: r.append("trop jeune")
    if not (c["reveil_mc_min"] <= mc <= c["reveil_mc_max"]): r.append("market cap hors limites")
    if liq < c["reveil_liq_min"]: r.append("liquidité trop faible")
    if v5 < c["veille_vol5m_min"]: r.append("volume 5 min trop faible")
    normal = v24 / 288 if v24 else 0
    if normal and v5 < c["veille_pic"] * normal: r.append("volume 5 min pas assez au-dessus de la normale")
    if h5 < c["veille_hausse_5m"]: r.append("hausse 5 min trop faible")
    if tx.get("buys", 0) <= tx.get("sells", 0): r.append("plus de ventes que d'achats sur 5 min")
    # garde-fous contre les donnees farfelues (ex. « MU » : +2 615 586 % en 5 min, liquidite > valeur du token)
    if h5 > 300: r.append("hausse 5 min impossible (donnée farfelue)")
    if mc and liq > mc: r.append("liquidité plus grosse que la valeur du token (donnée farfelue)")
    return r

RPC = os.environ.get("RPC_URL", "https://api.mainnet-beta.solana.com")

def autorites(addr):
    """Le createur peut-il encore creer des tokens (mint) ou geler les portefeuilles (freeze) ?
    Vrai pour les actions tokenisees (ex. « MRNA » = Moderna) : ce ne sont pas des memecoins."""
    req = urllib.request.Request(RPC, data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "getAccountInfo",
                                 "params": [addr, {"encoding": "jsonParsed"}]}).encode(),
                                 headers={"Content-Type": "application/json", "User-Agent": "pepites-scanner/1.0 (script perso)"})
    with urllib.request.urlopen(req, timeout=15) as r:
        info = ((((json.load(r).get("result") or {}).get("value") or {}).get("data") or {}).get("parsed") or {}).get("info") or {}
    return [n for n, k in (("mint", "mintAuthority"), ("freeze", "freezeAuthority")) if info.get(k)]

def bougies_15min(pool):
    """Bougies de 15 min des ~3 dernieres heures (GeckoTerminal), de la plus ancienne a la plus recente."""
    req = urllib.request.Request(scanner.GECKO + f"/networks/solana/pools/{pool}/ohlcv/minute?aggregate=15&limit=12&currency=usd",
                                 headers={"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        d = json.load(r)
    return sorted(((d.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or [])

def pre_escalier(p, c, now):
    """Premier tri, sans appel en plus : vieux token qui monte sur 1 h avec du volume."""
    age_j = (now * 1000 - (p.get("pairCreatedAt") or now * 1000)) / 86400000
    mc = p.get("marketCap") or p.get("fdv") or 0
    liq = (p.get("liquidity") or {}).get("usd") or 0
    pc, vol, tx = p.get("priceChange") or {}, p.get("volume") or {}, (p.get("txns") or {}).get("h1") or {}
    return (age_j >= c["reveil_age_min_j"] and c["reveil_mc_min"] <= mc <= c["reveil_mc_max"]
            and c["reveil_liq_min"] <= liq <= mc and 15 <= (pc.get("h1") or 0) <= 300
            and (vol.get("h1") or 0) >= c["esc_vol1h_min"] and tx.get("buys", 0) > tx.get("sells", 0))

def escalier(bougies, c):
    """Montee « en escalier » sur ~2 h : (ok, details). Bougies de 15 min, la derniere peut etre en cours."""
    cl = [b[4] for b in bougies if b[4]]
    if len(cl) < 9:
        return False, {"raison": "pas assez d'historique"}
    der = cl[-9:]
    base, prix = min(der[:5]), der[-1]
    x = prix / base if base else 0
    montees = sum(1 for a, b in zip(der, der[1:]) if b >= a)
    saut = max((b / a - 1) * 100 for a, b in zip(der, der[1:]) if a)
    d = {"x2h": round(x, 2), "montees": montees, "saut_max": round(saut)}
    if x < 1 + c["esc_hausse_2h"] / 100: d["raison"] = f"monté de {100 * (x - 1):.0f} % seulement sur 2 h"
    elif x > c["esc_x_max"]: d["raison"] = f"déjà x{x:.1f} sur 2 h : trop tard"
    elif montees < 5: d["raison"] = f"pas régulier ({montees} montées sur 8 quarts d'heure)"
    elif saut > 40: d["raison"] = f"un bond de +{saut:.0f} % d'un coup (cas du guetteur rapide)"
    elif prix < 0.9 * max(der): d["raison"] = "déjà en train de redescendre"
    return "raison" not in d, d

def lire():
    try:
        with open(FICHIER) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}

def ecrire(d):
    tmp = FICHIER + ".tmp"
    with open(tmp, "w") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(tmp, FICHIER)

def relier_robot(v, journal):
    """Le robot principal a-t-il publie ce token (a partir de 6 h avant le reperage) ?"""
    for j in sorted(journal, key=lambda j: j["t0"]):
        if j.get("addr") == v["addr"] and j["t0"] >= v["t"] - REPOS:
            v["robot"] = {"t0": j["t0"], "tag": j.get("tag"), "publie": bool(j.get("publie")),
                          "avance_min": round((j["t0"] - v["t"]) / 60, 1)}
            return

def passage(essai=False):
    c = reglages.lire()
    if not c.get("veille_actif"):
        return print("guetteur désactivé dans Réglages")
    now = time.time()
    d = lire()
    liste, vus = d.get("liste", {}), d.get("vus", [])
    d["erreur"] = None
    try:
        tendance = gecko_5min()
    except Exception as e:
        tendance, d["erreur"] = [], f"GeckoTerminal : {type(e).__name__}"
    a_suivre = [v["addr"] for v in vus if now - v["t"] < SUIVI]
    candidats = set(tendance) | set(liste) | set(a_suivre)
    try:
        m = marches(candidats) if candidats else {}
    except Exception as e:
        d["erreur"] = f"DexScreener : {type(e).__name__}"
        m = {}
    for a, p in m.items():   # garde en liste les vieux tokens vus en tendance
        age_j = (now * 1000 - (p.get("pairCreatedAt") or now * 1000)) / 86400000
        if a in tendance and age_j >= c["reveil_age_min_j"]:
            liste[a] = now
    liste = {a: t for a, t in liste.items() if now - t < GARDE_LISTE}
    recents = {v["addr"]: v["t"] for v in vus if now - v["t"] < REPOS}
    nouveaux = []
    for a, p in m.items():
        if a in recents or juger(p, c, now):
            continue
        vol, pc = p.get("volume") or {}, p.get("priceChange") or {}
        v = {"addr": a, "symbol": p["baseToken"].get("symbol"), "t": now, "p": float(p.get("priceUsd") or 0),
             "mc": p.get("marketCap") or p.get("fdv") or 0, "liq": (p.get("liquidity") or {}).get("usd") or 0,
             "v5": vol.get("m5"), "h5": pc.get("m5"), "h1": pc.get("h1"), "url": p.get("url"),
             "v24": vol.get("h24"),
             "age_j": round((now * 1000 - (p.get("pairCreatedAt") or now * 1000)) / 86400000, 1),
             "en_tendance": a in tendance, "pmax": float(p.get("priceUsd") or 0), "suivi": {}}
        nouveaux.append(v)
    if c.get("esc_actif"):   # montee en escalier : tri DexScreener, puis bougies GeckoTerminal (3 maximum par minute)
        cache = {k: t for k, t in d.get("esc_cache", {}).items() if now - t < 10 * 60}
        deja = {v["addr"] for v in nouveaux} | set(recents)
        tries = sorted((p for a, p in m.items() if a not in deja and a not in cache and pre_escalier(p, c, now)),
                       key=lambda p: -((p.get("priceChange") or {}).get("h1") or 0))[:3]
        for p in tries:
            a = p["baseToken"]["address"]
            cache[a] = now
            try:
                ok, det = escalier(bougies_15min(p["pairAddress"]), c)
            except Exception as e:
                print(f"escalier {p['baseToken'].get('symbol')} : {type(e).__name__}")
                continue
            time.sleep(1)
            if not ok:
                continue
            vol, pc = p.get("volume") or {}, p.get("priceChange") or {}
            nouveaux.append({"addr": a, "symbol": p["baseToken"].get("symbol"), "t": now, "genre": "escalier",
                             "p": float(p.get("priceUsd") or 0), "mc": p.get("marketCap") or p.get("fdv") or 0,
                             "liq": (p.get("liquidity") or {}).get("usd") or 0, "v1h": vol.get("h1"), "h1": pc.get("h1"),
                             "v5": vol.get("m5"), "h5": pc.get("m5"), "url": p.get("url"), "v24": vol.get("h24"),
                             "age_j": round((now * 1000 - (p.get("pairCreatedAt") or now * 1000)) / 86400000, 1),
                             "en_tendance": a in tendance, "pmax": float(p.get("priceUsd") or 0), "suivi": {}, **det})
        d["esc_cache"] = cache
    garder = []
    for v in nouveaux:   # pas de token dont le createur peut creer ou geler des tokens (actions tokenisees, arnaques)
        try:
            auto = autorites(v["addr"])
        except Exception as e:
            auto = []
            print(f"autorites {v['symbol']} : {type(e).__name__}")
        if auto:
            print(f"ecarte {v['symbol']} : {' + '.join(auto)} actif")
        else:
            garder.append(v)
    nouveaux = garder
    for v in vus:   # suivi du prix des reperages recents
        p = m.get(v["addr"])
        if not p or now - v["t"] >= SUIVI or not v.get("p"):
            continue
        prix = float(p.get("priceUsd") or 0)
        if prix:
            v["pmax"] = max(v.get("pmax") or 0, prix)
            v["p_actuel"] = prix
            for k in POINTS:
                if str(k) not in v["suivi"] and now - v["t"] >= k * 60:
                    v["suivi"][str(k)] = prix
    vus = [v for v in vus + nouveaux if now - v["t"] < GARDE_VUS]
    try:
        with open(os.path.join(reglages.DIR, "journal.json")) as f:
            journal = json.load(f)
        for v in vus:
            if "robot" not in v:
                relier_robot(v, journal)
    except (FileNotFoundError, ValueError):
        pass
    d.update({"liste": liste, "vus": vus, "dernier": now, "examines": len(m), "tendance": len(tendance)})
    if essai:
        print(f"{len(tendance)} en tendance 5 min, {len(liste)} vieux tokens surveillés, {len(m)} examinés")
        for a, p in m.items():
            r = juger(p, c, now)
            print(f"  {'REVEIL' if not r else 'non':6} {p['baseToken'].get('symbol')}: {', '.join(r)}")
        return
    ecrire(d)
    for v in nouveaux:
        if v.get("genre") == "escalier":
            print(f"ESCALIER (observation) {v['symbol']} x{v['x2h']} en 2 h, {v['montees']} montées sur 8")
            continue
        print(f"REVEIL RAPIDE (observation) {v['symbol']} +{v['h5']} % en 5 min, volume 5 min {v['v5']} $")
        if c.get("veille_telegram"):
            annoncer(v)

def annoncer(v):
    """Message Telegram du guetteur (violet), clairement marque comme un test."""
    import html
    import bot
    if not (bot.TOKEN and bot.CHAT):
        return
    e = html.escape
    normal = (v.get("v24") or 0) / 288
    fois = f" (volume ×{v['v5'] / normal:.0f} la normale)" if normal and v.get("v5") else ""
    import wallets
    if not wallets.detail():
        return wallets.noter(f"🟣 <a href=\"{e(v['url'] or '')}\">{e(v['symbol'] or '?')}</a> +{v['h5'] or 0:.0f} % en 5 min · vaut {scanner.fmt_usd(v['mc'])}", "reperage")
    try:
        bot.send(f"🟣🟣🟣 <b>GUETTEUR</b> (test) — vieux token qui part maintenant\n💎 <b>{e(v['symbol'] or '?')}</b>\n\n"
                 f"⚡ Prix <b>+{v['h5'] or 0:.0f} %</b> en 5 minutes{fois}\n"
                 f"📈 Sur 1 h : {bot.pc(v['h1'])}\n"
                 f"💰 Vaut <b>{scanner.fmt_usd(v['mc'])}</b> · existe depuis {v['age_j']:.0f} jours\n\n"
                 f"📊 <a href=\"{e(v['url'] or '')}\">DexScreener</a> · 🛡 <a href=\"https://rugcheck.xyz/tokens/{e(v['addr'])}\">Rugcheck</a>\n"
                 f"<code>{e(v['addr'])}</code>\n"
                 "<i>Test : sécurité pas vérifiée. On regarde s'il continue de monter.</i>")
    except Exception as ex:
        print(f"telegram : {type(ex).__name__}")

if __name__ == "__main__":
    passage("--essai" in sys.argv)
