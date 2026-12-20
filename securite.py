"""Controle de securite d'un token Solana via l'API publique de rugcheck.xyz.
verifier(adresse) renvoie {"ok": bool|None, "bloque": [...], "alertes": [...], "infos": {...}}.
ok=None : rugcheck n'a pas repondu (le token n'est ni bloque ni valide)."""
import json, urllib.request

def _report(addr):
    req = urllib.request.Request(f"https://api.rugcheck.xyz/v1/tokens/{addr}/report",
                                 headers={"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)

def verifier(addr, cfg=None):
    import reglages
    c = cfg or reglages.lire()
    try:
        r = _report(addr)
    except Exception as e:
        if c["sec_bloquer_si_indispo"]:
            return {"ok": False, "bloque": [f"rugcheck indisponible ({type(e).__name__})"], "alertes": [], "infos": {}}
        return {"ok": None, "bloque": [], "alertes": [f"rugcheck indisponible ({type(e).__name__})"], "infos": {}}
    if not r.get("totalHolders") and not r.get("topHolders"):
        # Rugcheck n'a pas encore analyse ce token (rapport vide, faux « Low Liquidity ») : on re-verifie au passage suivant
        return {"ok": None, "pas_pret": True, "bloque": [], "alertes": ["Rugcheck n'a pas encore analysé ce token"], "infos": {}}
    tok = r.get("token") or {}
    supply = tok.get("supply") or 0
    known = r.get("knownAccounts") or {}
    # Detenteurs hors reserves de liquidite (AMM) et coffres (LOCKER)
    gens = [h for h in (r.get("topHolders") or [])
            if (known.get(h.get("owner")) or known.get(h.get("address")) or {}).get("type") not in ("AMM", "LOCKER")]
    top10 = sum(h.get("pct", 0) for h in gens[:10])
    max1 = max((h.get("pct", 0) for h in gens), default=0)
    createur = 100 * (r.get("creatorBalance") or 0) / supply if supply else 0
    inities = 100 * sum(n.get("currentHolding", 0) for n in (r.get("insiderNetworks") or [])) / supply if supply else 0
    lp = None
    mk = r.get("markets") or []
    if mk:
        lp = max((m.get("lp") or {}).get("lpLockedPct") or 0 for m in mk)
    infos = {"top10": round(top10, 1), "max1": round(max1, 1), "createur": round(createur, 1),
             "inities": round(inities, 1), "detenteurs": r.get("totalHolders"), "lp_verrou": None if lp is None else round(lp),
             "score": r.get("score_normalised"), "reseaux": len(r.get("insiderNetworks") or []),
             "inities_vus": r.get("graphInsidersDetected"),
             # lancé sur pump.fun ? (les faux UGOS / PUMPTRACK / INSTAR du 19/12 avaient été créés ailleurs, puis vidés)
             "pumpfun": ((r.get("launchpad") or {}).get("platform") == "pump_fun") or str(addr).endswith("pump")}

    bloque, alertes = [], []
    if r.get("rugged"): bloque.append("déjà signalé comme arnaque (rugged)")
    if tok.get("mintAuthority"): bloque.append("le dev peut créer de nouveaux tokens (mint actif)")
    if tok.get("freezeAuthority"): bloque.append("le dev peut geler les portefeuilles (freeze actif)")
    if top10 > c["sec_top10_max"]: bloque.append(f"top 10 détenteurs = {top10:.0f} % (> {c['sec_top10_max']:g} %)")
    if max1 > c["sec_max1"]: bloque.append(f"un seul portefeuille détient {max1:.0f} % (> {c['sec_max1']:g} %)")
    if createur > c["sec_createur_max"]: bloque.append(f"le créateur détient encore {createur:.0f} % (> {c['sec_createur_max']:g} %)")
    for k in r.get("risks") or []:
        if k.get("level") == "danger":
            bloque.append(k.get("name", "risque grave"))
        elif k.get("level") == "warn":
            alertes.append(k.get("name", "risque"))
    if inities >= c["sec_inities_alerte"]: alertes.append(f"réseaux d'initiés : {inities:.0f} % de l'offre")
    if 5 < createur <= c["sec_createur_max"]: alertes.append(f"créateur : {createur:.0f} %")
    return {"ok": not bloque, "bloque": bloque, "alertes": alertes, "infos": infos}

def verifier_secours(t, cfg=None):
    """Plan B quand Rugcheck n'a pas encore analyse le token : controles essentiels via GeckoTerminal.
    - le createur peut-il creer ou geler des tokens ?
    - part des 10 plus gros detenteurs, moins la reserve de liquidite (estimee : liquidite / 2 / valeur).
    Ce qui ne peut pas etre verifie ici (un seul gros portefeuille, createur, initiés) est signale."""
    import reglages
    c = cfg or reglages.lire()
    req = urllib.request.Request(f"https://api.geckoterminal.com/api/v2/networks/solana/tokens/{t['addr']}/info",
                                 headers={"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            a = (json.load(r).get("data") or {}).get("attributes") or {}
        top10_brut = float(((a.get("holders") or {}).get("distribution_percentage") or {}).get("top_10"))
    except Exception as e:
        return {"ok": None, "pas_pret": True, "bloque": [], "alertes": [f"GeckoTerminal indisponible ({type(e).__name__})"], "infos": {}}
    reserve = 100 * (t.get("liq") or 0) / 2 / t["mc"] if t.get("mc") else 0
    top10 = max(top10_brut - reserve, 0)
    bloque = []
    if a.get("mint_authority") not in ("no", None): bloque.append("le dev peut créer de nouveaux tokens (mint actif)")
    if a.get("freeze_authority") not in ("no", None): bloque.append("le dev peut geler les portefeuilles (freeze actif)")
    if top10 > c["sec_top10_max"]: bloque.append(f"top 10 détenteurs ≈ {top10:.0f} % (> {c['sec_top10_max']:g} %)")
    alertes = ["Rugcheck en retard : contrôle simplifié (GeckoTerminal), gros portefeuille unique et créateur non vérifiés"]
    return {"ok": not bloque, "bloque": bloque, "alertes": alertes, "secours": True,
            "infos": {"top10": round(top10, 1), "detenteurs": None, "source": "GeckoTerminal"}}

if __name__ == "__main__":
    import sys
    print(json.dumps(verifier(sys.argv[1]), ensure_ascii=False, indent=1))
