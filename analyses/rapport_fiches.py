#!/usr/bin/env python3
"""📋 Rapport sur les fiches : pour chaque mesure connue AU MOMENT DE L'ACHAT, découpage en 5 groupes (quintiles)
et résultat de chaque groupe (gain moyen, % gagnants, % rug, pic médian). Validation : même calcul sur les 2 moitiés de la période.
Usage : python3 rapport_fiches.py fiches.json [règle]"""
import json, statistics as st, sys

AVANT = ["note", "mc", "caisse", "age_min", "vol_1h_vu", "achats_1h", "ventes_1h", "ratio_achats", "hausse_1h_vu", "reseaux",
         "top10", "plus_gros", "createur", "inities", "detenteurs", "score_rugcheck", "entree_vs_vu", "heure", "vol_5min_avant"]
F = json.load(open(sys.argv[1]))
R = sys.argv[2] if len(sys.argv) > 2 else "r_x1_5_stop20_5min"
F.sort(key=lambda f: f["vu"])
mi = F[len(F) // 2]["vu"]

def bilan(L):
    if not L:
        return "—"
    g = [f[R] for f in L]
    return (f"n={len(L):4d} gain {100 * st.mean(g):+6.1f}% gagn {100 * sum(x > 0 for x in g) / len(g):3.0f}% "
            f"rug {100 * sum(f['rug'] for f in L) / len(L):3.0f}% pic×{st.median(f['pic_x'] for f in L):.2f}")

print(f"Règle : {R} · {len(F)} tokens · tous : {bilan(F)}")
for s in sorted({f['source'] for f in F}, key=str):
    print(f"  source {s}: {bilan([f for f in F if f['source'] == s])}")
for k in AVANT:
    V = [f for f in F if isinstance(f.get(k), (int, float)) and not isinstance(f.get(k), bool)]
    if len(V) < 50:
        continue
    vs = sorted(f[k] for f in V)
    bornes = [vs[int(len(vs) * q / 5)] for q in range(1, 5)]
    print(f"\n{k} (bornes {', '.join(f'{b:g}' for b in bornes)})")
    for q in range(5):
        lo = bornes[q - 1] if q else -float("inf")
        hi = bornes[q] if q < 4 else float("inf")
        G = [f for f in V if lo <= f[k] < hi] if q < 4 else [f for f in V if f[k] >= lo]
        A, B = [f for f in G if f["vu"] < mi], [f for f in G if f["vu"] >= mi]
        ga = 100 * st.mean(f[R] for f in A) if A else 0
        gb = 100 * st.mean(f[R] for f in B) if B else 0
        print(f"  Q{q + 1} {bilan(G)} | moitiés {ga:+.1f} / {gb:+.1f}{'  ✅' if ga > 0 and gb > 0 else ''}")
