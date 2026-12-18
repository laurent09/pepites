#!/usr/bin/env python3
"""📡 Radar : deuxieme robot, en parallele du premier. Lance toutes les minutes (pepites-radar.timer).
Il note CHAQUE token qui sort de pump.fun (ou d'une autre plateforme de lancement) : environ 1 par minute,
1 500 par jour, alors que le robot principal ne voyait que ~100 tokens (pubs DexScreener + tendances).
Il les garde 24 h, retire les morts, et ecrit dans radar.json la liste des vivants.
Le robot principal (scanner.py) examine ensuite tous ces vivants a chaque passage.
Usage : radar.py            un passage
        radar.py --essai    un passage qui affiche ce qu'il voit"""
import json, os, sys, time, urllib.request
import reglages, scanner

FICHIER = os.path.join(reglages.DIR, "radar.json")
GARDE = 24 * 3600            # on suit un token sorti de pump.fun pendant 24 h
VERIF_TOUTES = 5 * 60        # chaque token est revérifié sur DexScreener toutes les 5 min
LANCEMENT = {"pump-fun"}     # pools de la phase de lancement (des dizaines par minute, presque tous morts) : ignores

def lire():
    try:
        with open(FICHIER) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}

def ecrire(d):
    with open(FICHIER + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(FICHIER + ".tmp", FICHIER)

def nouveaux_pools(pages):
    """Les pools crees ces dernieres minutes sur Solana (GeckoTerminal), hors phase de lancement pump.fun."""
    out, erreurs = {}, 0
    for page in range(1, pages + 1):
        req = urllib.request.Request(scanner.GECKO + f"/networks/solana/new_pools?page={page}",
                                     headers={"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                data = json.load(r).get("data") or []
        except Exception:
            erreurs += 1
            break
        for p in data:
            rel = p.get("relationships") or {}
            dex = ((rel.get("dex") or {}).get("data") or {}).get("id") or ""
            tid = ((rel.get("base_token") or {}).get("data") or {}).get("id") or ""
            if dex in LANCEMENT or not tid.startswith("solana_"):
                continue
            a = tid[7:]
            if a.endswith("11111111111111111111111111112") or a.startswith("EPjFW"):   # SOL / USDC en base : pas un memecoin
                continue
            out.setdefault(a, dex)
        time.sleep(2.5)   # rester sous la limite de GeckoTerminal (30 appels/min, partages avec les autres robots)
    return out, erreurs

def passage(essai=False):
    c = reglages.lire()
    if not c.get("radar_actif"):
        return print("radar désactivé dans Réglages")
    now = time.time()
    d = lire()
    suivis = {a: v for a, v in (d.get("suivis") or {}).items() if now - v["t"] < GARDE}
    pp_vivant, pp_migr = False, []
    if c.get("radar_pumpportal"):
        try:
            import pumpportal
            pp_vivant, pp_migr = pumpportal.migrations_recentes()
        except Exception as e:
            print(f"pumpportal : {type(e).__name__}")
    # si PumpPortal envoie les sorties de pump.fun en direct, une seule page GeckoTerminal suffit (autres plateformes)
    trouves, erreurs = nouveaux_pools(1 if pp_vivant else c["radar_pages"])
    for a in pp_migr:
        trouves.setdefault(a, "pumpswap (PumpPortal)")
    ajoutes = 0
    for a, dex in trouves.items():
        if a not in suivis:
            suivis[a] = {"t": now, "dex": dex, "verifie": 0}
            ajoutes += 1
    # verification DexScreener : les nouveaux + ceux pas verifies depuis 5 min (30 adresses par appel)
    a_verifier = [a for a, v in suivis.items() if now - v.get("verifie", 0) >= VERIF_TOUTES]
    a_verifier = sorted(a_verifier, key=lambda a: suivis[a].get("verifie", 0))[:c["radar_verif_max"]]
    morts = 0
    for i in range(0, len(a_verifier), 30):
        lot = a_verifier[i:i + 30]
        try:
            pairs = scanner.get("/tokens/v1/solana/" + ",".join(lot))
        except Exception:
            break
        best = {}
        for p in pairs:
            b = (p.get("baseToken") or {}).get("address")
            if b in lot and ((p.get("liquidity") or {}).get("usd") or 0) >= ((best.get(b) or {}).get("liquidity") or {}).get("usd", -1):
                best[b] = p
        for a in lot:
            v = suivis[a]
            v["verifie"] = now
            p = best.get(a)
            mc = (p.get("marketCap") or p.get("fdv") or 0) if p else 0
            liq = ((p.get("liquidity") or {}).get("usd") or 0) if p else 0
            v.update(mc=mc, liq=liq, sym=(p or {}).get("baseToken", {}).get("symbol"))
            # vivant = assez d'argent dedans, et pas un gros token deja installe (nouveau pool d'un vieux token)
            v["vivant"] = c["radar_mc_min"] <= mc <= c["lance_mc_max"] and liq >= c["radar_liq_min"]
            if not v["vivant"] and now - v["t"] > 30 * 60:   # mort depuis plus de 30 min : on oublie
                v["oublie"] = True
                morts += 1
        time.sleep(0.3)
    suivis = {a: v for a, v in suivis.items() if not v.get("oublie")}
    vivants = sorted((a for a, v in suivis.items() if v.get("vivant")), key=lambda a: -suivis[a].get("mc", 0))
    stats = {"t": now, "trouves": len(trouves), "ajoutes": ajoutes, "suivis": len(suivis), "vivants": len(vivants),
             "verifies": len(a_verifier), "oublies": morts, "erreur_gecko": erreurs, "pumpportal": pp_vivant}
    hist = (d.get("historique") or [])[-1439:] + [stats]
    jour = [h for h in hist if now - h["t"] < 86400]
    stats["ajoutes_24h"] = sum(h["ajoutes"] for h in jour)
    if essai:
        print(json.dumps(stats, ensure_ascii=False))
        for a in vivants[:15]:
            v = suivis[a]
            print(f"  {v.get('sym') or '?':12} {v['dex']:18} mc {v.get('mc', 0) / 1e3:7.0f} k$  liq {v.get('liq', 0) / 1e3:6.0f} k$  vu il y a {(now - v['t']) / 60:.0f} min")
        return
    ecrire({"suivis": suivis, "vivants": vivants, "dernier": stats, "historique": hist})
    print(f"radar : {len(trouves)} sortis de lancement vus, {ajoutes} nouveaux, {len(suivis)} suivis, {len(vivants)} vivants, {morts} oubliés")

def vivants(c=None):
    """Pour le robot principal : adresses des tokens vivants reperes par le radar (plus recents d'abord limites)."""
    d = lire()
    if not d or time.time() - (d.get("dernier") or {}).get("t", 0) > 15 * 60:   # radar arrete : on ne s'en sert pas
        return []
    c = c or reglages.lire()
    return (d.get("vivants") or [])[:c["radar_max_scan"]]

if __name__ == "__main__":
    passage("--essai" in sys.argv)
