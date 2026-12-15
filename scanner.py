#!/usr/bin/env python3
"""Scanner de jeunes tokens Solana via l'API publique DexScreener.
Cherche des profils proches de $TWO : profil DexScreener paye, reseaux sociaux,
acheteurs dominants, volume credible par rapport a la liquidite.
Chaque token examine recoit un verdict : "TOT (<100k)", "LANCE" ou None, avec les raisons.
Les seuils viennent des reglages (reglages.py). Ce n'est PAS un conseil d'achat : c'est un filtre.
Usage : scanner.py          -> les tokens qui passent
        scanner.py --tout   -> tous les tokens examines, avec les raisons des refus"""
import json, sys, time, urllib.request
import reglages

API = "https://api.dexscreener.com"

def get(path):
    req = urllib.request.Request(API + path, headers={"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def fmt_usd(v):
    return f"{v/1e6:.1f} M$" if v >= 1e6 else f"{v/1e3:.0f} k$"

def eval_tot(t, c):
    """Liste des raisons de refus pour la categorie « tot » (vide = accepte)."""
    r = []
    if not c["tot_actif"]: return ["catégorie désactivée"]
    if t["age_h"] > c["tot_age_max_h"]: r.append(f"trop vieux ({t['age_h']:.1f} h > {c['tot_age_max_h']:g} h)")
    if not (c["tot_mc_min"] <= t["mc"] <= c["tot_mc_max"]): r.append(f"market cap {fmt_usd(t['mc'])} hors de {fmt_usd(c['tot_mc_min'])}–{fmt_usd(c['tot_mc_max'])}")
    if t["liq"] < c["tot_liq_min"]: r.append(f"liquidité {fmt_usd(t['liq'])} < {fmt_usd(c['tot_liq_min'])}")
    if t["b"] + t["s"] < c["tot_tx_min"]: r.append(f"{t['b'] + t['s']} transactions < {c['tot_tx_min']:g}")
    if t["b"] < c["tot_ratio_achats"] * t["s"]: r.append(f"achats/ventes {t['b']}/{t['s']} trop faible")
    if t["h1b"] < t["h1s"]: r.append("plus de ventes que d'achats sur la dernière heure")
    if c["tot_hausse_1h"] and (t["h1p"] or 0) <= 0: r.append(f"prix pas en hausse sur 1 h ({t['h1p']} %)")
    if not t["socials"]: r.append("aucun réseau social")
    elif c["tot_x_et_tg"] and ("twitter" not in t["socials"] or not ("telegram" in t["socials"] or t["site"])):
        r.append("il manque X + (Telegram ou site)")
    return r

def eval_lance(t, c):
    """Liste des raisons de refus pour la categorie « lance » (vide = accepte)."""
    r = []
    if not c["lance_actif"]: return ["catégorie désactivée"]
    if t["age_h"] > c["lance_age_max_h"]: r.append(f"trop vieux ({t['age_h']:.1f} h > {c['lance_age_max_h']:g} h)")
    if not (c["lance_mc_min"] <= t["mc"] <= c["lance_mc_max"]): r.append(f"market cap {fmt_usd(t['mc'])} hors de {fmt_usd(c['lance_mc_min'])}–{fmt_usd(c['lance_mc_max'])}")
    if t["liq"] < c["lance_liq_min"]: r.append(f"liquidité {fmt_usd(t['liq'])} < {fmt_usd(c['lance_liq_min'])}")
    if t["vol"] < c["lance_vol_min"]: r.append(f"volume 24 h {fmt_usd(t['vol'])} < {fmt_usd(c['lance_vol_min'])}")
    if t["b"] + t["s"] < c["lance_tx_min"]: r.append(f"{t['b'] + t['s']} transactions < {c['lance_tx_min']:g}")
    if t["b"] < t["s"]: r.append(f"plus de ventes que d'achats ({t['b']}/{t['s']})")
    if t["h1b"] < t["h1s"]: r.append("plus de ventes que d'achats sur la dernière heure")
    if c["lance_hausse_1h"] and (t["h1p"] or 0) <= 0: r.append(f"prix pas en hausse sur 1 h ({t['h1p']} %)")
    return r

def eval_commun(t, c):
    r = []
    if t["liq"] and t["mc"] / t["liq"] > c["mc_liq_max"]: r.append(f"market cap / liquidité = {t['mc'] / t['liq']:.0f} (> {c['mc_liq_max']:g}) : facile à manipuler")
    if t["liq"] and t["vol"] / t["liq"] > c["vol_liq_max"]: r.append(f"volume / liquidité = {t['vol'] / t['liq']:.0f} (> {c['vol_liq_max']:g}) : faux volume probable")
    return r

def scan(cfg=None):
    """Examine les tokens qui viennent de payer un profil ou un boost DexScreener.
    Renvoie la liste de tous les tokens examines, chacun avec "tag" (ou None) et "raisons"."""
    c = cfg or reglages.lire()
    addrs = set()
    for ep in ("/token-profiles/latest/v1", "/token-boosts/latest/v1", "/token-boosts/top/v1"):
        for x in get(ep):
            if x.get("chainId") == "solana":
                addrs.add(x["tokenAddress"])
    pairs, addrs = [], list(addrs)
    for i in range(0, len(addrs), 30):
        pairs += get("/tokens/v1/solana/" + ",".join(addrs[i:i + 30]))
        time.sleep(0.3)
    best = {}
    for p in pairs:   # on garde la paire la plus liquide de chaque token
        a = p["baseToken"]["address"]
        if a not in best or ((p.get("liquidity") or {}).get("usd") or 0) > ((best[a].get("liquidity") or {}).get("usd") or 0):
            best[a] = p
    now = time.time() * 1000
    out = []
    for a, p in best.items():
        tx, info = p.get("txns") or {}, p.get("info") or {}
        t = {
            "addr": a, "symbol": p["baseToken"]["symbol"], "name": p["baseToken"].get("name", ""),
            "dex": p.get("dexId"), "url": p["url"],
            "liq": (p.get("liquidity") or {}).get("usd") or 0, "vol": (p.get("volume") or {}).get("h24") or 0,
            "mc": p.get("marketCap") or p.get("fdv") or 0, "price": float(p.get("priceUsd") or 0),
            "age_h": (now - (p.get("pairCreatedAt") or now)) / 3.6e6,
            "b": (tx.get("h24") or {}).get("buys", 0), "s": (tx.get("h24") or {}).get("sells", 0),
            "h1b": (tx.get("h1") or {}).get("buys", 0), "h1s": (tx.get("h1") or {}).get("sells", 0),
            "h1p": (p.get("priceChange") or {}).get("h1"), "h24p": (p.get("priceChange") or {}).get("h24"),
            "socials": [x.get("type") for x in info.get("socials", [])], "site": bool(info.get("websites")),
        }
        commun = eval_commun(t, c)
        rt, rl = eval_tot(t, c), eval_lance(t, c)
        if not commun and not rt:
            t["tag"], t["raisons"] = "TOT (<100k)", []
        elif not commun and not rl:
            t["tag"], t["raisons"] = "LANCE", []
        else:
            t["tag"] = None
            # on montre les raisons de la categorie la plus proche (celle qui a le moins de refus)
            proche = rt if len(rt) <= len(rl) else rl
            t["raisons"] = commun + proche
            t["proche"] = "tôt" if proche is rt else "lancé"
        out.append(t)
    out.sort(key=lambda t: (t["tag"] is None, len(t["raisons"]), -t["vol"]))
    return out

if __name__ == "__main__":
    rows = scan()
    retenus = [t for t in rows if t["tag"]]
    print(f"{len(rows)} tokens examines, {len(retenus)} passent les filtres\n")
    for t in (rows if "--tout" in sys.argv else retenus):
        print(f"[{t['tag'] or 'refuse'}] {t['symbol']}  age {t['age_h']:.1f}h  MC ${t['mc']:,.0f}  liq ${t['liq']:,.0f}  "
              f"vol24 ${t['vol']:,.0f}  B/S {t['b']}/{t['s']}  1h {t['h1p']}%  24h {t['h24p']}%\n    {t['url']}")
        for r in t["raisons"]:
            print("    - " + r)
