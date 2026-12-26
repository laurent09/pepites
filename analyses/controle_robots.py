"""Contrôle horaire des robots (demande de Laurent du 26/12) : chaque robot achète-t-il et revend-il comme sa stratégie ?
Usage : python3 analyses/controle_robots.py lecture.json  → affiche OK ou la liste des écarts."""
import json, sys, time

EXACT = 1798284120   # 26/12 12h22 Paris : depuis, en simulation, le robot copie exactement (pas de refus) et vend au signal de sa stratégie

d = json.load(open(sys.argv[1]))
now = d["maintenant"]
H = lambda t: time.strftime("%d/%m %Hh%M", time.gmtime(t + 3600))
lab = {w["labo"]: w for w in d["classement"] if w.get("labo")}
par_nom = {w["nom"]: w for w in d["classement"] if w.get("labo")}
LB = d.get("labo") or {}
pb, info = [], []
for k, n in (("achat", 1), ("achat2", 2), ("achat3", 3), ("achat4", 4)):
    A = d.get(k) or {}
    e, P = A.get("etat") or {}, A.get("positions") or []
    if e.get("erreur"):
        pb.append(f"🤖{n} erreur : {e['erreur']}")
    if e.get("t") and now - e["t"] > 300:
        pb.append(f"🤖{n} ne tourne plus depuis {H(e['t'])}")
    w = None
    if n == 1:
        w = lab.get(LB.get("robot")) or par_nom.get(LB.get("robot_nom"))
        t0 = max(LB.get("robot_t") or 0, e.get("remise_t") or 0)
    else:
        w = lab.get(LB.get(f"robot{n}"))
        t0 = max(LB.get(f"robot{n}_t") or 0, e.get("remise_t") or 0)
    if not w:
        pb.append(f"🤖{n} : stratégie suivie introuvable"); continue
    fen = now - 3 * 3600   # 3 dernières heures, achats d'au moins 2 min (le temps que le robot passe)
    L = [l for l in w["lignes"] if l["t"] >= max(t0, fen) and now - l["t"] > 120]
    R = [p for p in P if p["t"] >= max(t0, fen) - 120]
    rs = {p["symbol"] for p in R}
    refus = {x.get("symbol"): x.get("msg", "") for x in e.get("decisions", []) if "pas acheté" in x.get("msg", "")}
    for l in L:
        if l["symbol"] not in rs:
            if l["symbol"] in refus and (l["t"] < EXACT or (d.get("robot_regl") or {}).get("achat_reel") and n == 1):   # refus d'une protection (avant la copie exacte, ou en vrai argent) : normal
                info.append(f"🤖{n} n'a pas acheté {l['symbol']} ({H(l['t'])}) : {refus[l['symbol']][-90:]}")
            else:
                pb.append(f"🤖{n} n'a pas acheté {l['symbol']} ({H(l['t'])}) que sa stratégie a acheté — AUCUNE raison notée")
    ls = {l["symbol"] for l in w["lignes"] if l["t"] >= t0 - 120}
    for p in R:
        if p["symbol"] not in ls:
            pb.append(f"🤖{n} a acheté {p['symbol']} ({H(p['t'])}) que sa stratégie n'a pas acheté")
    for p in P:   # 🤖 depuis la copie exacte : il ne doit revendre que sur signal de sa stratégie (ou rug)
        if p.get("signaux") and p["t"] >= max(t0, fen):
            for v in p.get("ventes") or []:
                if not (v["raison"].startswith("stratégie") or v["raison"] in ("rug probable", "manuel")):
                    pb.append(f"🤖{n} a vendu {p['symbol']} tout seul ({v['raison']}) au lieu d'attendre sa stratégie")
        elif p["t"] >= EXACT and p["t"] >= fen and not p.get("signaux"):
            pb.append(f"🤖{n} : {p['symbol']} acheté sans suivre les signaux de vente")
    for p in P:   # positions ouvertes trop longtemps ou revente oubliée
        strat_ouv = any(l["symbol"] == p["symbol"] and l.get("ouvert") for l in w["lignes"])   # « laisse courir » : la stratégie le garde aussi
        if p.get("ouverte") and now - p["t"] > 6 * 3600 and strat_ouv:
            info.append(f"🤖{n} garde {p['symbol']} depuis {H(p['t'])}, comme sa stratégie (laisse courir)")
        elif p.get("ouverte") and now - p["t"] > 6 * 3600:
            pb.append(f"🤖{n} garde {p['symbol']} ouvert depuis {H(p['t'])}")
    print(f"🤖{n} · {w['nom'].split('Labo · ')[-1]} · 3 h : stratégie {len(L)} achats, robot {len(R)}")
print(("OK" if not pb else "ÉCARTS :\n" + "\n".join(pb)) + ("\nRefus normaux (protections) :\n" + "\n".join(info) if info else ""))
