#!/usr/bin/env python3
"""🔬 Fiche complète d'un token, à partir de ses bougies 1 minute [t, ouverture, haut, bas, clôture, volume $]
et de ce que le robot savait au moment où il l'a vu (source, note, caisse, sécurité…).

Tout est mesuré depuis le moment où le robot aurait pu acheter (1re bougie au moins 1 min après qu'il l'a vu).
Usage : python3 fiche_token.py univers.json dossier_bougies/ sortie.json
"""
import json, math, os, statistics as st, sys, time

FRAIS = 0.025   # par côté : échange + glissement + réseau

def _pente(ys):
    """Pente d'une droite ajustée (moindres carrés), et qualité de l'ajustement (R², 1 = parfaitement régulier)."""
    n = len(ys)
    if n < 3:
        return 0.0, 0.0
    xs = range(n)
    mx, my = (n - 1) / 2, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    a = sxy / sxx if sxx else 0.0
    sst = sum((y - my) ** 2 for y in ys)
    sse = sum((y - (my + a * (x - mx))) ** 2 for x, y in zip(xs, ys))
    return a, (1 - sse / sst) if sst else 0.0

def _heure_paris(t):
    return time.gmtime(t + 3600)   # Paris = UTC+1 en hiver

def fiche(u, bougies):
    """Toutes les mesures possibles d'un token. Renvoie None si trop peu de données."""
    t_vu = u["t"]
    c = [b for b in bougies if b[0] >= int(t_vu // 60) * 60 + 60]
    avant = [b for b in bougies if b[0] < int(t_vu // 60) * 60 + 60]
    if len(c) < 3 or not c[0][1]:
        return None
    e = c[0][1]                                  # prix d'entrée (ouverture de la 1re bougie achetable)
    t0 = c[0][0]
    clo = [b[4] / e for b in c]
    hau = [b[2] / e for b in c]
    bas = [b[3] / e for b in c]
    vol = [b[5] or 0 for b in c]
    minute = lambda i: round((c[i][0] - t0) / 60)

    # 🟥 rug : saut impossible en 1 min (prix absurde quand la caisse est vidée) ou chute de plus de 80 % en 1 bougie
    rug_min = None
    prev = 1.0
    for i, x in enumerate(clo):
        if x > 3 * prev or (i and x < 0.2 * clo[i - 1]):
            rug_min = minute(i)
            break
        prev = x
    fin = len(clo) if rug_min is None else next(i for i in range(len(c)) if minute(i) >= rug_min)
    fin = max(fin, 1)
    cv = clo[:fin]
    hv = [min(h, 3 * max(cv)) for h in hau[:fin]]  # mèches hautes bornées (les mèches absurdes ne comptent pas)

    i_pic = max(range(len(cv)), key=lambda i: cv[i])
    i_creux = min(range(len(cv)), key=lambda i: cv[i])
    pic, creux = cv[i_pic], cv[i_creux]
    creux_avant_pic = min(cv[:i_pic + 1])
    apres_pic = cv[i_pic:]
    chute_apres_pic = min(apres_pic) / pic if pic else 0

    def x_a(m):   # prix (×) à la minute m
        ok = [x for i, x in enumerate(cv) if minute(i) <= m]
        return round(ok[-1], 3) if ok else None

    def premier(seuil, haut=True):   # 1re minute où le prix touche ce multiple
        for i, x in enumerate(cv):
            if (x >= seuil) if haut else (x <= seuil):
                return minute(i)
        return None

    # 🪜 escalier : montée régulière (pente positive, R² élevé), petites marches, peu de mèches
    n_esc = min(len(cv), 30)
    pente, r2 = _pente([math.log(max(x, 1e-12)) for x in cv[:n_esc]])
    marches = [cv[i] / cv[i - 1] - 1 for i in range(1, n_esc)]
    hausses = sum(1 for m in marches if m > 0)
    meches = [(b[2] - max(b[1], b[4])) / b[4] for b in c[:n_esc] if b[4]]
    meches_bas = [(min(b[1], b[4]) - b[3]) / b[4] for b in c[:n_esc] if b[4]]

    # 📈 vagues : nombre de montées de +20 % suivies d'une baisse de −15 %
    vagues, ref, monte = 0, cv[0], True
    for x in cv:
        if monte and x >= ref * 1.2:
            vagues, ref, monte = vagues + 1, x, False
        elif not monte and x <= ref * 0.85:
            ref, monte = x, True
        elif monte:
            ref = min(ref, x)
        else:
            ref = max(ref, x)

    # 📊 volume
    v5, v15, v60 = sum(vol[:5]), sum(vol[:15]), sum(vol[:60])
    v_avant = sum(b[5] or 0 for b in avant[-5:])
    i_vpic = max(range(len(vol)), key=lambda i: vol[i])
    rend = [cv[i] / cv[i - 1] - 1 for i in range(1, len(cv))]
    volat = st.pstdev(rend[:15]) if len(rend) >= 3 else 0

    def regle(tp, stop, tmax):   # gain net (frais compris) en revendant à la clôture de chaque minute
        for i, x in enumerate(clo):
            if rug_min is not None and minute(i) >= rug_min:
                return -1.0
            if minute(i) >= tmax or (stop and x <= stop) or (tp and x >= tp):
                return round(min(x, 20) * (1 - FRAIS) ** 2 - 1, 4)
        return round(min(clo[-1], 20) * (1 - FRAIS) ** 2 - 1, 4)

    s = u.get("signes") or {}
    inf = u.get("infos") or {}
    h = _heure_paris(t_vu)
    f = {
        # 🪪 identité et contexte
        "addr": u["addr"], "symbole": u.get("sym"), "source": u.get("src"), "tag": u.get("tag"), "publie": u.get("publie"),
        "vu": t_vu, "heure": h.tm_hour, "jour_semaine": h.tm_wday, "note": u.get("note"),
        "mc": u.get("mc"), "caisse": u.get("liq"), "age_min": round((s.get("age_h") or u.get("age_h") or 0) * 60, 1),
        "vol_1h_vu": s.get("vh1") or s.get("vol"), "achats_1h": s.get("h1b") or s.get("b"), "ventes_1h": s.get("h1s") or s.get("s"),
        "ratio_achats": round((s.get("h1b") or s.get("b") or 0) / max((s.get("h1s") or s.get("s") or 0), 1), 2),
        "hausse_1h_vu": s.get("h1p"), "reseaux": len(s.get("socials") or []), "site": s.get("site"),
        "top10": inf.get("top10"), "plus_gros": inf.get("max1"), "createur": inf.get("createur"), "inities": inf.get("inities"),
        "detenteurs": inf.get("detenteurs"), "lp_verrou": inf.get("lp_verrou"), "score_rugcheck": inf.get("score"), "pumpfun": inf.get("pumpfun"),
        "bloque": bool(u.get("bloque")),
        # 💲 entrée
        "entree_vs_vu": round(e / u["p"], 3) if u.get("p") else None,   # >1 = le prix avait déjà monté entre « vu » et l'achat
        "minutes_suivies": minute(len(c) - 1),
        # 🏔 le pic
        "pic_x": round(pic, 3), "pic_min": minute(i_pic), "meche_haute_max": round(max(hv), 3),
        "creux_x": round(creux, 3), "creux_min": minute(i_creux), "creux_avant_pic": round(creux_avant_pic, 3),
        "chute_apres_pic": round(chute_apres_pic, 3), "final_x": round(cv[-1], 3),
        "x_1": x_a(1), "x_3": x_a(3), "x_5": x_a(5), "x_10": x_a(10), "x_15": x_a(15), "x_30": x_a(30), "x_60": x_a(60), "x_120": x_a(120), "x_180": x_a(180),
        "min_x1_1": premier(1.1), "min_x1_2": premier(1.2), "min_x1_3": premier(1.3), "min_x1_5": premier(1.5), "min_x2": premier(2), "min_x3": premier(3),
        "min_moins_10": premier(0.9, False), "min_moins_20": premier(0.8, False), "min_moins_50": premier(0.5, False),
        # 🟥 rug
        "rug": rug_min is not None, "rug_min": rug_min,
        # 🪜 forme de la montée
        "pente_30min": round(pente, 4), "regularite_r2": round(r2, 3), "part_bougies_vertes": round(hausses / max(len(marches), 1), 2),
        "marche_moy": round(st.mean(marches), 4) if marches else 0, "marche_ecart": round(st.pstdev(marches), 4) if len(marches) > 1 else 0,
        "meche_haute_moy": round(st.mean(meches), 4) if meches else 0, "meche_basse_moy": round(st.mean(meches_bas), 4) if meches_bas else 0,
        "escalier": bool(pente > 0 and r2 > 0.8 and hausses / max(len(marches), 1) > 0.6),
        "vagues": vagues, "volatilite_15min": round(volat, 4),
        # 📊 volume
        "vol_5min": round(v5), "vol_15min": round(v15), "vol_60min": round(v60), "vol_5min_avant": round(v_avant),
        "acceleration_vol": round(v5 / v_avant, 2) if v_avant else None, "vol_pic_min": minute(i_vpic),
        "vol_pic_avant_prix_pic": i_vpic <= i_pic,
        # 💰 résultat de quelques règles de revente (frais compris)
        "r_x1_5_stop20_5min": regle(1.5, 0.8, 5), "r_sans_obj_stop10_5min": regle(0, 0.9, 5), "r_x1_2_stop20_5min": regle(1.2, 0.8, 5),
        "r_x2_stop20_15min": regle(2, 0.8, 15), "r_x1_5_stop20_3min": regle(1.5, 0.8, 3), "r_x1_6_stop20_180min": regle(1.6, 0.8, 180), "vol_sur_caisse_5min": round(v5 / u["liq"], 2) if u.get("liq") else None,
    }
    return f

if __name__ == "__main__":
    U = json.load(open(sys.argv[1]))
    d = sys.argv[2]
    out = []
    for a, u in U.items():
        p = os.path.join(d, f"{a}.json")
        if not os.path.exists(p):
            continue
        try:
            f = fiche(u, json.load(open(p)))
        except Exception as ex:
            print(a, type(ex).__name__, ex)
            continue
        if f:
            out.append(f)
    json.dump(out, open(sys.argv[3], "w"), ensure_ascii=False)
    print(len(out), "fiches")
