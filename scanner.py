#!/usr/bin/env python3
"""Scanner de jeunes tokens Solana via l'API publique DexScreener.
Cherche des profils proches de $TWO : profil DexScreener paye, reseaux sociaux,
acheteurs dominants, volume credible par rapport a la liquidite.
Chaque token examine recoit un verdict : "TOT (<100k)", "LANCE" ou None, avec les raisons.
Les seuils viennent des reglages (reglages.py). Ce n'est PAS un conseil d'achat : c'est un filtre.
Usage : scanner.py          -> les tokens qui passent
        scanner.py --tout   -> tous les tokens examines, avec les raisons des refus"""
import json, os, re, sys, time, urllib.parse, urllib.request
import reglages

API = "https://api.dexscreener.com"
GECKO = "https://api.geckoterminal.com/api/v2"
MOTS_VIDES = {"coin", "token", "official", "solana", "pump", "meme", "the", "this", "that", "with", "inu"}

def get(path):
    req = urllib.request.Request(API + path, headers={"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)

def gecko_tendance():
    """Tokens Solana « en tendance » sur la derniere heure selon GeckoTerminal (API publique gratuite), y compris
    les vieux tokens qui se reveillent. Renvoie [(adresse, nom, hausse_1h)] ; [] si le service ne repond pas."""
    req = urllib.request.Request(GECKO + "/networks/solana/trending_pools?duration=1h",
                                 headers={"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.load(r)
    except Exception:
        return []
    out = []
    for p in d.get("data") or []:
        a = p.get("attributes") or {}
        tid = ((((p.get("relationships") or {}).get("base_token") or {}).get("data") or {}).get("id") or "")
        if tid.startswith("solana_"):
            try:
                h1 = float((a.get("price_change_percentage") or {}).get("h1") or 0)
            except ValueError:
                h1 = 0
            out.append((tid[7:], (a.get("name") or "").split(" / ")[0], h1))
    return out

CACHE_NOUV = os.path.join(reglages.DIR, "source_test.json")

def gecko_pools(chemin):
    """Adresses des tokens d'une liste de pools GeckoTerminal ([] si le service ne repond pas)."""
    req = urllib.request.Request(GECKO + chemin, headers={"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            d = json.load(r)
    except Exception:
        return []
    out = []
    for p in d.get("data") or []:
        tid = ((((p.get("relationships") or {}).get("base_token") or {}).get("data") or {}).get("id") or "")
        if tid.startswith("solana_"):
            out.append(tid[7:])
    return out

LISTES_TEST = ("/networks/solana/trending_pools?duration=5m&page=1", "/networks/solana/trending_pools?duration=5m&page=2",
               "/networks/solana/trending_pools?duration=1h&page=2", "/networks/solana/trending_pools?duration=1h&page=3",
               "/networks/solana/trending_pools?duration=6h&page=1", "/networks/solana/trending_pools?duration=6h&page=2",
               "/networks/solana/dexes/pumpswap/pools?page=1&sort=h24_volume_usd_desc",
               "/networks/solana/dexes/pumpswap/pools?page=2&sort=h24_volume_usd_desc")

def source_test(c):
    """🆕 Nouvelle source (TEST) : plus de listes GeckoTerminal (tendances 5 min / 1 h / 6 h, tokens « diplômés »
    de pump.fun les plus échangés). UNE seule liste relue par passage, à tour de rôle (GeckoTerminal refuse
    les rafales d'appels) ; on garde chaque liste lue pendant 30 min."""
    try:
        with open(CACHE_NOUV) as f:
            d = json.load(f)
    except (FileNotFoundError, ValueError):
        d = {}
    listes = d.get("listes") or {}
    now = time.time()
    if now - d.get("t", 0) >= 50:   # au plus une liste par minute
        chemin = min(LISTES_TEST, key=lambda ch: (listes.get(ch) or {}).get("t", 0))
        res = gecko_pools(chemin)
        if res:
            listes[chemin] = {"t": now, "addrs": res}
        else:   # refuse : on la remet en fin de file
            listes.setdefault(chemin, {"addrs": []})["t"] = now
        try:
            with open(CACHE_NOUV + ".tmp", "w") as f:
                json.dump({"t": now, "listes": listes}, f)
            os.replace(CACHE_NOUV + ".tmp", CACHE_NOUV)
        except OSError:
            pass
    return {a for l in listes.values() if now - l.get("t", 0) < 30 * 60 for a in l.get("addrs") or []}

def note(t):
    """⭐ Note sur 100 : les tokens qui ont fait ×2 etaient petits, jeunes et pas encore partis trop haut
    (analyse de 50 alertes, 18/12). Les flops avaient deja explose quand on les voyait."""
    n, mc = 0, t.get("mc") or 0
    n += 25 if mc < 100e3 else 10 if mc < 250e3 else 0
    a = t.get("age_h") if t.get("age_h") is not None else 99
    n += 20 if a < 0.5 else 10 if a < 2 else 0
    h1 = t.get("h1p") or 0
    n += 20 if 15 <= h1 <= 100 else 8 if 0 < h1 <= 200 else 0
    h24 = t.get("h24p") or 0
    n += 20 if h24 <= 150 else 8 if h24 <= 400 else 0
    v = (t.get("vol") or 0) / mc if mc else 9
    n += 15 if v < 1.5 else 5 if v < 3 else 0
    return n

def mots(texte):
    return {m for m in re.findall(r"[a-z]{4,}", (texte or "").lower()) if m not in MOTS_VIDES}

def modes_du_moment(tendance, maxi=3):
    """La « mode du moment » : un mot (ex. looksmax) porte par un token en forte hausse ET par beaucoup de nouveaux
    tokens crees dans les dernieres 24 h (les copieurs suivent toujours la mode). Renvoie ({mot: nb_nouveaux}, paires)."""
    modes, paires, essais = {}, [], 0
    now = time.time() * 1000
    for _, nom, h1 in sorted(tendance, key=lambda x: -x[2]):
        if h1 < 20 or essais >= maxi:
            continue
        for mot in sorted(mots(nom), key=len, reverse=True)[:1]:
            if mot in modes:
                continue
            essais += 1
            try:
                res = get("/latest/dex/search?q=" + urllib.parse.quote(mot)).get("pairs") or []
            except Exception:
                continue
            res = [x for x in res if x.get("chainId") == "solana"]
            nouveaux = {x["baseToken"]["address"] for x in res
                        if mot in (x["baseToken"].get("name", "") + " " + x["baseToken"].get("symbol", "")).lower()
                        and now - (x.get("pairCreatedAt") or 0) < 24 * 3.6e6}
            if len(nouveaux) >= 5:
                modes[mot] = len(nouveaux)
                paires += res
            time.sleep(0.3)
    return modes, paires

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

def eval_reveil(t, c):
    """Vieux token qui repart d'un coup : gros volume sur la derniere heure par rapport a d'habitude, prix en hausse."""
    r = []
    if not c["reveil_actif"]: return ["catégorie désactivée"]
    if t["age_h"] < c["reveil_age_min_j"] * 24: r.append(f"trop jeune pour un réveil ({t['age_h'] / 24:.1f} j < {c['reveil_age_min_j']:g} j)")
    if not (c["reveil_mc_min"] <= t["mc"] <= c["reveil_mc_max"]): r.append(f"market cap {fmt_usd(t['mc'])} hors de {fmt_usd(c['reveil_mc_min'])}–{fmt_usd(c['reveil_mc_max'])}")
    if t["liq"] < c["reveil_liq_min"]: r.append(f"liquidité {fmt_usd(t['liq'])} < {fmt_usd(c['reveil_liq_min'])}")
    if t["vh1"] < c["reveil_vol1h_min"]: r.append(f"volume 1 h {fmt_usd(t['vh1'])} < {fmt_usd(c['reveil_vol1h_min'])}")
    normal = t["vol"] / 24 if t["vol"] else 0
    if normal and t["vh1"] < c["reveil_pic"] * normal: r.append(f"volume 1 h seulement x{t['vh1'] / normal:.1f} une heure normale (< x{c['reveil_pic']:g})")
    if (t["h1p"] or 0) < c["reveil_hausse_1h"]: r.append(f"hausse 1 h {t['h1p']} % < {c['reveil_hausse_1h']:g} %")
    if t["h1b"] <= t["h1s"]: r.append("plus de ventes que d'achats sur la dernière heure")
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
    modes, pairs = {}, []
    if c["reveil_actif"]:   # les tokens en tendance (GeckoTerminal) + ceux de la mode du moment
        tendance = gecko_tendance()
        addrs.update(a for a, _, _ in tendance)
        try:
            modes, pairs = modes_du_moment(tendance)
        except Exception:
            modes, pairs = {}, []
        # de la recherche « mode du moment », on ne garde que les vieux tokens (candidats au reveil),
        # pas les dizaines de copies creees aujourd'hui
        ilya = time.time() * 1000 - c["reveil_age_min_j"] * 86400 * 1000
        pairs = [p for p in pairs if (p.get("pairCreatedAt") or 9e15) <= ilya]
    test = {}   # adresse -> source en test ("nouv" ou "radar") : jamais publiees pendant le test
    deja = addrs | {p["baseToken"]["address"] for p in pairs if p.get("baseToken")}
    if c.get("nouv_actif"):
        try:
            for a in source_test(c) - deja:
                test[a] = "nouv"
        except Exception:
            pass
    if c.get("radar_actif"):
        try:
            import radar
            for a in radar.vivants(c):
                if a in deja or a in test:
                    continue
                if c.get("radar_publier"):
                    addrs.add(a)   # le radar alimente le vrai robot
                else:
                    test[a] = "radar"
        except Exception as e:
            print(f"radar : {type(e).__name__} {e}")
    addrs.update(test)
    addrs = list(addrs)
    for i in range(0, len(addrs), 30):
        pairs += get("/tokens/v1/solana/" + ",".join(addrs[i:i + 30]))
        time.sleep(0.3)
    best = {}
    for p in pairs:   # on garde la paire la plus liquide de chaque token
        if p.get("chainId", "solana") != "solana" or not (p.get("baseToken") or {}).get("address"):
            continue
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
            "vh1": (p.get("volume") or {}).get("h1") or 0,
            "m5p": (p.get("priceChange") or {}).get("m5"), "m5b": (tx.get("m5") or {}).get("buys", 0), "m5s": (tx.get("m5") or {}).get("sells", 0),
            "socials": [x.get("type") for x in info.get("socials", [])], "site": bool(info.get("websites")),
        }
        les_mots = mots(t["name"] + " " + t["symbol"])
        mode = max(((m, n) for m, n in modes.items() if m in les_mots or any(m in x for x in les_mots)),
                   key=lambda x: x[1], default=None)
        if mode:
            t["mode"] = {"mot": mode[0], "nouveaux": mode[1]}
        t["note"] = note(t)
        commun = eval_commun(t, c)
        refus = {"tôt": eval_tot(t, c), "lancé": eval_lance(t, c), "réveil": eval_reveil(t, c)}
        tags = {"tôt": "TOT (<100k)", "lancé": "LANCE", "réveil": "REVEIL"}
        ok = [k for k, r in refus.items() if not r]
        if not commun and ok:
            t["tag"], t["raisons"] = tags[ok[0]], []
        else:
            t["tag"] = None
            # on montre les raisons de la categorie la plus proche (celle qui a le moins de refus)
            proche = min(refus, key=lambda k: len(refus[k]))
            t["raisons"] = commun + refus[proche]
            t["proche"] = proche
            if not commun and c.get("precoce_actif") and not eval_lance(t, dict(
                    c, lance_mc_min=c["precoce_mc_min"], lance_vol_min=c["precoce_vol_min"], lance_tx_min=c["precoce_tx_min"],
                    lance_age_max_h=max(c["lance_age_max_h"], c["precoce_age_max_j"] * 24))):
                t["precoce"] = True   # aurait ete « lance » avec des seuils un peu plus bas (observation)
        if a in test and not t["tag"] and not t.get("precoce") and not commun and c.get("explo_actif"):
            # exploration (wallets test seulement) : jeunes tokens sans reseaux sociaux sur DexScreener, et le trou 100–200 k$
            ce = dict(c, tot_x_et_tg=False, tot_mc_max=max(c["tot_mc_max"], c["explo_mc_max"]))
            if not [r for r in eval_tot(t, ce) if r != "aucun réseau social"]:
                t["precoce"], t["explo"] = True, True
        if a in test and (t["tag"] or t.get("precoce")):
            # trouve SEULEMENT par une source en test : jamais publie pendant le test, achete par le ⏩ wallet test
            t["source_test"], t["src_test"], t["tag_test"] = True, test[a], t["tag"] or ("TOT exploration" if t.get("explo") else "LANCE précoce")
            t["tag"], t["precoce"] = None, True
            t["raisons"] = t["raisons"] or ["nouvelle source en test : pas publié"]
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

def original(t, journal, now, c):
    """Cherche le « vrai » token dont `t` serait une copie (meme nom, plus ancien, bien plus gros).
    Renvoie une phrase d'explication, ou None si ce n'est pas une copie."""
    sym = (t.get("symbol") or "").strip().lower()
    if not sym:
        return None
    for j in reversed(journal):   # 1) deja alerte recemment sous le meme nom
        if (j.get("symbol") or "").strip().lower() == sym and j["addr"] != t["addr"] \
                and now - j["t0"] <= c["copie_jours"] * 86400 and (j.get("mc0") or 0) >= t["mc"]:
            from datetime import datetime
            from zoneinfo import ZoneInfo
            h = datetime.fromtimestamp(j["t0"], ZoneInfo("Europe/Paris")).strftime("%d/%m à %H:%M")
            return f"copie de {j['symbol']} déjà alerté le {h} (le vrai valait {fmt_usd(j.get('mc0') or 0)})"
    try:   # 2) un token plus ancien et bien plus gros porte deja ce nom
        res = get("/latest/dex/search?q=" + urllib.parse.quote(sym)).get("pairs") or []
    except Exception:
        return None
    cree = t.get("cree") or (time.time() * 1000 - t["age_h"] * 3.6e6)
    for p in res:
        b = p.get("baseToken") or {}
        if p.get("chainId") != "solana" or b.get("address") == t["addr"] or (b.get("symbol") or "").strip().lower() != sym:
            continue
        mc = p.get("marketCap") or p.get("fdv") or 0
        if (p.get("pairCreatedAt") or 9e15) < cree - 3.6e6 and mc >= c["copie_ratio"] * max(t["mc"], 1) and mc >= 100000:
            return f"copie de {b.get('symbol')} (le vrai, plus ancien, vaut {fmt_usd(mc)})"
    return None
