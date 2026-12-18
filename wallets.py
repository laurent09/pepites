#!/usr/bin/env python3
"""Tous les wallets fictifs au meme endroit, pour un classement unique (tableau de bord + Telegram),
et le « résumé des tests » : les messages de test (7 methodes, ⏩, radar, guetteurs) ne partent plus un par un
sur Telegram ; ils s'accumulent ici et partent en UN message par heure."""
import fcntl, html, json, os, time
import reglages

FILE = os.path.join(reglages.DIR, "resume_tests.json")

def lire(nom, defaut):
    try:
        with open(os.path.join(reglages.DIR, nom)) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return defaut

# ---------- File d'attente du résumé horaire (plusieurs robots y écrivent : verrou) ----------
def _avec_verrou(fonction):
    with open(FILE + ".lock", "a") as verrou:
        fcntl.flock(verrou, fcntl.LOCK_EX)
        try:
            d = lire("resume_tests.json", {})
            r = fonction(d)
            with open(FILE + ".tmp", "w") as f:
                json.dump(d, f, ensure_ascii=False)
            os.replace(FILE + ".tmp", FILE)
            return r
        finally:
            fcntl.flock(verrou, fcntl.LOCK_UN)

def signe(x):
    return f"+{x:.0f}" if x >= 0 else f"−{abs(x):.0f}"

def detail(c=None):
    """True = les messages de test partent un par un (ancien fonctionnement)."""
    return bool((c or reglages.lire()).get("tg_tests_detail"))

def noter(ligne, genre="info"):
    """Ajoute une ligne au prochain résumé. genre : achat, gain, perte, reperage, info."""
    _avec_verrou(lambda d: d.setdefault("lignes", []).append({"t": time.time(), "l": ligne, "g": genre}))

def envoyer_si_l_heure(send, c, journal=None):
    """Envoie le résumé s'il est l'heure (réglage tg_resume_min) et qu'il y a du nouveau."""
    now = time.time()
    d = lire("resume_tests.json", {})
    if now - d.get("dernier", 0) < c["tg_resume_min"] * 60:
        return
    def prendre(d):
        lignes = d.get("lignes") or []
        debut = d.get("dernier") or (lignes[0]["t"] if lignes else now)
        d["lignes"], d["dernier"] = [], now
        return lignes, debut
    lignes, debut = _avec_verrou(prendre)
    if not lignes:
        return
    n = lambda g: sum(1 for l in lignes if l["g"] == g)
    hm = lambda t: time.strftime("%H:%M", time.localtime(t))
    corps = "\n".join(l["l"] for l in lignes[-60:])
    if len(lignes) > 60:
        corps = f"… et {len(lignes) - 60} lignes plus anciennes\n" + corps
    tete = (f"🧪 <b>TESTS · {hm(debut)} → {hm(now)}</b>\n"
            f"🛒 {n('achat')} achat{'s' if n('achat') > 1 else ''} · 🟩 {n('gain')} vente{'s' if n('gain') > 1 else ''} gagnante{'s' if n('gain') > 1 else ''}"
            f" · 🟥 {n('perte')} perdante{'s' if n('perte') > 1 else ''} · 👀 {n('reperage')} repérage{'s' if n('reperage') > 1 else ''}\n")
    top = classement(journal, c)
    tests = [w for w in top if w["groupe"] != "argent" and w["n"]]
    podium = ""
    if tests:
        podium = "\n🏆 <b>Meilleurs wallets de test</b>\n" + "\n".join(
            f"{['🥇', '🥈', '🥉'][i]} {html.escape(w['nom'])} : <b>{signe(w['pct'])} %</b> ({w['n']} achats)"
            for i, w in enumerate(tests[:3]))
    texte = tete + f"<blockquote expandable>{corps}</blockquote>" + podium + "\n<i>Détail : tableau de bord → 🏆 Wallets</i>"
    garde = lignes[-60:]
    while len(texte) > 4000 and len(garde) > 1:   # trop long pour Telegram : on garde les plus récentes, ligne entière
        garde = garde[1:]
        corps = f"… et {len(lignes) - len(garde)} lignes plus anciennes\n" + "\n".join(l["l"] for l in garde)
        texte = tete + f"<blockquote expandable>{corps}</blockquote>" + podium + "\n<i>Détail : tableau de bord → 🏆 Wallets</i>"
    send(texte)

# ---------- ⏩ wallet test (par source) ----------
def wallet_test(c=None):
    c = c or reglages.lire()
    out, cap = {}, c["test_capital"]
    for v in lire("precoce.json", {}).get("vus", []):
        wt = v.get("w") or {}
        if not wt.get("mise"):
            continue
        s = out.setdefault(v.get("src", "precoce"), {"n": 0, "ouverts": 0, "gagnants": 0, "perdants": 0, "total": 0.0, "lignes": [],
                                                     "capital": cap, "gains": 0.0, "pertes": 0.0, "en_cours": 0.0})
        s["n"] += 1
        if wt.get("ouvert"):
            s["ouverts"] += 1
            x = (v.get("p_actuel") or 0) / v["p"] if v.get("p") else 0
            res = None
            s["en_cours"] += wt["mise"] * 0.98 * 0.98 * x - wt["mise"]
        else:
            res = wt["recu"] - wt["mise"]
            s["total"] += res
            s["gagnants" if res > 0 else "perdants"] += 1
            s["gains" if res > 0 else "pertes"] += res
            x = wt.get("x")
        s["lignes"].append({"symbol": v.get("symbol"), "t": wt.get("t") or v["t"], "ouvert": bool(wt.get("ouvert")),
                            "x": x, "resultat": res, "pourquoi": wt.get("pourquoi"), "url": v.get("url")})
    for s in out.values():
        s["solde"] = round(s["capital"] + s["total"] + s["en_cours"], 6)
        s["total"] = round(s["total"], 6)
        s["lignes"] = sorted(s["lignes"], key=lambda l: -l["t"])[:30]
    return out

# ---------- 🧪 wallet principal (robot d'achat, simulation) ----------
def principal(c):
    pos = [p for p in lire("achats/positions.json", []) if not p.get("reel")]
    prix = (lire("achats/etat.json", {}) or {}).get("prix") or {}
    ferme = ouvert = 0.0
    g = pe = ouv = 0
    for p in pos:
        reste = p["tokens_restants"] / p["tokens"] if p.get("tokens") else 0
        v = prix.get(p["addr"])
        v = v[0] if isinstance(v, (list, tuple)) else v
        x = ((v or p.get("px_dernier") or p.get("px0") or 0) / p["px0"]) if p.get("px0") else 0
        res = p["sol_recu"] + (p["mise"] * reste * x if p["ouverte"] else 0) - p["mise"]
        if p["ouverte"]:
            ouvert += res; ouv += 1
        else:
            ferme += res
            if res > 0: g += 1
            else: pe += 1
    cap = c["achat_capital_fictif"]
    return {"capital": cap, "solde": cap + ferme + ouvert, "n": len(pos), "ouverts": ouv, "gagnants": g, "perdants": pe}

# ---------- Classement unique ----------
def classement(journal=None, c=None):
    """Tous les wallets fictifs, du meilleur au moins bon (en % du capital de depart).
    groupe : « argent » (ceux qui comptent pour de vrai : 🎯 et 🧪) ou « test »."""
    import entrainement, precoce, selection
    c = c or reglages.lire()
    journal = journal if journal is not None else lire("journal.json", [])
    out = []
    def ajouter(nom, groupe, quoi, b):
        if not b:
            return
        cap = b.get("capital") or 1
        out.append({"nom": nom, "groupe": groupe, "quoi": quoi, "n": b.get("n", 0), "ouverts": b.get("ouverts", 0),
                    "gagnants": b.get("gagnants", 0), "perdants": b.get("perdants", 0),
                    "capital": round(cap, 6), "solde": round(b["solde"], 6), "pct": round((b["solde"] / cap - 1) * 100, 1)})
    try:
        ajouter("🎯 Sélection 50 €", "argent", "les tokens les mieux notés ⭐", selection.bilan(selection.lire(), c))
    except Exception:
        pass
    try:
        ajouter("🧪 Wallet principal", "argent", "les alertes 🟢 lancé (copie du futur vrai wallet)", principal(c))
    except Exception:
        pass
    noms = {k: f"{entrainement.NUMEROS.get(k, '')} {entrainement.COURTS.get(k, k)}" for k in entrainement.VARIANTES}
    for k, s in entrainement.soldes(journal, c).items():
        ajouter(noms[k], "test", "toutes les vraies alertes", s)
    sources = {"precoce": "⏩ Entrée plus tôt", "nouv": "⏩ 🆕 Nouvelle source", "radar": "⏩ 📡 Radar"}
    for k, s in wallet_test(c).items():
        ajouter(sources.get(k, k), "test", "tokens pas encore alertés", s)
    vus = lire("precoce.json", {}).get("vus", [])
    for src, (ic, quoi) in {"radar": ("📡", "tokens du radar"), "precoce": ("⏩", "entrées plus tôt"),
                            "nouv": ("🆕", "nouvelle source")}.items():
        if any(v.get("j") and v.get("src", "precoce") == src for v in vus):
            for k, s in precoce.soldes_radar(vus, c, src).items():
                ajouter(ic + " " + noms[k], "test", quoi, s)
    out.sort(key=lambda w: (w["groupe"] != "argent", -w["pct"]))
    argent = [w for w in out if w["groupe"] == "argent"]
    tests = sorted((w for w in out if w["groupe"] != "argent"), key=lambda w: -w["pct"])
    return argent + tests
