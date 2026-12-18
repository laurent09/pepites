#!/usr/bin/env python3
"""Guetteur longue duree (« tendance »), en TEST : une fois par heure (pepites-tendance.timer), il regarde le
graphique JOUR PAR JOUR des vieux tokens en vue et note ceux qui montent depuis plusieurs jours avec un
volume qui grossit — ce qu'on voit quand on « dezoome » (ex. AgenC : volume x20 et prix x3 en 3 semaines,
avant d'exploser). Il publie ses reperages sur Telegram en marron (marques « test ») et suit leur prix
pour savoir, au bilan, si ces reperages valent le coup. Il ne touche a rien d'autre.
Candidats : vieux tokens vus en tendance par le guetteur rapide (24 h) + tendance GeckoTerminal 6 h et 24 h.
Usage : tendance.py          un passage
        tendance.py --essai  un passage sans rien enregistrer ni publier"""
import html, json, os, statistics, sys, time, urllib.error, urllib.request
import reglages, scanner

FICHIER = os.path.join(reglages.DIR, "tendance.json")
VEILLE = os.path.join(reglages.DIR, "veille.json")
REPOS = 3 * 86400          # un token n'est note qu'une fois tous les 3 jours
RECHECK = 3 * 3600         # on ne re-telecharge pas l'historique d'un token vu il y a moins de 3 h
SUIVI = 7 * 86400          # suivi du prix pendant 7 jours apres le reperage
MAX_PAR_PASSAGE = 40
PAUSE_GECKO = 4            # secondes entre deux demandes (limite de GeckoTerminal, partagee avec les autres guetteurs)

def gecko(path):
    req = urllib.request.Request(scanner.GECKO + path, headers={"User-Agent": "pepites-scanner/1.0 (script perso)",
                                                                "Accept": "application/json"})
    for essai in range(3):
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            time.sleep(20 * (essai + 1))
    raise RuntimeError("GeckoTerminal : trop de demandes")

def tendances_gecko():
    out = set()
    for duree in ("6h", "24h"):
        try:
            d = gecko(f"/networks/solana/trending_pools?duration={duree}")
        except Exception:
            continue
        for p in d.get("data") or []:
            tid = ((((p.get("relationships") or {}).get("base_token") or {}).get("data") or {}).get("id") or "")
            if tid.startswith("solana_"):
                out.add(tid[7:])
        time.sleep(PAUSE_GECKO)
    return out

def meilleures_paires(addrs):
    best, addrs = {}, list(addrs)
    for i in range(0, len(addrs), 30):
        for p in scanner.get("/tokens/v1/solana/" + ",".join(addrs[i:i + 30])):
            a = (p.get("baseToken") or {}).get("address")
            if a in addrs and ((p.get("liquidity") or {}).get("usd") or 0) >= ((best.get(a) or {}).get("liquidity") or {}).get("usd", -1):
                best[a] = p
        time.sleep(0.3)
    return best

def juger(jours, c, prix_actuel):
    """jours = bougies journalieres [t, o, h, l, c, v] triees, la derniere = aujourd'hui (incomplete).
    Renvoie (ok, details)."""
    faits = jours[:-1]                     # jours termines
    if len(faits) < 14:
        return False, {"raison": "moins de 14 jours d'historique"}
    v3 = statistics.mean(b[5] for b in faits[-3:])
    base = statistics.median(b[5] for b in faits[-30:-3]) or 1
    creux = min(b[4] for b in faits[-13:-3])
    hier = faits[-1][4]
    hausse = (hier / creux - 1) * 100 if creux else 0
    montees = sum(1 for a, b in zip(faits[-4:-1], faits[-3:]) if b[4] > a[4])
    d = {"v3": round(v3), "base": round(base), "x_vol": round(v3 / base, 1), "hausse": round(hausse),
         "montees": montees, "closes": [b[4] for b in faits[-5:]] + [prix_actuel]}
    raisons = []
    if v3 < c["tendance_vol_min"]: raisons.append("volume trop faible")
    if v3 < c["tendance_vol_x"] * base: raisons.append("volume pas assez au-dessus de l'habitude")
    if hausse < c["tendance_hausse"]: raisons.append("pas assez de hausse sur 10 jours")
    if montees < 2: raisons.append("pas de montée régulière")
    if hausse > c["tendance_hausse_max"]: raisons.append(f"déjà monté de {hausse:.0f} % : trop tard")
    sauts = [(b[4] / a[4] - 1) * 100 for a, b in zip(faits[-6:-1], faits[-5:]) if a[4]]
    if sauts and max(sauts) > c["tendance_saut_max"]:
        raisons.append(f"a déjà fait +{max(sauts):.0f} % en un jour : l'explosion a déjà eu lieu")
    if hier and prix_actuel > 1.5 * hier: raisons.append("déjà en train d'exploser aujourd'hui (cas « réveil »)")
    d["raison"] = ", ".join(raisons)
    return not raisons, d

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

def annoncer(v):
    import bot
    if not (bot.TOKEN and bot.CHAT):
        return
    e = html.escape
    f = lambda x: f"{x:.6g}"
    import wallets
    if not wallets.detail():
        return wallets.noter(f"🟤 <a href=\"{e(v['url'] or '')}\">{e(v['symbol'] or '?')}</a> +{v['hausse']:.0f} % en 10 jours · vaut {scanner.fmt_usd(v['mc'])}", "reperage")
    try:
        bot.send(f"🟤🟤🟤 <b>TENDANCE</b> (test) — monte doucement depuis plusieurs jours\n💎 <b>{e(v['symbol'] or '?')}</b>\n\n"
                 f"📈 Prix <b>+{v['hausse']:.0f} %</b> depuis son point bas des 10 derniers jours\n"
                 f"🔊 Volume <b>{bot.xx(v['x_vol'])}</b> son habitude ces 3 derniers jours\n"
                 f"💰 Vaut <b>{scanner.fmt_usd(v['mc'])}</b> · existe depuis {v['age_j']:.0f} jours\n\n"
                 f"📊 <a href=\"{e(v['url'] or '')}\">DexScreener</a> · 🛡 <a href=\"https://rugcheck.xyz/tokens/{e(v['addr'])}\">Rugcheck</a>\n"
                 f"<code>{e(v['addr'])}</code>\n"
                 "<i>Test : sécurité pas vérifiée. On regarde s'il continue de monter.</i>")
    except Exception as ex:
        print(f"telegram : {type(ex).__name__}")

def passage(essai=False):
    c = reglages.lire()
    if not c.get("tendance_actif"):
        return print("guetteur longue durée désactivé dans Réglages")
    now = time.time()
    d = lire()
    vus, verifies = d.get("vus", []), d.get("verifies", {})
    try:
        with open(VEILLE) as f:
            liste = set((json.load(f).get("liste") or {}).keys())
    except (FileNotFoundError, ValueError):
        liste = set()
    candidats = liste | tendances_gecko() | {v["addr"] for v in vus if now - v["t"] < SUIVI}
    paires = meilleures_paires(candidats) if candidats else {}
    # suivi des reperages
    for v in vus:
        p = paires.get(v["addr"])
        if p and now - v["t"] < SUIVI and p.get("priceUsd"):
            px = float(p["priceUsd"])
            v["p_actuel"], v["pmax"] = px, max(v.get("pmax", px), px)
    recents = {v["addr"] for v in vus if now - v["t"] < REPOS}
    nouveaux, examines = [], 0
    for a, p in paires.items():
        age_j = (now * 1000 - (p.get("pairCreatedAt") or now * 1000)) / 86400000
        mc = p.get("marketCap") or p.get("fdv") or 0
        liq = (p.get("liquidity") or {}).get("usd") or 0
        if (a in recents or age_j < c["reveil_age_min_j"] or not (c["reveil_mc_min"] <= mc <= c["reveil_mc_max"])
                or liq < c["reveil_liq_min"] or now - verifies.get(a, 0) < RECHECK):
            continue
        if examines >= MAX_PAR_PASSAGE:
            break
        examines += 1
        verifies[a] = now
        try:
            jours = sorted(gecko(f"/networks/solana/pools/{p['pairAddress']}/ohlcv/day?limit=40&currency=usd")
                           ["data"]["attributes"]["ohlcv_list"])
        except Exception as ex:
            print(f"{p['baseToken'].get('symbol')} : historique illisible ({type(ex).__name__})")
            time.sleep(PAUSE_GECKO)
            continue
        time.sleep(PAUSE_GECKO)
        px = float(p.get("priceUsd") or 0)
        ok, det = juger(jours, c, px)
        if essai:
            print(f"  {'TENDANCE' if ok else 'non':8} {p['baseToken'].get('symbol')}: {det.get('raison') or ''} "
                  f"(vol x{det.get('x_vol')}, +{det.get('hausse')} %)")
        if ok:
            nouveaux.append(dict(det, addr=a, symbol=p["baseToken"].get("symbol"), t=now, p=px, pmax=px, mc=mc,
                                 liq=liq, age_j=round(age_j, 1), url=p.get("url")))
    verifies = {a: t for a, t in verifies.items() if now - t < 86400}
    if essai:
        return print(f"{len(candidats)} candidats, {examines} historiques examinés, {len(nouveaux)} en tendance")
    d.update(vus=[v for v in vus + nouveaux if now - v["t"] < 30 * 86400], verifies=verifies, dernier=now,
             candidats=len(candidats), examines=examines)
    ecrire(d)
    for v in nouveaux:
        print(f"TENDANCE (test) {v['symbol']} : volume x{v['x_vol']}, +{v['hausse']} % sur 10 jours")
        if c.get("tendance_telegram"):
            annoncer(v)
            time.sleep(1)

if __name__ == "__main__":
    passage("--essai" in sys.argv)
