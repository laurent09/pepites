#!/usr/bin/env python3
"""🌡️ Météo du marché (demande de Laurent du 21/12) : toutes les 5 minutes, une photo de TOUT le marché vu par le robot,
pas d'un seul token. Combien de nouveaux tokens sont lancés, combien montent, les acheteurs dominent-ils, est-ce que tout
le monde se jette sur le même nom ou le même mot (copies), et une note « chaud / froid » de 0 à 100.
Ne touche à rien d'autre : il lit ce que le scanner a déjà récupéré et écrit meteo.json."""
import json, os, re, statistics, time
import reglages

FICHIER = os.path.join(reglages.DIR, "meteo.json")
PP = os.path.join(reglages.DIR, "pumpportal.json")
PRECOCE = os.path.join(reglages.DIR, "precoce.json")
PAS, GARDE = 300, 3 * 86400
VIDES = {"coin", "token", "the", "solana", "official", "meme", "inu", "pump", "fun", "with", "this", "that"}

def _lire(f, d):
    try:
        with open(f) as x:
            return json.load(x)
    except (FileNotFoundError, ValueError):
        return d

def _ecrire(d):
    with open(FICHIER + ".tmp", "w") as f:
        json.dump(d, f, ensure_ascii=False)
    os.replace(FICHIER + ".tmp", FICHIER)

def _mots(s):
    return {m for m in re.findall(r"[a-z]{3,}", (s or "").lower()) if m not in VIDES}

def note(pt, histo):
    """Chaud / froid de 0 à 100 : part des tokens qui montent, part des acheteurs, activité par rapport aux dernières 24 h."""
    n = 50.0
    h = histo[-288:]   # comparé aux dernières 24 h : « plus chaud que d'habitude » ou « plus froid »
    mh = statistics.median([p["hausse_pct"] for p in h]) if len(h) >= 6 else 50
    ma = statistics.median([p["achat_pct"] for p in h]) if len(h) >= 6 else 60
    n += (pt["hausse_pct"] - mh) * 0.8
    n += (pt["achat_pct"] - ma) * 1.5
    vols = [p["vol_h1"] for p in histo[-288:] if p.get("vol_h1")]
    if vols and pt["vol_h1"]:
        n += max(-15, min(15, (pt["vol_h1"] / statistics.median(vols) - 1) * 20))
    lan = [p["lancements_1h"] for p in histo[-288:] if p.get("lancements_1h")]
    if lan and pt["lancements_1h"]:
        n += max(-10, min(10, (pt["lancements_1h"] / statistics.median(lan) - 1) * 20))
    n += max(-10, min(10, (pt["elan_pct"] - pt["chute_pct"]) * 0.5))
    return max(0, min(100, round(n)))

def passage(tous, now):
    d = _lire(FICHIER, {})
    pts = [p for p in d.get("points", []) if now - p["t"] < GARDE]
    if pts and now - pts[-1]["t"] < PAS - 20:
        return
    T = [t for t in tous or [] if t.get("price")]
    if not T:
        return
    jeunes = [t for t in T if (t.get("age_h") or 99) < 24]
    base = jeunes or T
    h1 = [t["h1p"] for t in base if t.get("h1p") is not None]
    b = sum(t.get("h1b") or 0 for t in base)
    s = sum(t.get("h1s") or 0 for t in base)
    m5 = [t["m5p"] for t in base if t.get("m5p") is not None]
    pp = _lire(PP, {})
    # noms copiés et mots à la mode : tokens vus depuis 1 h par le scanner et le radar
    vus = [v for v in _lire(PRECOCE, {}).get("vus", []) if now - v.get("t", 0) < 3600]
    noms = {}
    for x in [(t["symbol"], t["addr"]) for t in T] + [(v.get("symbol"), v.get("addr")) for v in vus]:
        if x[0]:
            noms.setdefault(x[0].strip().upper(), set()).add(x[1])
    copies = sorted(((k, len(v)) for k, v in noms.items() if len(v) >= 2), key=lambda x: -x[1])[:6]
    mots = {}
    for k in noms:
        for m in _mots(k):
            mots[m] = mots.get(m, 0) + 1
    for t in T:
        for m in _mots(t.get("name")):
            mots[m] = mots.get(m, 0) + 1
    pt = {"t": round(now), "n": len(T), "jeunes": len(jeunes),
          "hausse_pct": round(100 * sum(1 for x in h1 if x > 0) / len(h1), 1) if h1 else 50,
          "hausse_med": round(statistics.median(h1), 1) if h1 else 0,
          "achat_pct": round(100 * b / (b + s), 1) if b + s else 50,
          "elan_pct": round(100 * sum(1 for x in m5 if x >= 10) / len(m5), 1) if m5 else 0,
          "chute_pct": round(100 * sum(1 for x in m5 if x <= -20) / len(m5), 1) if m5 else 0,
          "vol_h1": round(sum(t.get("vh1") or 0 for t in base)),
          "lancements_1h": len(pp.get("nouveaux") or []), "migrations_3h": len(pp.get("migrations") or {}),
          "copies": copies, "mots": sorted(((m, n) for m, n in mots.items() if n >= 3), key=lambda x: -x[1])[:8],
          "meilleurs": [[t["symbol"], round(t["h1p"])] for t in sorted([t for t in base if t.get("h1p") is not None and t["h1p"] < 3000], key=lambda t: -t["h1p"])[:3]]}
    pt["note"] = note(pt, pts)
    pts.append(pt)
    _ecrire({"points": pts})

def resume(n=288):
    return _lire(FICHIER, {}).get("points", [])[-n:]
