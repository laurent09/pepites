#!/usr/bin/env python3
"""Tableau de bord du robot des pepites.
Petit serveur web (bibliotheque standard seulement) qui ecoute sur 127.0.0.1 ; Caddy le publie en https.
Connexion par comptes (voir comptes.py) : "patron" peut tout faire, "lecteur" regarde sans rien changer.
Usage : web.py [port]   (defaut 3004)"""
import json, os, statistics, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
import reglages, scanner, securite, bot, comptes, regles, analyse, entrainement

DIR = reglages.DIR
COOKIE = "pepites_session"

def lire(nom, defaut):
    try:
        with open(os.path.join(DIR, nom)) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return defaut

def x(j, cle):
    return j[cle] / j["p0"] if j.get(cle) is not None and j.get("p0") else None

def stats(journal):
    pub = [j for j in journal if j.get("publie")]
    fini = [j for j in pub if j.get("fini")]
    s = {"publiees": len(pub), "bloquees": sum(1 for j in journal if not j.get("publie")),
         "en_suivi": sum(1 for j in journal if not j.get("fini")), "terminees": len(fini)}
    if fini:
        x24 = [x(j, "p24h") for j in fini]
        xmax = [x(j, "pmax") for j in fini]
        strat = [(1 + 0.5 * a) if m >= 2 else a for a, m in zip(x24, xmax)]
        s.update({"taux_x2": sum(m >= 2 for m in xmax) / len(fini), "gain_24h": sum(a > 1 for a in x24) / len(fini),
                  "mediane_24h": statistics.median(x24), "mortes": sum(a <= 0.1 for a in x24),
                  "strategie_mise": 10 * len(fini), "strategie_final": round(10 * sum(strat), 2)})
    return s

PRIX_SOL = {"t": 0, "usd": None, "eur": None}

def prix_sol():
    """Prix du SOL en $ et en € (DexScreener, garde 10 min). L'euro vient du jeton EURC (1 EURC = 1 €)."""
    if time.time() - PRIX_SOL["t"] < 600:
        return PRIX_SOL
    PRIX_SOL["t"] = time.time()
    try:
        def px(addr, quote):
            ps = [p for p in scanner.get("/tokens/v1/solana/" + addr)
                  if (p.get("baseToken") or {}).get("address") == addr and (p.get("quoteToken") or {}).get("symbol") == quote]
            ps.sort(key=lambda p: -((p.get("liquidity") or {}).get("usd") or 0))
            return float(ps[0]["priceUsd"]) if ps else None
        usd = px("So11111111111111111111111111111111111111112", "USDC")
        eurc = px("HzwqbKZw8HxMN6bF2yFZNrht3c2iXXzpKcFu7uBEDKtr", "USDC")
        PRIX_SOL.update(usd=usd, eur=usd / eurc if usd and eurc else None)
    except Exception:
        pass
    return PRIX_SOL

def portefeuille(positions, prix, reel, capital):
    """Gains et pertes d'un wallet (fictif = positions en simulation, reel = vraies positions)."""
    ps = sorted((p for p in positions if bool(p.get("reel")) == reel), key=lambda p: p["t"])
    lignes, courbe, cumul = [], [], 0.0
    for p in ps:
        reste = p["tokens_restants"] / p["tokens"] if p.get("tokens") else 0
        v = prix.get(p["addr"])
        v = v[0] if isinstance(v, (list, tuple)) else v
        px = (v or p.get("px_dernier") or p.get("px0") or 0) if p["ouverte"] else 0
        x = px / p["px0"] if p.get("px0") else 0
        valeur = p["sol_recu"] + (p["mise"] * reste * x if p["ouverte"] else 0)
        res = valeur - p["mise"]
        if not p["ouverte"]:
            cumul += res
            courbe.append([max(v["t"] for v in p["ventes"]) if p["ventes"] else p["t"], round(cumul, 6)])
        lignes.append({"symbol": p["symbol"], "tag": p.get("tag"), "addr": p["addr"], "url": p.get("url"), "t": p["t"],
                       "mise": p["mise"], "valeur": round(valeur, 6), "resultat": round(res, 6), "ouverte": p["ouverte"],
                       "x": round(x, 2) if p["ouverte"] else None, "xmax": round(p.get("pmax", 0) / p["px0"], 2) if p.get("px0") else None,
                       "ventes": [{"t": v["t"], "raison": v["raison"], "x": v["x"], "sol": v["sol"]} for v in p["ventes"]]})
    fermees = [l for l in lignes if not l["ouverte"]]
    ouvert = sum(l["resultat"] for l in lignes if l["ouverte"])
    auj = time.strftime("%Y-%m-%d", time.localtime())
    return {"n": len(lignes), "capital": capital, "ferme": round(cumul, 6), "ouvert": round(ouvert, 6),
            "solde": round(capital + cumul + ouvert, 6),
            "jour": round(sum(l["resultat"] for l in lignes if time.strftime("%Y-%m-%d", time.localtime(l["t"])) == auj), 6),
            "gagnants": sum(1 for l in fermees if l["resultat"] > 0), "perdants": sum(1 for l in fermees if l["resultat"] <= 0),
            "gains": round(sum(l["resultat"] for l in fermees if l["resultat"] > 0), 6),
            "pertes": round(sum(l["resultat"] for l in fermees if l["resultat"] <= 0), 6),
            "ouvertes": sum(1 for l in lignes if l["ouverte"]), "courbe": courbe, "lignes": lignes[::-1][:100]}

def wallet_test():
    """⏩ Wallet test (fictif) : resultats par source (entree plus tot / nouvelle source)."""
    out, cap = {}, reglages.lire()["test_capital"]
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

def selection_resume():
    """🎯 Wallet Sélection 50 € : bilan + achats (du plus recent au plus ancien)."""
    import selection
    d, c = selection.lire(), reglages.lire()
    lignes = []
    for p in sorted(d.get("positions") or [], key=lambda p: -p["t"])[:40]:
        st = (p["j"].get("strat") or {}).get(selection.METHODE) or {}
        lignes.append({"symbol": p["symbol"], "t": p["t"], "note": p.get("note"), "source": p.get("source"), "url": p.get("url"),
                       "ouvert": selection.ouverte(p), "x": st.get("x"), "max": st.get("max"),
                       "resultat": round(selection.resultat(p, c), 6), "ventes": st.get("ventes") or [],
                       "addr": p.get("addr"), "sec": p.get("sec")})
    return {"bilan": selection.bilan(d, c), "lignes": lignes}

def antirug_resume():
    """🛡 Score de l'anti-rug (bien évité / raté, par détecteur) et tokens évités, pour la lecture de Claude."""
    import selection
    d, c = selection.lire(), reglages.lire()
    return {"score": d.get("antirug") or {},
            "evites": [{"symbol": p["symbol"], "t": p["t"], "addr": p["addr"], "note": p.get("note"), "quoi": p.get("antirug_quoi"),
                        "ouvert": selection.ouverte(p), "rattrape": p.get("rattrape"), "resultat": round(selection.resultat(p, c), 6),
                        "max": ((p["j"].get("strat") or {}).get(selection.METHODE) or {}).get("max")}
                       for p in sorted(d.get("fantomes") or [], key=lambda p: -p["t"])[:80]]}

def labo_etat():
    """Le labo : ses stratégies (réglages), la liste des réglages possibles et le point de départ (réglages de la ×1,6)."""
    try:
        import labo
        rob, robs = labo.robot_strat(), {n: labo.robot_n_strat(n) for n in labo.ROBOTS_SIM}
        return {"strats": labo.strats(), "robot": rob["id"] if rob else "", "robot_nom": labo.PREFIXE + rob["nom"] if rob else "",
                **{f"robot{n}": r["id"] if r else "" for n, r in robs.items()}, **{f"robot{n}_nom": labo.PREFIXE + r["nom"] if r else "" for n, r in robs.items()},
                **labo.robot_departs(),
                "accueil": labo.accueil(), "defauts": labo.defauts(reglages.lire()), "max": labo.MAX_STRATS, "prefixe": labo.PREFIXE,
                "champs": [{"k": k, "t": t, "ex": ex, "typ": ty, "u": u, "pas": pas, "min": mn, "max": mx, "g": g, "top": top, "plus": pl, "moins": mo}
                           for k, t, ex, ty, u, pas, mn, mx, g, top, pl, mo in labo.CHAMPS]}
    except Exception as e:
        return {"strats": [], "erreur": type(e).__name__}

def classement(journal):
    """Tous les wallets fictifs dans un seul classement (wallets.py)."""
    try:
        import wallets
        return wallets.classement(journal, reglages.lire())
    except Exception as e:
        return [{"nom": f"classement indisponible ({type(e).__name__})", "groupe": "test", "quoi": "", "n": 0, "ouverts": 0,
                 "gagnants": 0, "perdants": 0, "capital": 1, "solde": 1, "pct": 0}]

def historique(journal):
    try:
        import wallets
        return wallets.historique(journal, reglages.lire())
    except Exception as e:
        print(f"historique : {type(e).__name__} {e}")
        return []

def robots():
    """État des robots chercheurs pour l'accueil : radar et PumpPortal."""
    r, pp = lire("radar.json", {}), lire("pumpportal.json", {})
    return {"radar_t": r.get("dernier"), "radar_vivants": len(r.get("vivants") or []),
            "pp_connecte": bool(pp.get("connecte")) and time.time() - (pp.get("t") or 0) < 120,
            "pp_nouveaux_1h": len(pp.get("nouveaux") or []), "pp_migrations_3h": len(pp.get("migrations") or {})}

def soldes_radar():
    """Solde des 7 methodes de vente sur les tokens du radar 📡 (vide tant qu'aucun achat)."""
    import precoce
    vus = lire("precoce.json", {}).get("vus", [])
    return precoce.soldes_radar(vus) if any(v.get("j") for v in vus) else {}

def soldes_sept():
    """Soldes des 7 methodes sur les entrees plus tot ⏩ et la nouvelle source 🆕."""
    import precoce
    vus = lire("precoce.json", {}).get("vus", [])
    return {s: precoce.soldes_radar(vus, None, s) for s in ("precoce", "nouv")
            if any(v.get("j") and v.get("src", "precoce") == s for v in vus)}

def achat_resume():
    etat, pos, c = lire("achats/etat.json", None), lire("achats/positions.json", []), reglages.lire()
    prix = (etat or {}).get("prix") or {}
    return {"etat": etat, "sol": prix_sol(),
            "fictif": portefeuille(pos, prix, False, c["achat_capital_fictif"]),
            "reel": portefeuille(pos, prix, True, 0)}

def achat_n_resume(n):
    """🤖2 🤖3 Robot n (simulation seulement)."""
    etat, pos, c = lire(f"achats/etat{n}.json", None), lire(f"achats/positions{n}.json", []), reglages.lire()
    return {"etat": etat, "fictif": portefeuille(pos, (etat or {}).get("prix") or {}, False, c["achat_capital_fictif"])}

# Freins contre les essais de mots de passe : 8 echecs en 15 min par adresse => attente
ECHECS, ECHECS_MAX, ECHECS_FENETRE = {}, 8, 900
_echecs_verrou = threading.Lock()

def trop_d_echecs(ip):
    with _echecs_verrou:
        l = [t for t in ECHECS.get(ip, []) if time.time() - t < ECHECS_FENETRE]
        ECHECS[ip] = l
        return len(l) >= ECHECS_MAX

def noter_echec(ip):
    with _echecs_verrou:
        ECHECS.setdefault(ip, []).append(time.time())

ADRESSE = os.environ.get("PEPITES_ADRESSE", "pepite-lolo.duckdns.org")
OUBLIS = {}   # ip -> heures des demandes « mot de passe oublié » (3 par 15 min au plus)

def oubli(ident):
    """Envoie le lien de remise a zero (en arriere-plan : la reponse ne dit jamais si le compte existe)."""
    r = comptes.demander_reinit(ident)
    if not r:
        return
    nom, mail, jeton = r
    try:
        import courriel
        courriel.envoyer(mail, "Pépites Lolo : ton nouveau mot de passe",
                         f"Bonjour,\n\nQuelqu'un (sans doute toi) a demandé un nouveau mot de passe pour le compte « {nom} ».\n\n"
                         f"Touche ce lien pour en choisir un (valable 1 heure, une seule fois) :\nhttps://{ADRESSE}/#reinit={jeton}\n\n"
                         "Si ce n'est pas toi, ignore ce message : ton mot de passe actuel reste valable.\n\n— Pépites Lolo Alertes")
    except Exception as e:
        print(f"mail oubli : {type(e).__name__}", flush=True)

DEMANDES = os.path.join(DIR, "demandes")

def demander(action):
    """Depose une demande (passage du robot, mise a jour) que systemd execute. False si deja en attente."""
    f = os.path.join(DEMANDES, action)
    if os.path.exists(f):
        return False
    with open(f, "w") as fh:
        fh.write(str(time.time()))
    return True

def serveur():
    etat = lire("etat.json", {})
    return {"maj": lire("maj.json", None), "tableau_pin_erreur": etat.get("tableau_pin_erreur"),
            "attente": {a: os.path.exists(os.path.join(DEMANDES, a)) for a in ("passage", "maj")}}

def sante():
    p = (lire("passages.json", []) or [None])[-1] or {}
    m = lire("maj.json", None) or {}
    return {"version": m.get("version"), "maj_ok": m.get("ok"), "maj_t": m.get("t"), "maj_verifie": m.get("verifie"),
            "passage_t": p.get("t"), "passage_erreur": bool(p.get("erreur")), "pause": p.get("pause"),
            "tableau_epingle": not serveur()["tableau_pin_erreur"]}

CLE_LECTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "deploy", "cle_lecture.sha256")

def cle_lecture_ok(cle):
    """Acces en lecture seule pour Claude : seule l'empreinte (sha256) de la cle est sur le serveur."""
    import hashlib, hmac
    try:
        with open(CLE_LECTURE) as f:   # une empreinte par ligne : chaque conversation Claude peut avoir sa propre clé
            attendus = [l.split("#")[0].strip() for l in f]
    except FileNotFoundError:
        return False
    if not cle:
        return False
    h = hashlib.sha256(cle.encode()).hexdigest()
    return any(len(a) == 64 and hmac.compare_digest(h, a) for a in attendus)

VERROU_ANALYSE, DERNIERE_ANALYSE = threading.Lock(), [0.0]

def analyse_adresse(texte):
    import re
    m = re.findall(r"[1-9A-HJ-NP-Za-km-z]{32,44}", texte)
    return m[-1] if m else None

def meteo_resume():
    try:
        import meteo
        return meteo.resume()
    except Exception:
        return []

# ---------- 📈 Graphique d'un token (bougies 1 min à 4 h, GeckoTerminal) ----------
_PAIRES, _BOUGIES = {}, {}
_TF = {"1m": ("minute", 1, 60), "5m": ("minute", 5, 300), "15m": ("minute", 15, 900), "1h": ("hour", 1, 3600), "4h": ("hour", 4, 14400)}

def _get_json(url):
    import urllib.request, urllib.error
    req = urllib.request.Request(url, headers={"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"})
    for essai in range(3):
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code != 429 or essai == 2:
                raise
            time.sleep(2 + 3 * essai)   # GeckoTerminal : trop de demandes d'un coup, on réessaie

def bougies(pair, tf, avant=None):
    """Bougies [t, ouverture, haut, bas, clôture, volume $] d'une paire Solana. pair = adresse du lien DexScreener (même en minuscules)."""
    if not (32 <= len(pair) <= 50 and pair.isalnum()) or tf not in _TF:
        raise ValueError("paire ou durée invalide")
    vrai = _PAIRES.get(pair.lower())
    if not vrai:   # les liens enregistrés sont en minuscules : DexScreener redonne la vraie adresse
        p = (_get_json("https://api.dexscreener.com/latest/dex/pairs/solana/" + pair).get("pairs") or [None])[0]
        if not p:
            raise ValueError("paire inconnue")
        vrai = _PAIRES[pair.lower()] = p["pairAddress"]
    unite, agg, sec = _TF[tf]
    avant = int(min(float(avant or time.time()), time.time()))
    cle = (vrai, tf, avant // 60)
    if cle in _BOUGIES and time.time() - _BOUGIES[cle][0] < 30:
        return _BOUGIES[cle][1]
    d = _get_json(f"https://api.geckoterminal.com/api/v2/networks/solana/pools/{vrai}/ohlcv/{unite}?aggregate={agg}&limit=300"
                  f"&before_timestamp={avant + sec}&currency=usd&token=base")
    liste = sorted(((d.get("data") or {}).get("attributes") or {}).get("ohlcv_list") or [])
    out = {"pair": vrai, "tf": tf, "b": liste}
    if len(_BOUGIES) > 300:
        _BOUGIES.clear()
    _BOUGIES[cle] = (time.time(), out)
    return out

class H(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def ip(self):
        # Caddy remplace X-Forwarded-For par l'adresse du visiteur ; on garde la derniere valeur
        xff = self.headers.get("X-Forwarded-For", "")
        return xff.split(",")[-1].strip() or self.client_address[0]

    def jeton(self):
        c = SimpleCookie()
        try:
            c.load(self.headers.get("Cookie", ""))
        except Exception:
            return None
        return c[COOKIE].value if COOKIE in c else None

    def envoyer(self, code, corps, type_="application/json; charset=utf-8", cookie=None):
        data = corps if isinstance(corps, bytes) else (json.dumps(corps, ensure_ascii=False) if not isinstance(corps, str) else corps).encode()
        self.send_response(code)
        self.send_header("Content-Type", type_)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        if cookie is not None:
            if cookie:
                self.send_header("Set-Cookie", f"{COOKIE}={cookie}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age={comptes.DUREE_SESSION}")
            else:
                self.send_header("Set-Cookie", f"{COOKIE}=; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=0")
        self.end_headers()
        self.wfile.write(data)

    def non_connecte(self):
        return self.envoyer(401, {"erreur": "connexion nécessaire", "code_actif": comptes.code_actif(),
                                  "aucun_compte": not comptes.liste()})

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            try:   # nouvelle application (app.html, a cote de web.py) ; l'ancienne reste sur /ancien
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.html"), encoding="utf-8") as f:
                    return self.envoyer(200, f.read(), "text/html; charset=utf-8")
            except OSError:
                return self.envoyer(200, PAGE, "text/html; charset=utf-8")
        if self.path in ("/icone-180.png", "/icone-192.png", "/icone-512.png"):   # icone de l'appli (ecran d'accueil du telephone)
            try:
                with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icones", self.path[1:]), "rb") as f:
                    return self.envoyer(200, f.read(), "image/png")
            except OSError:
                return self.envoyer(404, {"erreur": "introuvable"})
        if self.path == "/manifest.json":
            return self.envoyer(200, {"name": "Pépites Lolo Alertes", "short_name": "Pépites Lolo", "start_url": "/", "display": "standalone",
                                      "background_color": "#0d1016", "theme_color": "#0d1016", "lang": "fr",
                                      "icons": [{"src": "/icone-192.png", "sizes": "192x192", "type": "image/png"},
                                                {"src": "/icone-512.png", "sizes": "512x512", "type": "image/png"}]},
                                "application/manifest+json; charset=utf-8")
        if self.path == "/ancien":
            return self.envoyer(200, PAGE, "text/html; charset=utf-8")
        if self.path == "/api/sante":   # public et minimal : permet de verifier que tout tourne, sans connexion
            return self.envoyer(200, sante())
        if self.path == "/api/lecture":   # lecture seule pour Claude, coupable dans Reglages
            ip = self.ip()
            if trop_d_echecs(ip):
                return self.envoyer(429, {"erreur": "trop d'essais, réessayez plus tard"})
            if not reglages.lire().get("lecture_claude", True):
                return self.envoyer(403, {"erreur": "accès lecture désactivé dans Réglages"})
            if not cle_lecture_ok(self.headers.get("X-Cle-Lecture", "")):
                noter_echec(ip)
                return self.envoyer(401, {"erreur": "clé invalide"})
            journal = lire("journal.json", [])
            return self.envoyer(200, {"maintenant": time.time(), "journal": sorted(journal, key=lambda j: -j["t0"]),
                                      "passages": lire("passages.json", [])[-300:][::-1],
                                      "stats": stats(journal), "bilan": bot.bilan(journal, 0),
                                      "veille": lire("veille.json", {}),
                                      "tendance": lire("tendance.json", {}).get("vus", []),
                                      "precoce": lire("precoce.json", {}).get("vus", []),
                                      "entrainement": entrainement.resultats(journal),
                                      "variantes": entrainement.variantes(journal),
                                      "soldes": entrainement.soldes(journal), "wtest": wallet_test(), "soldes_radar": soldes_radar(), "selection": selection_resume(), "classement": classement(journal),
                                      "antirug": antirug_resume(),
                                      "robot_regl": {k: v for k, v in reglages.lire().items() if k.startswith("achat_") and "cle" not in k},
                                      "labo": {k: v for k, v in labo_etat().items() if k.startswith("robot")},
                                      "meteo": meteo_resume(),
                                      "radar": {k: v for k, v in lire("radar.json", {}).items() if k in ("dernier", "vivants")},
                                      "pumpportal": (lambda p: {"connecte": p.get("connecte"), "erreur": p.get("erreur"), "t": p.get("t"),
                                                                "migrations_3h": len(p.get("migrations") or {}), "nouveaux_1h": len(p.get("nouveaux") or [])})(lire("pumpportal.json", {})),
                                      "achat": {"etat": lire("achats/etat.json", None), "positions": lire("achats/positions.json", [])},
                                      **{f"achat{n}": {"etat": lire(f"achats/etat{n}.json", None), "positions": lire(f"achats/positions{n}.json", [])} for n in (2, 3, 4)}})
        moi = comptes.session(self.jeton())
        if not moi:
            return self.non_connecte()
        nom, role, _ = moi
        if self.path == "/api/moi":
            import courriel
            return self.envoyer(200, {"nom": nom, "role": role, "mail": comptes.mail_de(nom), "mail_pret": courriel.pret()})
        if self.path == "/api/points":   # 📝 les points des 6 h, écrits pour être lus par tout le monde (analyses/points.json)
            try:
                ici = os.path.join(os.path.dirname(os.path.abspath(__file__)), "analyses")
                with open(os.path.join(ici, "points.json"), encoding="utf-8") as f:
                    pts = json.load(f)
                try:   # 📜 les règles que Claude suit (analyses/regles.json)
                    with open(os.path.join(ici, "regles.json"), encoding="utf-8") as f:
                        reg = json.load(f)
                except (OSError, ValueError):
                    reg = None
                return self.envoyer(200, {"points": pts, "regles": reg})
            except (OSError, ValueError):
                return self.envoyer(200, {"points": [], "regles": None})
        if self.path == "/api/direct":   # ⚡ presque en direct (27/12) : juste les robots, toutes les 5 s
            return self.envoyer(200, {"maintenant": time.time(), "achat": achat_resume(), "achat2": achat_n_resume(2), "achat3": achat_n_resume(3), "achat4": achat_n_resume(4),
                                      "passage": (lire("passages.json", []) or [None])[-1]})
        if self.path == "/api/etat":
            journal = lire("journal.json", [])
            return self.envoyer(200, {
                "moi": {"nom": nom, "role": role},
                "maintenant": time.time(),
                "reglages": reglages.lire(),
                "regles": regles.sections(),
                "schema": {k: {"defaut": v[0], "min": v[1], "max": v[2], "libelle": v[3], "groupe": v[4]} for k, v in reglages.SCHEMA.items()},
                "analyse": lire("derniere_analyse.json", None),
                "journal": sorted(journal, key=lambda j: -j["t0"]),
                "passages": lire("passages.json", [])[-150:][::-1],
                "stats": stats(journal),
                "bilan": bot.bilan(journal, 0),
                "entrainement": entrainement.resultats(journal),
                "variantes": entrainement.variantes(journal),
                "achat": achat_resume(),
                "achat2": achat_n_resume(2), "achat3": achat_n_resume(3), "achat4": achat_n_resume(4),
                "wtest": wallet_test(),
                "soldes": entrainement.soldes(journal),
                "soldes_radar": soldes_radar(),
                "soldes_sept": soldes_sept(),
                "selection": selection_resume(),
                "classement": classement(journal),
                "historique": historique(journal),
                "robots": robots(),
                "veille": [v for v in lire("veille.json", {}).get("vus", [])][-40:][::-1],
                "tendance": lire("tendance.json", {}).get("vus", [])[-20:][::-1],
                "precoce": lire("precoce.json", {}).get("vus", [])[-30:][::-1],
                "serveur": serveur(),
                "labo": labo_etat(),
                "meteo": meteo_resume(),
            })
        if self.path == "/api/utilisateurs":
            if role != "patron":
                return self.envoyer(403, {"erreur": "réservé au patron"})
            return self.envoyer(200, {"utilisateurs": comptes.liste()})
        self.envoyer(404, {"erreur": "introuvable"})

    def do_POST(self):
        # Protection contre les envois depuis un autre site : en-tete obligatoire que seul notre JavaScript ajoute
        if self.headers.get("X-Pepites") != "1":
            return self.envoyer(403, {"erreur": "requete refusee"})
        try:
            n = min(int(self.headers.get("Content-Length") or 0), 100_000)
            donnees = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(donnees, dict):
                raise ValueError
        except ValueError:
            return self.envoyer(400, {"erreur": "donnees illisibles"})

        # ----- sans connexion -----
        if self.path in ("/api/connexion", "/api/creation"):
            ip = self.ip()
            if trop_d_echecs(ip):
                return self.envoyer(429, {"erreur": "Trop d'essais ratés. Réessaie dans 15 minutes."})
            if self.path == "/api/connexion":
                nom = str(donnees.get("nom", "")).strip().lower()
                role = comptes.verifier(nom, donnees.get("mdp"))
                if not role:
                    noter_echec(ip)
                    return self.envoyer(401, {"erreur": "Identifiant ou mot de passe incorrect."})
            else:
                nom = str(donnees.get("nom", "")).strip().lower()
                err = comptes.utiliser_code(str(donnees.get("code", "")), nom, donnees.get("mdp"))
                if err:
                    if err == "Code incorrect.":
                        noter_echec(ip)
                    return self.envoyer(400, {"erreur": err})
            return self.envoyer(200, {"ok": True}, cookie=comptes.ouvrir_session(nom))
        if self.path == "/api/oubli":
            ip = self.ip()
            with _echecs_verrou:
                l = [t for t in OUBLIS.get(ip, []) if time.time() - t < 900]
                OUBLIS[ip] = l + [time.time()]
            if len(l) >= 3:
                return self.envoyer(429, {"erreur": "Trop de demandes. Réessaie dans 15 minutes."})
            threading.Thread(target=oubli, args=(str(donnees.get("ident", ""))[:120],), daemon=True).start()
            return self.envoyer(200, {"ok": True})
        if self.path == "/api/reinit":
            ip = self.ip()
            if trop_d_echecs(ip):
                return self.envoyer(429, {"erreur": "Trop d'essais ratés. Réessaie dans 15 minutes."})
            err, nom = comptes.utiliser_reinit(str(donnees.get("jeton", ""))[:200], donnees.get("mdp"))
            if err:
                if not nom:
                    noter_echec(ip)
                return self.envoyer(400, {"erreur": err})
            return self.envoyer(200, {"ok": True}, cookie=comptes.ouvrir_session(nom))
        if self.path == "/api/deconnexion":
            comptes.fermer_session(self.jeton())
            return self.envoyer(200, {"ok": True}, cookie="")

        moi = comptes.session(self.jeton())
        if not moi:
            return self.non_connecte()
        nom, role, empreinte = moi

        # ----- pour tous les comptes (rien n'est modifie sur le robot) -----
        if self.path == "/api/mail":
            err = comptes.fixer_mail(nom, str(donnees.get("mail", ""))[:200])
            return self.envoyer(400, {"erreur": err}) if err else self.envoyer(200, {"ok": True})
        if self.path == "/api/mdp":
            if not comptes.verifier(nom, donnees.get("ancien")):
                return self.envoyer(400, {"erreur": "Mot de passe actuel incorrect."})
            err = comptes.changer_mdp(nom, donnees.get("nouveau"), garder=empreinte)
            return self.envoyer(400, {"erreur": err}) if err else self.envoyer(200, {"ok": True})
        if self.path == "/api/scanner":
            try:
                return self.envoyer(200, {"t": time.time(), "tokens": scanner.scan()})
            except Exception as e:
                return self.envoyer(502, {"erreur": f"DexScreener ne répond pas ({type(e).__name__})"})
        if self.path == "/api/bougies":   # 📈 graphique d'un token (comme DexScreener) : bougies GeckoTerminal, avec cache
            try:
                return self.envoyer(200, bougies(str(donnees.get("pair", ""))[:60], str(donnees.get("tf", "1m")), donnees.get("avant")))
            except ValueError as e:
                return self.envoyer(400, {"erreur": str(e)})
            except Exception as e:
                return self.envoyer(502, {"erreur": f"graphique indisponible pour le moment ({type(e).__name__})"})
        if self.path == "/api/securite":
            addr = str(donnees.get("addr", ""))
            if not (32 <= len(addr) <= 50 and addr.isalnum()):
                return self.envoyer(400, {"erreur": "adresse invalide"})
            return self.envoyer(200, securite.verifier(addr))
        if self.path == "/api/analyse":
            a = analyse_adresse(str(donnees.get("addr", ""))[:300])
            if not a:
                return self.envoyer(400, {"erreur": "Colle l'adresse du token ou son lien DexScreener."})
            with VERROU_ANALYSE:
                attente = 10 - (time.time() - DERNIERE_ANALYSE[0])
                if attente > 0:
                    return self.envoyer(429, {"erreur": f"Une analyse vient d'être faite, réessaie dans {attente:.0f} s."})
                DERNIERE_ANALYSE[0] = time.time()
            try:
                return self.envoyer(200, analyse.analyser(a, jeton=bot.TOKEN))
            except Exception as e:
                return self.envoyer(502, {"erreur": f"Analyse impossible : {e or type(e).__name__}"})

        # ----- reserve au patron -----
        if role != "patron":
            return self.envoyer(403, {"erreur": "Ton compte peut regarder mais pas modifier."})
        if self.path == "/api/action":
            action = donnees.get("action")
            if action not in ("passage", "maj"):
                return self.envoyer(400, {"erreur": "action inconnue"})
            return self.envoyer(200, {"ok": True, "deja": not demander(action)})
        if self.path == "/api/robot_vendre":
            addr = str(donnees.get("addr", ""))
            ouverts = {p["addr"] for p in lire("achats/positions.json", []) if p.get("ouverte")}
            if addr not in ouverts:
                return self.envoyer(400, {"erreur": "Ce token n'est plus en cours chez le robot."})
            try:
                with open(os.path.join(DIR, "achats", "demandes", f"vendre_{addr}.json"), "w") as fh:
                    json.dump({"addr": addr, "t": time.time(), "par": nom}, fh)
            except OSError as e:
                return self.envoyer(500, {"erreur": f"Demande de vente impossible : {e}"})
            return self.envoyer(200, {"ok": True})
        if self.path == "/api/robot_remise":   # 🔄 la simulation du robot repart de zéro (le vrai wallet ne bouge jamais)
            if reglages.lire().get("achat_reel"):
                return self.envoyer(400, {"erreur": "Le robot est en vrai argent : la remise à zéro ne concerne que la simulation."})
            try:
                with open(os.path.join(DIR, "achats", "demandes", "remise_demande"), "w") as fh:
                    fh.write(f"{time.time()} {nom}")
            except OSError as e:
                return self.envoyer(500, {"erreur": f"Remise à zéro impossible : {e}"})
            return self.envoyer(200, {"ok": True})
        if self.path == "/api/robot_n_remise":   # 🤖2 🤖3 le robot 2 ou 3 repart de zéro (simulation seulement)
            n = int(donnees.get("n") or 0) if str(donnees.get("n") or "").isdigit() else 0
            if n not in (2, 3, 4):
                return self.envoyer(400, {"erreur": "Robot inconnu."})
            try:
                with open(os.path.join(DIR, "achats", "demandes", f"remise{n}_demande"), "w") as fh:
                    fh.write(f"{time.time()} {nom}")
            except OSError as e:
                return self.envoyer(500, {"erreur": f"Remise à zéro impossible : {e}"})
            return self.envoyer(200, {"ok": True})
        if self.path == "/api/labo":
            import labo
            ss, err = labo.action(str(donnees.get("action", "")), donnees, reglages.lire())
            return self.envoyer(400, {"erreur": err}) if err else self.envoyer(200, {"ok": True, "labo": labo_etat()})
        if self.path == "/api/reglages":
            if donnees.get("reinitialiser"):
                cfg, erreurs = reglages.defauts(), []
            else:
                cfg, erreurs = reglages.valider(donnees)
            if erreurs:
                return self.envoyer(400, {"erreurs": erreurs})
            reglages.enregistrer(cfg)
            return self.envoyer(200, {"ok": True, "reglages": cfg})
        if self.path == "/api/utilisateurs":
            action, cible = donnees.get("action"), str(donnees.get("nom", "")).strip().lower()
            if action == "ajouter":
                err = comptes.ajouter(cible, donnees.get("mdp"), donnees.get("role"))
            elif action == "supprimer":
                err = comptes.supprimer(cible, nom)
            elif action == "mdp":
                err = comptes.changer_mdp(cible, donnees.get("mdp"), garder=empreinte if cible == nom else None)
            else:
                err = "Action inconnue."
            return self.envoyer(400, {"erreur": err}) if err else self.envoyer(200, {"ok": True, "utilisateurs": comptes.liste()})
        self.envoyer(404, {"erreur": "introuvable"})

PAGE = r"""<!DOCTYPE html>
<html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pépites — tableau de bord</title>
<style>
:root{--bg:#0f1115;--card:#171a21;--line:#262a33;--txt:#e7e9ee;--mut:#8b92a1;--acc:#6aa9ff;--ok:#3ecf8e;--ko:#ff6b6b;--warn:#f5b84a}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--txt);font:15px/1.45 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
header{position:sticky;top:0;z-index:5;background:rgba(15,17,21,.95);backdrop-filter:blur(6px);border-bottom:1px solid var(--line);padding:10px 14px}
h1{font-size:17px;margin:0 0 8px}nav{display:flex;gap:6px;overflow-x:auto}
nav button{flex:none;background:none;border:1px solid var(--line);color:var(--mut);padding:7px 12px;border-radius:999px;font:inherit;cursor:pointer}
nav button.on{background:var(--acc);border-color:var(--acc);color:#071222;font-weight:600}
main{padding:14px;max-width:1100px;margin:auto}section{display:none}section.on{display:block}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px;margin-bottom:14px}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px}
.k{color:var(--mut);font-size:12px}.v{font-size:22px;font-weight:650;margin-top:2px;font-variant-numeric:tabular-nums}
.tok{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:10px}
.tok h3{margin:0 0 4px;font-size:16px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.tag{font-size:11px;padding:2px 8px;border-radius:999px;border:1px solid var(--line);color:var(--mut);font-weight:600}
.tag.ok{background:rgba(62,207,142,.15);border-color:var(--ok);color:var(--ok)}.tag.ko{background:rgba(255,107,107,.12);border-color:var(--ko);color:var(--ko)}
.tag.w{background:rgba(245,184,74,.12);border-color:var(--warn);color:var(--warn)}
.row{display:flex;flex-wrap:wrap;gap:4px 14px;color:var(--mut);font-size:13px;font-variant-numeric:tabular-nums}.row b{color:var(--txt);font-weight:600}
ul.r{margin:6px 0 0;padding-left:18px;font-size:13px;color:var(--mut)}ul.r li.ko{color:#ffb3b3}
a{color:var(--acc);text-decoration:none}.links{margin-top:6px;font-size:13px;display:flex;gap:12px;flex-wrap:wrap}
.pos{color:var(--ok)}.neg{color:var(--ko)}.mut{color:var(--mut)}
.btn{background:var(--acc);color:#071222;border:0;border-radius:10px;padding:9px 14px;font:inherit;font-weight:600;cursor:pointer}
.btn.sec{background:none;border:1px solid var(--line);color:var(--txt)}.btn:disabled{opacity:.5}
.bar{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:12px}
table{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:7px 6px;border-bottom:1px solid var(--line)}th{color:var(--mut);font-weight:500}
.scroll{overflow-x:auto}
fieldset{border:1px solid var(--line);border-radius:12px;margin:0 0 12px;padding:10px 12px}legend{color:var(--acc);font-weight:600;padding:0 6px}
.f{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:7px 0;border-bottom:1px solid var(--line)}.f:last-child{border:0}
.f label{font-size:14px}.f small{display:block;color:var(--mut);font-size:11px}
.f input[type=number]{width:120px;background:#0c0e12;color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:7px;font:inherit;text-align:right}
.f input[type=checkbox]{width:22px;height:22px;accent-color:var(--acc)}
#anaAddr{background:#0c0e12;color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:9px;font:inherit}
.msg{padding:10px 12px;border-radius:10px;margin-bottom:12px;font-size:14px}.msg.ok{background:rgba(62,207,142,.12);color:var(--ok)}.msg.ko{background:rgba(255,107,107,.12);color:#ffb3b3}
pre.bilan{white-space:pre-wrap;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px;font:13px/1.5 system-ui}
.filtres{display:flex;gap:6px;flex-wrap:wrap}.filtres button{background:none;border:1px solid var(--line);color:var(--mut);border-radius:999px;padding:5px 10px;font:inherit;font-size:13px;cursor:pointer}.filtres button.on{color:var(--txt);border-color:var(--acc)}
p.note{color:var(--mut);font-size:13px}
#login{max-width:380px;margin:9vh auto;padding:0 14px}#login .card{padding:18px}#login h1{font-size:20px;margin:0 0 4px}
.champ{display:block;margin:12px 0 0}.champ span{display:block;font-size:13px;color:var(--mut);margin-bottom:4px}
.champ input,.champ select{width:100%;background:#0c0e12;color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:10px;font:inherit}
.cache{display:none!important}.ligne{display:flex;gap:8px;flex-wrap:wrap;align-items:center;justify-content:space-between;padding:9px 0;border-bottom:1px solid var(--line)}
.lect input{pointer-events:none;opacity:.6}
.banniere{font-size:17px;font-weight:600;padding:14px;border-radius:12px;margin-bottom:14px}
.banniere.ok{background:rgba(62,207,142,.12);color:var(--ok)}.banniere.ko{background:rgba(255,107,107,.14);color:#ffb3b3}
.gros{font-size:30px;font-weight:700;font-variant-numeric:tabular-nums}.moyen{font-size:19px;font-weight:650}
.duo{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px;margin-bottom:12px}
.duo>.tok,.trio>.tok{margin:0}.trio{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:12px;margin-bottom:12px}
.robots{font-size:13px;color:var(--mut);margin:-4px 0 12px}
.wal{background:var(--card);border:1px solid var(--line);border-radius:12px;margin-bottom:10px}.wal>summary{list-style:none;padding:12px;cursor:pointer;color:var(--txt);margin:0}
.wal>summary::-webkit-details-marker{display:none}.wal[open]>summary{border-bottom:1px solid var(--line)}
.wl1{display:flex;justify-content:space-between;align-items:baseline;gap:8px}.wl1 .n{font-weight:650;font-size:15px}.wl1 .p{font-size:22px;font-weight:700;white-space:nowrap}
.wl2{display:flex;justify-content:space-between;color:var(--mut);font-size:13px;margin-top:2px}
.chips{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}.chips span{background:var(--bg);border:1px solid var(--line);border-radius:999px;padding:3px 9px;font-size:12.5px;white-space:nowrap}
.wal .corps{padding:4px 12px 10px}.wal .voir{color:var(--acc);font-size:12.5px;margin-top:8px}.wal[open] .voir{display:none}
h2.grp{font-size:14px;color:var(--mut);text-transform:uppercase;letter-spacing:.04em;margin:18px 2px 8px}
.fil{height:52vh;min-height:280px;overflow-y:auto;background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:8px;-webkit-overflow-scrolling:touch}
.fil .jr{text-align:center;color:var(--mut);font-size:12px;margin:10px 0 6px;text-transform:capitalize}
.bul{border-radius:12px;padding:8px 10px;margin:6px 0;border-left:4px solid var(--line);background:var(--card)}
.bul.a{border-left-color:#5b8def}.bul.g{border-left-color:var(--ok)}.bul.p{border-left-color:var(--ko)}.bul.m{border-left-color:#d9a400}
.bul .hd{display:flex;justify-content:space-between;gap:8px;align-items:baseline}.bul .hd .t{font-weight:650}.bul .hd .m{font-weight:700;white-space:nowrap}
.bul .q{color:var(--mut);font-size:12.5px;line-height:1.45;margin-top:2px}.bul .hr{color:var(--mut);font-size:11.5px;font-weight:400;margin-left:6px}
.nouv{text-align:center;margin-top:6px}
.wnav{display:flex;gap:6px;overflow-x:auto;padding:2px 0 10px;margin-bottom:4px;-webkit-overflow-scrolling:touch;scrollbar-width:none}.wnav::-webkit-scrollbar{display:none}
.wnav button{flex:none;background:var(--card);border:1px solid var(--line);color:var(--txt);border-radius:12px;padding:6px 10px;font:inherit;font-size:13px;cursor:pointer;text-align:left;line-height:1.25}
.wnav button small{display:block;font-size:12px;font-weight:700}.wnav button.on{border-color:var(--acc);box-shadow:0 0 0 1px var(--acc) inset}.wnav button.off{opacity:.55}
.wcarte{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:10px;cursor:pointer}.wcarte .voir{color:var(--acc);font-size:12.5px;margin-top:8px}
.tit3{font-size:15px;font-weight:650;margin:16px 2px 8px}
.etat{border-radius:14px;padding:16px;margin-bottom:12px;border:1px solid var(--line)}.etat .big{font-size:21px;font-weight:750}
.etat.sim{background:rgba(91,141,239,.12);border-color:#5b8def}.etat.reel{background:rgba(46,160,67,.15);border-color:var(--ok)}.etat.pause{background:rgba(217,164,0,.12);border-color:#d9a400}
.bt{display:block;width:100%;padding:14px;border-radius:12px;border:0;font:inherit;font-size:16px;font-weight:700;cursor:pointer;margin:8px 0}
.bt.vert{background:var(--ok);color:#06200d}.bt.bleu{background:#5b8def;color:#071222}.bt.gris{background:var(--card);color:var(--txt);border:1px solid var(--line)}
.adr{display:flex;gap:8px;align-items:center;background:var(--bg);border:1px solid var(--line);border-radius:10px;padding:8px}.adr code{flex:1;word-break:break-all;font-size:12.5px;color:var(--txt)}
.regles li{margin:6px 0}.etape{display:flex;gap:10px;margin:8px 0}.etape b.n{flex:none;width:26px;height:26px;border-radius:50%;background:var(--acc);color:#071222;display:flex;align-items:center;justify-content:center}
.cl1{font-size:13.5px;line-height:1.45;padding:3px 2px;border-bottom:1px solid rgba(127,127,127,.08)}.cl1 .hr{color:var(--mut);font-size:11.5px;font-variant-numeric:tabular-nums}.cl1 a{text-decoration:none}
.mv{display:flex;gap:10px;padding:9px 0;border-bottom:1px solid var(--line);align-items:flex-start}.mv:last-child{border:0}
.mv .h{color:var(--mut);font-size:12.5px;min-width:40px;padding-top:2px;font-variant-numeric:tabular-nums}.mv .c{flex:1;min-width:0}
.mv .t{font-weight:600}.mv .q{color:var(--mut);font-size:12.5px;line-height:1.45}.mv .m{text-align:right;white-space:nowrap;font-variant-numeric:tabular-nums}
.cl{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}.cl td{padding:8px 4px;border-bottom:1px solid var(--line);vertical-align:middle}.cl td.r{text-align:right;white-space:nowrap}
.cl tr.sep td{border:0;padding-top:14px;color:var(--mut);font-size:12px;text-transform:uppercase;letter-spacing:.04em}.cl .q{color:var(--mut);font-size:12px}
.liens2{display:flex;gap:8px;flex-wrap:wrap;margin-bottom:12px}.liens2 a{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 12px;text-decoration:none}.tok h2{font-size:17px;margin:0 0 8px}
.li{display:flex;justify-content:space-between;align-items:center;gap:10px;padding:9px 0;border-bottom:1px solid var(--line)}.li:last-child{border:0}
.li .nom{font-weight:600}.li .det{color:var(--mut);font-size:12px}.li .res{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.choix{display:flex;gap:6px;margin-bottom:12px}.choix button{flex:1;background:var(--card);border:1px solid var(--line);color:var(--mut);padding:10px;border-radius:10px;font:inherit;font-weight:600;cursor:pointer}.choix button.on{border-color:var(--acc);color:var(--txt)}
.rres ul{margin:0;padding-left:4px;list-style:none;font-size:13.5px;line-height:1.6}
#chR{width:100%;background:#0c0e12;color:var(--txt);border:1px solid var(--line);border-radius:10px;padding:11px 12px;font:inherit;margin-bottom:12px}
.rsec{background:var(--card);border:1px solid var(--line);border-radius:12px;margin-bottom:10px}
.rsec>summary{list-style:none;display:flex;align-items:center;gap:10px;padding:12px;margin:0;color:var(--txt)}.rsec>summary::-webkit-details-marker{display:none}
.rsec>summary::after{content:'›';font-size:22px;color:var(--mut);transition:transform .15s}.rsec[open]>summary::after{transform:rotate(90deg)}
.rsec[open]>summary{border-bottom:1px solid var(--line)}.ric{font-size:24px;flex:none}.rtx{flex:1;min-width:0}.rtx b{display:block;font-size:15.5px}.rtx small{display:block;color:var(--mut);font-size:12.5px;line-height:1.35}
.rcorps{padding:2px 12px 10px}.rbt{font-weight:700;font-size:13px;color:var(--acc);margin:14px 0 2px;text-transform:uppercase;letter-spacing:.03em}.rbd{color:var(--mut);font-size:12.5px;margin-bottom:2px}
.rg{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 0;border-bottom:1px solid var(--line)}.rg:last-child{border:0}
.rg-t{flex:1;min-width:0}.rg-n{font-size:14.5px;font-weight:600}.rg-d{color:var(--mut);font-size:12.5px;line-height:1.4;margin-top:2px}.rg-o{color:var(--mut);font-size:11.5px;margin-top:3px}
.rg .dif{display:none}.rg.chg .dif{display:inline}.rg.enc{background:rgba(106,169,255,.07);box-shadow:-12px 0 0 rgba(106,169,255,.07),12px 0 0 rgba(106,169,255,.07)}
.rg-c{flex:none;text-align:right}.num{display:flex;align-items:center;gap:6px;justify-content:flex-end}
.num input{width:105px;background:#0c0e12;color:var(--txt);border:1px solid var(--line);border-radius:8px;padding:8px;font:inherit;text-align:right}.num b{color:var(--mut);font-size:12.5px;font-weight:600;min-width:22px;text-align:left}
.rg-f{color:var(--mut);font-size:11.5px;margin-top:3px;min-height:0}
.sw{display:flex;align-items:center;gap:8px;cursor:pointer}.sw input{display:none}.sw i{width:46px;height:26px;border-radius:99px;background:#3a3f4b;position:relative;transition:.15s}
.sw i::after{content:'';position:absolute;top:3px;left:3px;width:20px;height:20px;border-radius:50%;background:#fff;transition:.15s}.sw input:checked+i{background:var(--ok)}.sw input:checked+i::after{left:23px}
.sw em{font-style:normal;font-weight:700;font-size:13px;min-width:28px;text-align:left}.lect .sw{opacity:.6;pointer-events:none}
.barR{position:sticky;bottom:10px;z-index:6;display:flex;gap:8px;align-items:center;background:#1d2330;border:1px solid var(--acc);border-radius:12px;padding:10px 12px;box-shadow:0 6px 20px rgba(0,0,0,.5)}.barR span{flex:1;font-size:13.5px;font-weight:600}
.gtip{position:absolute;top:4px;width:190px;background:#1d2330;border:1px solid var(--line);border-radius:10px;padding:7px 9px;font-size:12px;line-height:1.5;pointer-events:none;box-shadow:0 4px 14px rgba(0,0,0,.5)}
.gc{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px;vertical-align:-1px;flex:none}
.gleg{margin-top:8px}.gl{display:flex;align-items:center;gap:6px;padding:8px 0;border-bottom:1px solid var(--line);cursor:pointer}.gl:last-child{border:0}
.gl .gn{flex:1;font-weight:600;font-size:14px}.gl .gn small{display:block;font-weight:400;color:var(--mut);font-size:12px}.gl b{font-variant-numeric:tabular-nums;font-size:15px}
#novice>details>summary{color:var(--txt);font-size:15px}
.aide{background:rgba(106,169,255,.08);border-left:3px solid var(--acc);padding:9px 12px;border-radius:8px;font-size:13px;color:var(--txt);margin-bottom:12px}
details>summary{cursor:pointer;color:var(--acc);margin:6px 0}
fieldset>details>summary{color:var(--txt)}
.jauge{height:8px;background:var(--line);border-radius:9px;overflow:hidden;margin:6px 0 2px}.jauge div{height:100%}
</style></head><body>
<div id="login" class="cache"><div class="card"><h1>💎 Pépites</h1>
<div id="loginForm"><p class="note">Connecte-toi pour voir le tableau de bord.</p><div id="msgL"></div>
<label class="champ"><span>Identifiant</span><input id="lNom" autocomplete="username" autocapitalize="none"></label>
<label class="champ"><span>Mot de passe</span><input id="lMdp" type="password" autocomplete="current-password"></label>
<div class="bar" style="margin-top:14px"><button class="btn" id="lBtn">Se connecter</button><a href="#" id="versCode" class="cache">J'ai un code de création</a></div></div>
<div id="codeForm" class="cache"><p class="note">Avec le code affiché sur ton serveur, choisis ton identifiant et ton mot de passe de patron. Le code ne sert qu'une fois.</p><div id="msgC"></div>
<label class="champ"><span>Code de création</span><input id="cCode" autocapitalize="characters" autocomplete="off"></label>
<label class="champ"><span>Ton identifiant</span><input id="cNom" autocomplete="username" autocapitalize="none" placeholder="ex. laurent"></label>
<label class="champ"><span>Ton mot de passe (6 caractères minimum)</span><input id="cMdp" type="password" autocomplete="new-password"></label>
<label class="champ"><span>Le même mot de passe, encore</span><input id="cMdp2" type="password" autocomplete="new-password"></label>
<div class="bar" style="margin-top:14px"><button class="btn" id="cBtn">Créer mon compte</button><a href="#" id="versLogin">Retour</a></div></div>
</div></div>
<div id="appli" class="cache">
<header><h1>💎 Pépites — tableau de bord</h1>
<nav id="nav"><button data-s="accueil" class="on">🏠 Accueil</button><button data-s="robot">🤖 Robot</button><button data-s="porte">🏆 Wallets</button><button data-s="alertes">🔔 Alertes</button><button data-s="guet">🔬 Tests</button><button data-s="reglages">⚙️ Réglages</button><button data-s="compte">👤 Compte</button></nav></header>
<main>
<section id="accueil" class="on"><div id="etatRobot"></div>
<div class="tok" id="novice"></div><div class="tok" id="graphe"></div>
<div class="trio"><div class="tok" id="miniSel"></div><div class="tok" id="miniWallet"></div><div class="tok" id="aujourdhui"></div></div>
<div class="duo"><div class="tok" id="dernieres"></div><div class="tok" id="enCours"></div></div>
<div class="tok" id="miniGuet"></div>
<details class="tok"><summary>📱 Serveur, mises à jour et derniers passages du robot</summary><div id="serveur"></div><div class="scroll"><table><thead><tr><th>Heure</th><th>Tokens regardés</th><th>Retenus</th><th>Publiés</th><th>Bloqués</th><th>État</th></tr></thead><tbody id="listeP"></tbody></table></div></details>
<details class="tok"><summary>📊 Bilan détaillé des alertes terminées</summary><pre class="bilan" id="bilan"></pre></details></section>
<section id="robot"><div id="robotVue"></div></section>
<section id="porte"><p class="note" id="majP"></p><div class="wnav" id="wnav"></div><div id="wvue"></div>
<details class="tok"><summary><b>👛 Vrai wallet et réglages du robot d'achat</b></summary><div class="choix" id="choixW"><button data-w="fictif" class="on">🧪 Wallet fictif</button><button data-w="reel">👛 Vrai wallet</button></div><div id="wallet"></div></details></section>
<section id="guet"><div class="liens2"><a href="#" data-aller="analyse">🔬 Analyser un token</a></div><div class="aide">Les guetteurs cherchent des tokens <b>en plus</b> du robot principal. Ils sont en <b>test</b> : on regarde s'ils trouvent de bons tokens avant de les utiliser pour acheter. Pour chaque trouvaille : le prix au moment où il l'a vue = ×1, puis le plus haut atteint et le prix maintenant.</div><div id="listeG"></div></section>
<section id="analyse"><div class="liens2"><a href="#" data-aller="guet">← Retour aux tests</a></div><div class="tok"><h3>🔬 Analyse complète d'un token</h3><p class="note">Colle l'adresse d'un token ou son lien DexScreener.</p><div class="bar"><input id="anaAddr" placeholder="Adresse ou lien DexScreener" style="flex:1;min-width:0"><button class="btn" id="anaBtn">Analyser</button></div><div id="anaRes"></div></div>
<div class="bar"><button class="btn" id="scanBtn">Scanner maintenant</button><span class="mut" id="scanInfo"></span></div>
<div class="filtres" id="filtreA"><button data-f="tous" class="on">Tous</button><button data-f="ok">Retenus</button><button data-f="ko">Refusés</button></div>
<p class="note">Chaque token qui vient de payer une promotion sur DexScreener est examiné. Pour les refusés, la liste montre ce qui manque (dans la catégorie dont il est le plus proche).</p><div id="listeA"></div></section>
<section id="alertes"><div class="aide">Chaque alerte : le prix au moment de l'alerte = <b>×1</b>. « Plus haut ×3 » = à un moment, le prix a triplé. « Maintenant ×0,5 » = il vaut la moitié du prix de l'alerte.<br>🟡 tôt · 🟢 lancé · 🔵 réveil · 🛡 bloqué = jugé dangereux, pas publié (suivi en secret pour vérifier).</div><div class="filtres" id="filtreJ" style="margin-bottom:12px"><button data-f="pub" class="on">Publiées</button><button data-f="suivi">Encore suivies</button><button data-f="blo">Bloquées</button><button data-f="tous">Tout</button></div><div id="listeJ"></div></section>
<section id="reglages"><div class="liens2"><a href="#" data-aller="regles">📖 Comment le robot décide (les règles)</a></div><div id="msgR"></div><form id="formR" onsubmit="return false"></form><div class="bar"><button class="btn" id="saveR">Enregistrer</button><button class="btn sec" id="resetR">⚠️ Tout remettre d'origine</button></div><div id="barR" class="barR cache"><span id="barRn"></span><button class="btn sec" id="annR" type="button">Annuler</button><button class="btn" id="saveR2" type="button">Enregistrer</button></div><p class="note" id="noteR">Les nouveaux réglages s'appliquent au prochain passage du robot (moins d’une minute).</p></section>
<section id="regles"><div class="liens2"><a href="#" data-aller="reglages">← Retour aux réglages</a></div><p class="note">Voici exactement comment le robot décide de publier un token, avec les réglages actuels. Dans Telegram, la commande /regles affiche le même texte.</p><div id="listeRg"></div></section>
<section id="compte"><div class="card" style="margin-bottom:14px"><div class="ligne" style="border:0"><span>Connecté : <b id="moiNom"></b> <span class="tag" id="moiRole"></span></span><button class="btn sec" id="decoBtn">Se déconnecter</button></div></div>
<div id="blocUsers" class="cache"><h3>Personnes qui ont accès</h3><p class="note">Un <b>lecteur</b> voit tout (analyses, alertes, réglages) mais ne peut rien changer. Un <b>patron</b> peut tout faire, comme toi.</p><div id="msgU"></div><div class="card" id="listeU" style="margin-bottom:12px"></div>
<fieldset><legend>Ajouter quelqu'un</legend><label class="champ"><span>Identifiant (ex. marc)</span><input id="uNom" autocapitalize="none" autocomplete="off"></label>
<label class="champ"><span>Mot de passe à lui donner (6 caractères minimum)</span><input id="uMdp" type="text" autocomplete="off"></label>
<label class="champ"><span>Rôle</span><select id="uRole"><option value="lecteur">Lecteur — regarde seulement</option><option value="patron">Patron — peut tout modifier</option></select></label>
<div class="bar" style="margin-top:12px"><button class="btn" id="uBtn">Ajouter</button></div></fieldset></div>
<h3>Changer mon mot de passe</h3><div id="msgM"></div><fieldset><label class="champ"><span>Mot de passe actuel</span><input id="mA" type="password" autocomplete="current-password"></label>
<label class="champ"><span>Nouveau mot de passe (6 caractères minimum)</span><input id="mN" type="password" autocomplete="new-password"></label>
<label class="champ"><span>Le nouveau, encore</span><input id="mN2" type="password" autocomplete="new-password"></label>
<div class="bar" style="margin-top:12px"><button class="btn" id="mBtn">Changer</button></div></fieldset></section>
</main></div>
<script>
const $=s=>document.querySelector(s), E=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let D=null, fA='tous', fJ='pub', fW='fictif', scanLive=null;
const usd=v=>v>=1e6?(v/1e6).toFixed(1)+' M$':v>=1e3?Math.round(v/1e3)+' k$':Math.round(v)+' $';
const pct=v=>v==null?'—':`<span class="${v>0?'pos':v<0?'neg':''}">${v>0?'+':''}${v} %</span>`;
const xf=(j,k)=>{const v=j[k]!=null&&j.p0?j[k]/j.p0:null;return v==null?'<span class="mut">…</span>':`<b class="${v>=1?'pos':'neg'}">x${v.toFixed(2)}</b>`};
const quand=t=>new Date(t*1000).toLocaleString('fr-FR',{day:'2-digit',month:'2-digit',hour:'2-digit',minute:'2-digit'});
const ilya=t=>{const m=Math.round((Date.now()/1000-t)/60);return m<60?`il y a ${m} min`:m<1440?`il y a ${Math.round(m/60)} h`:`il y a ${Math.round(m/1440)} j`};
const liens=a=>`<div class="links"><a href="https://dexscreener.com/solana/${E(a)}" target="_blank" rel="noopener">DexScreener</a><a href="https://rugcheck.xyz/tokens/${E(a)}" target="_blank" rel="noopener">Rugcheck</a><a href="https://app.bubblemaps.io/sol/token/${E(a)}" target="_blank" rel="noopener">Bubblemaps</a><a href="https://gmgn.ai/sol/token/${E(a)}" target="_blank" rel="noopener">GMGN</a></div>`;
async function api(p,body){const r=await fetch(p,body===undefined?{credentials:'same-origin'}:{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json','X-Pepites':'1'},body:JSON.stringify(body)});const j=await r.json().catch(()=>({erreur:'réponse illisible'}));if(r.status===401&&!p.startsWith('/api/connexion'))montrerLogin(j);if(!r.ok)throw j;return j}
const patron=()=>D&&D.moi.role==='patron';
function montrerLogin(j){$('#appli').classList.add('cache');$('#login').classList.remove('cache');D=null;formPret=false;
 const code=j&&j.code_actif;$('#versCode').classList.toggle('cache',!code);if(code&&j.aucun_compte)vue('code');else vue('login')}
function vue(v){$('#loginForm').classList.toggle('cache',v!=='login');$('#codeForm').classList.toggle('cache',v!=='code')}
$('#versCode').onclick=e=>{e.preventDefault();vue('code')};$('#versLogin').onclick=e=>{e.preventDefault();vue('login')};
const msg=(id,ok,t)=>{$(id).innerHTML=`<div class="msg ${ok?'ok':'ko'}">${E(t)}</div>`};
async function entrer(){$('#login').classList.add('cache');$('#appli').classList.remove('cache');await charger()}
$('#lBtn').onclick=async()=>{try{await api('/api/connexion',{nom:$('#lNom').value,mdp:$('#lMdp').value});$('#lMdp').value='';$('#msgL').innerHTML='';await entrer()}catch(e){msg('#msgL',false,e.erreur||'Erreur')}};
$('#lMdp').onkeydown=e=>{if(e.key==='Enter')$('#lBtn').click()};
$('#cBtn').onclick=async()=>{if($('#cMdp').value!==$('#cMdp2').value)return msg('#msgC',false,'Les deux mots de passe ne sont pas pareils.');
 try{await api('/api/creation',{code:$('#cCode').value,nom:$('#cNom').value,mdp:$('#cMdp').value});['#cCode','#cMdp','#cMdp2'].forEach(i=>$(i).value='');await entrer()}catch(e){msg('#msgC',false,e.erreur||'Erreur')}};
$('#decoBtn').onclick=async()=>{await api('/api/deconnexion',{}).catch(()=>{});montrerLogin({})};
$('#mBtn').onclick=async()=>{if($('#mN').value!==$('#mN2').value)return msg('#msgM',false,'Les deux nouveaux mots de passe ne sont pas pareils.');
 try{await api('/api/mdp',{ancien:$('#mA').value,nouveau:$('#mN').value});['#mA','#mN','#mN2'].forEach(i=>$(i).value='');msg('#msgM',true,'✅ Mot de passe changé.')}catch(e){msg('#msgM',false,e.erreur||'Erreur')}};
function rU(l){$('#listeU').innerHTML=l.map(u=>`<div class="ligne"><span><b>${E(u.nom)}</b> <span class="tag ${u.role==='patron'?'ok':''}">${u.role}</span>${u.nom===D.moi.nom?' <span class="mut">(toi)</span>':''}</span><span class="bar" style="margin:0"><button class="btn sec" data-umdp="${E(u.nom)}">Nouveau mot de passe</button>${u.nom===D.moi.nom?'':`<button class="btn sec" data-usup="${E(u.nom)}">Supprimer</button>`}</span></div>`).join('')}
async function chargerU(){if(!patron())return;try{rU((await api('/api/utilisateurs')).utilisateurs)}catch(e){}}
async function actionU(body,txt){try{const r=await api('/api/utilisateurs',body);rU(r.utilisateurs);msg('#msgU',true,txt)}catch(e){msg('#msgU',false,e.erreur||'Erreur')}}
$('#uBtn').onclick=async()=>{await actionU({action:'ajouter',nom:$('#uNom').value,mdp:$('#uMdp').value,role:$('#uRole').value},'✅ Compte ajouté. Donne-lui l\'adresse, son identifiant et son mot de passe.');if($('#msgU .ok')){$('#uNom').value='';$('#uMdp').value=''}};
document.addEventListener('click',e=>{const m=e.target.closest('[data-umdp]'),s=e.target.closest('[data-usup]');
 if(m){const v=prompt('Nouveau mot de passe pour '+m.dataset.umdp+' (6 caractères minimum) :');if(v)actionU({action:'mdp',nom:m.dataset.umdp,mdp:v},'✅ Mot de passe de '+m.dataset.umdp+' changé.')}
 if(s&&confirm('Supprimer le compte '+s.dataset.usup+' ?'))actionU({action:'supprimer',nom:s.dataset.usup},'✅ Compte supprimé.')});
document.querySelectorAll('#nav button').forEach(b=>b.onclick=()=>{document.querySelectorAll('#nav button,section').forEach(x=>x.classList.remove('on'));b.classList.add('on');$('#'+b.dataset.s).classList.add('on');if(b.dataset.s==='porte'){const f=$('#fil');if(f)f.scrollTop=f.scrollHeight}});
function filtres(id,set){document.querySelectorAll(id+' button').forEach(b=>b.onclick=()=>{document.querySelectorAll(id+' button').forEach(x=>x.classList.remove('on'));b.classList.add('on');set(b.dataset.f)})}
filtres('#filtreA',f=>{fA=f;rA()});filtres('#filtreJ',f=>{fJ=f;rJ()});
document.querySelectorAll('#choixW button').forEach(b=>b.onclick=()=>{document.querySelectorAll('#choixW button').forEach(x=>x.classList.remove('on'));b.classList.add('on');fW=b.dataset.w;rWallet()});
const PARENT={analyse:'guet',regles:'reglages'};
function aller(s){document.querySelectorAll('#nav button,section').forEach(x=>x.classList.remove('on'));const b=$('#nav [data-s="'+(PARENT[s]||s)+'"]');if(b)b.classList.add('on');$('#'+s).classList.add('on');window.scrollTo(0,0);if(s==='porte'){const f=$('#fil');if(f)f.scrollTop=f.scrollHeight}}
document.addEventListener('click',e=>{const a=e.target.closest('[data-aller]');if(a){e.preventDefault();aller(a.dataset.aller)}});
function rServeur(){const s=D.serveur||{},m=s.maj,a=s.attente||{};
 let h='';
 h+=m?`<p>${m.ok===false?'<span class="neg">⚠️ '+E(m.message||'Dernière mise à jour en échec')+'</span>':'✅ Version installée : <b>'+E((m.version||'').split(' ')[0])+'</b>'}<br><span class="mut">${E((m.version||'').split(' ').slice(1).join(' '))}</span><br><span class="mut">Installée ${m.t?ilya(m.t):'?'} · GitHub vérifié ${m.verifie?ilya(m.verifie):'?'}</span></p>`:'<p class="mut">Mise à jour automatique : pas encore d\'information (elle apparaît après la prochaine vérification, 5 minutes au plus).</p>';
 if(s.tableau_pin_erreur)h+=`<p class="neg">📌 Le message « Pépites en cours » n'a pas pu être épinglé : ${E(s.tableau_pin_erreur)}. Donne au robot le droit « Épingler des messages » dans le groupe.</p>`;
 if(patron())h+=`<div class="bar"><button class="btn" data-action="passage" ${a.passage?'disabled':''}>${a.passage?'Passage demandé…':'▶️ Lancer un passage maintenant'}</button><button class="btn" data-action="maj" ${a.maj?'disabled':''}>${a.maj?'Mise à jour demandée…':'⬇️ Installer la mise à jour maintenant'}</button></div><p class="note" id="msgAction">Le robot passe tout seul toutes les minutes et les mises à jour s'installent toutes seules en 5 min : ces boutons servent seulement à ne pas attendre.</p>`;
 $('#serveur').innerHTML=h}
document.addEventListener('click',async e=>{const b=e.target.closest('[data-action]');if(!b)return;b.disabled=true;
 try{const r=await api('/api/action',{action:b.dataset.action});$('#msgAction').textContent=r.deja?'Déjà demandé, c\'est en cours.':(b.dataset.action==='passage'?'C\'est parti : résultat dans une minute environ (onglets Passages et Alertes, et sur Telegram).':'C\'est parti : s\'il y a du nouveau sur GitHub, il est installé dans la minute.');setTimeout(()=>charger(),60000)}catch(x){$('#msgAction').textContent=x.erreur||'Erreur'}});
function blocSoldes(S,titre){return `<h3>${titre}</h3>`+Object.entries(S).sort((a,b)=>b[1].solde-a[1].solde).map(([k,s],i)=>{const v=(D.variantes&&D.variantes.variantes||{})[k]||{};const d=s.solde-s.capital;return `<details class="li"><summary style="display:flex;justify-content:space-between;width:100%"><span><span class="nom">${i===0?'🏆 ':''}${E(v.nom||k)}</span><br><span class="det">${s.n} achat${s.n>1?'s':''}${s.ouverts?' · '+s.ouverts+' en cours':''}</span></span><span class="res"><b class="${d>=0?'pos':'neg'}">${SOLf(s.solde)}</b></span></summary>${carteSolde(s)}</details>`}).join('')}
function rMethodes(){const V=D.variantes;let h='<h2>⚖️ Méthodes de vente testées sur le fictif</h2><div class="aide">Chaque méthode « achète » les <b>mêmes alertes au même prix</b>, avec de l\'argent fictif, puis revend à sa façon. La meilleure deviendra la méthode du wallet. Les résultats sont en % de la mise : +10 % = 0,005 SOL gagné pour 0,05 SOL misé.</div>';
 if(!V||!V.n){$('#methodes').innerHTML=h+'<p class="mut">Le test démarre avec les prochaines alertes (il faut qu\'elles soient toutes neuves pour que la comparaison soit juste).</p>';return}
 const pc=(t,m)=>{if(!m)return '<span class="mut">—</span>';const v=(t/m-1)*100;return `<b class="${v>=0?'pos':'neg'}">${v>=0?'+':'−'}${Math.abs(v).toFixed(0)} %</b>`};
 const L=Object.values(V.variantes).map(v=>({...v,l:v.categories['lancé']||{n:0,mise:0,total:0}})).sort((a,b)=>(b.l.mise?b.l.total/b.l.mise:0)-(a.l.mise?a.l.total/a.l.mise:0));
 h+=`<p class="note">${V.n} alerte${V.n>1?'s':''} testée${V.n>1?'s':''} depuis le ${quand(V.depuis)}. Classées par résultat sur 🟢 lancé (ce que le wallet achète).</p>`;
 h+=blocSoldes(D.soldes||{},`💼 Sur les vraies alertes (parti de ${SOLf(D.reglages.test_capital)}, ${SOLf(D.reglages.test_mise)} par achat)`);
 if(D.soldes_radar&&Object.keys(D.soldes_radar).length)h+=blocSoldes(D.soldes_radar,'📡 Sur les tokens du radar (test)');
 const SS=D.soldes_sept||{};if(SS.precoce)h+=blocSoldes(SS.precoce,'⏩ Sur les entrées plus tôt (test)');if(SS.nouv)h+=blocSoldes(SS.nouv,'🆕 Sur la nouvelle source (test)');
 h+=`<h3>Comparaison en % (mêmes alertes pour tous)</h3>`;
 h+=L.map((v,i)=>`<div class="li"><div><div class="nom">${i===0?'🏆 ':''}${E(v.nom)}</div><div class="det">toutes les alertes : ${pc(v.total,v.mise)}</div></div><div class="res">${pc(v.l.total,v.l.mise)}<div class="det">🟢 lancé (${v.l.n})</div></div></div>`).join('');
 $('#methodes').innerHTML=h}
function rEntr(){const r=D.entrainement;if(!r){$('#entr').innerHTML='';return}
 const eu=v=>v.toFixed(2).replace('.',',')+' €',sg=(t,m)=>`<span class="${t>=m?'pos':'neg'}">${t>=m?'+':'−'}${eu(Math.abs(t-m))}</span>`;
 let h=`<details><summary>🎮 Entraînement à 5 € sur <b>toutes</b> les alertes (méthode actuelle)</summary><p class="note">${eu(r.frais.mise)} « achetés » à chaque alerte publiée, revendus avec les règles de sortie, frais comptés (${r.frais.pct} % + ${eu(r.frais.fixe)} par opération). Aucun argent réel.</p>`;
 if(!r.n){$('#entr').innerHTML=h+'<p class="mut">Pas encore d\'alerte à simuler.</p></details>';return}
 h+=`<p><b>${r.n} alertes : ${eu(r.mise)} misés → ${eu(r.total)}</b> (${sg(r.total,r.mise)})</p><ul class="r">`+Object.entries(r.categories).map(([c,k])=>`<li>${E(c)} : ${k.n} alerte${k.n>1?'s':''}, ${eu(k.mise)} → ${eu(k.total)} (${sg(k.total,k.mise)})</li>`).join('')+'</ul>';
 h+='<details><summary>Détail par alerte</summary><ul class="r">'+r.lignes.slice().reverse().map(l=>`<li>${E(l.symbol)} [${E(l.categorie)}] : ${eu(l.mise)} → ${eu(l.total)} ${l.ferme?'(vendu)':'(en cours)'}${l.ventes.length?' — '+l.ventes.map(v=>E(v.pourquoi)+' à x'+v.x).join(', '):''}</li>`).join('')+'</ul></details>';
 $('#entr').innerHTML=h+'</details>'}
const ROND={'TOT (<100k)':'🟡','LANCE':'🟢','REVEIL':'🔵'}, NOMCAT={'TOT (<100k)':'tôt','LANCE':'lancé','REVEIL':'réveil'};
const rond=t=>ROND[t]||'⚪';
const X=v=>v==null?'—':'×'+(v>=10?v.toFixed(0):v.toFixed(2).replace('.',','));
const cx=v=>v==null?'mut':v>=1.05?'pos':v<0.95?'neg':'';
const SOLf=(v,signe)=>(signe?(v>=0?'+':'−'):(v<0?'−':''))+Math.abs(v).toFixed(3).replace('.',',')+' SOL';
const EURf=v=>{const e=(D.achat.sol||{}).eur;return e?' <span class="mut">('+(v>=0?'':'−')+Math.abs(v*e).toFixed(2).replace('.',',')+' €)</span>':''};
const jaugeX=v=>{const w=Math.max(2,Math.min(100,(v||0)/4*100));return `<div class="jauge"><div style="width:${w}%;background:${v>=1?'var(--ok)':'var(--ko)'}"></div></div>`};
function vivants(){const c=D.reglages,now=D.maintenant;return D.journal.filter(j=>j.publie&&now-j.t0<=c.sortie_jours*86400&&j.p0&&j.p_actuel!=null&&!(j.sorties||[]).some(s=>s.genre==='rug'||s.genre==='chute')&&j.p_actuel/j.p0>1-c.sortie_chute/100).sort((a,b)=>b.p_actuel/b.p0-a.p_actuel/a.p0)}
const GSER=[['🎯 TOP','🎯 TOP ⭐ (règle ×1,6)','#338ced'],['🧪 TOP ancienne','🧪 Ancienne règle','#e76624'],['🧪 TOP sans radar','🧪 Sans radar','#00a888'],['💼 PRINCIPAL','🤖 Robot (simulation)','#d28e05']];
const T16=1797647940;let gPer='x16';
function serieG(){const L=D.classement||[],now=D.maintenant||Date.now()/1000,t0=gPer==='x16'?T16:gPer==='24h'?now-86400:gPer==='7j'?now-7*86400:0;
 return {t0,now,S:GSER.map(([d,nom,col])=>{const w=L.find(x=>x.nom.startsWith(d));if(!w)return null;
  const f=(w.lignes||[]).filter(l=>!l.ouvert&&l.tf&&l.tf>=t0&&l.t>=t0).sort((a,b)=>a.tf-b.tf);let c=0;
  const pts=f.map(l=>{c+=(l.resultat||0)/(l.mise||0.1)*10;return {t:l.tf,v:c,s:l.symbol,r:(l.resultat||0)/(l.mise||0.1)*10}});
  const g=f.filter(l=>l.resultat>0).length;return {nom,col,pts,tot:c,n:f.length,g,o:(w.lignes||[]).filter(l=>l.ouvert).length,wnom:w.nom}}).filter(Boolean)}}
function rGraph(){const el=$('#graphe');if(!el)return;const {t0,now,S}=serieG();const all=S.flatMap(s=>s.pts);
 const deb=t0||Math.min(now-3600,...all.map(p=>p.t));const W=360,H=210,ml=40,mr=8,mt=10,mb=24;
 let lo=Math.min(0,...all.map(p=>p.v)),hi=Math.max(0,...all.map(p=>p.v));if(hi-lo<10){hi+=5;lo-=5}const pad=(hi-lo)*.08;lo-=pad;hi+=pad;
 const X=t=>ml+(t-deb)/Math.max(1,now-deb)*(W-ml-mr),Y=v=>mt+(hi-v)/(hi-lo)*(H-mt-mb);
 const pas=[5,10,20,25,50,100,200,500].find(p=>(hi-lo)/p<=5)||1000;let gr='';
 for(let v=Math.ceil(lo/pas)*pas;v<=hi;v+=pas)gr+=`<line x1="${ml}" x2="${W-mr}" y1="${Y(v)}" y2="${Y(v)}" stroke="${v===0?'#6b7280':'#262a33'}" stroke-width="${v===0?1.2:1}"/><text x="${ml-5}" y="${Y(v)+3.5}" text-anchor="end" fill="#8b92a1" font-size="10">${v>0?'+':''}${v} €</text>`;
 const dur=now-deb,hstep=dur>5*86400?86400:dur>36*3600?6*3600:dur>12*3600?3*3600:3600;
 for(let t=Math.ceil(deb/hstep)*hstep;t<=now;t+=hstep){const d=new Date(t*1000);const lab=hstep>=86400?d.toLocaleDateString('fr-FR',{day:'numeric',month:'numeric',timeZone:'Europe/Paris'}):d.toLocaleTimeString('fr-FR',{hour:'2-digit',timeZone:'Europe/Paris'}).replace(/\D+$/,'')+'h';gr+=`<text x="${X(t)}" y="${H-6}" text-anchor="middle" fill="#8b92a1" font-size="10">${lab}</text>`}
 const lignes=S.map(s=>{let v=0,d=`M${X(deb)},${Y(0)}`;s.pts.forEach(p=>{d+=` H${X(p.t)} V${Y(p.v)}`;v=p.v});d+=` H${X(now)}`;
  return `<path d="${d}" fill="none" stroke="${s.col}" stroke-width="2.2" stroke-linejoin="round"/>`+s.pts.map(p=>`<circle cx="${X(p.t)}" cy="${Y(p.v)}" r="3.2" fill="${s.col}" stroke="#171a21" stroke-width="1.5"/>`).join('')}).join('');
 const tri=S.slice().sort((a,b)=>b.tot-a.tot);
 el.innerHTML=`<h2>📈 Combien on aurait gagné ?</h2><div class="mut" style="margin:-4px 0 8px;font-size:13px">Si on avait mis <b>10 € à chaque achat</b> de chaque wallet. Chaque point = un token revendu. <b>Tout est fictif.</b></div>
  <div class="filtres" style="margin-bottom:8px">${[['x16','Depuis la règle ×1,6'],['24h','24 h'],['7j','7 jours'],['tout','Tout']].map(([k,t])=>`<button data-gper="${k}" class="${gPer===k?'on':''}">${t}</button>`).join('')}</div>
  <div style="position:relative"><svg id="gsvg" viewBox="0 0 ${W} ${H}" style="width:100%;height:auto;display:block;touch-action:pan-y">${gr}${lignes}<line id="gcur" y1="${mt}" y2="${H-mb}" stroke="#8b92a1" stroke-dasharray="3 3" style="display:none"/></svg><div id="gtip" class="gtip cache"></div></div>
  <div class="gleg">${tri.map((s,i)=>`<div class="gl" data-wsel-go="${E(s.wnom)}"><span class="gc" style="background:${s.col}"></span><span class="gn">${['🥇','🥈','🥉',''][i]||''} ${E(s.nom)}<small>${s.n?`✅ ${s.g} gagné${s.g>1?'s':''} · ❌ ${s.n-s.g} perdu${s.n-s.g>1?'s':''}`:'pas encore de vente'}${s.o?` · ⏳ ${s.o} en cours`:''}</small></span><b class="${s.tot>0?'pos':s.tot<0?'neg':'mut'}">${s.tot>0?'+':s.tot<0?'−':''}${Math.abs(s.tot).toFixed(1).replace('.',',')} €</b></div>`).join('')}</div>
  <div class="mut" style="font-size:12px;margin-top:6px">Touche le graphique pour voir le détail à une heure précise. Touche un wallet pour voir ses tokens.</div>`;
 const svg=$('#gsvg'),tip=$('#gtip'),cur=$('#gcur');
 const mv=e=>{const r=svg.getBoundingClientRect(),x=(e.clientX-r.left)/r.width*W;if(x<ml||x>W-mr){tip.classList.add('cache');cur.style.display='none';return}
  const t=deb+(x-ml)/(W-ml-mr)*(now-deb);cur.setAttribute('x1',x);cur.setAttribute('x2',x);cur.style.display='';
  const d=new Date(t*1000).toLocaleString('fr-FR',{weekday:'short',hour:'2-digit',minute:'2-digit',timeZone:'Europe/Paris'});
  tip.innerHTML=`<b>${d}</b>`+S.map(s=>{const p=s.pts.filter(p=>p.t<=t).pop();const v=p?p.v:0;return `<div><span class="gc" style="background:${s.col}"></span>${E(s.nom)} : <b>${v>0?'+':v<0?'−':''}${Math.abs(v).toFixed(1).replace('.',',')} €</b></div>`}).join('');
  tip.classList.remove('cache');tip.style.left=Math.min(r.width-190,Math.max(0,e.clientX-r.left-95))+'px'};
 svg.onpointermove=mv;svg.onpointerdown=mv;svg.onpointerleave=()=>{tip.classList.add('cache');cur.style.display='none'}}
document.addEventListener('click',e=>{const b=e.target.closest('[data-gper]');if(b){gPer=b.dataset.gper;rGraph();return}
 const w=e.target.closest('[data-wsel-go]');if(w){const n=w.dataset.wselGo;if(n.startsWith('💼')){document.querySelector('#nav [data-s="robot"]').click();return}document.querySelector('#nav [data-s="porte"]').click();wChoisir(n)}});
function rNovice(){const r=D.reglages;$('#novice').innerHTML=`<details ${localStorage.getItem('nov_vu')?'':'open'} id="novD"><summary><b>👋 C'est quoi, ce robot ? (à lire si tu débutes)</b></summary>
 <div class="etape"><b class="n">1</b><div><b>🔎 Il cherche</b> — toutes les minutes, il regarde les nouveaux tokens (des petites cryptos) qui sortent sur Solana.</div></div>
 <div class="etape"><b class="n">2</b><div><b>⭐ Il note et il vérifie</b> — chaque token reçoit une note sur 100. 🛡 Il écarte les arnaques (« rug » : les créateurs partent avec l'argent).</div></div>
 <div class="etape"><b class="n">3</b><div><b>🎯 Il achète les meilleurs</b> — seulement les tokens notés ⭐ ${r.sel_note_min}/100 ou plus, puis il <b>revend tout seul</b> : tout ${r.top_x?`dès que le prix fait <b>×${String(r.top_x).replace('.',',')}</b> (+${Math.round((r.top_x-1)*100)} %)`:'à ×2 (moitié)'}, ou à −50 % si ça chute.</div></div>
 <div class="etape"><b class="n">4</b><div><b>🧪 Pour l'instant, c'est un test</b> — ${r.achat_reel?'<b class="pos">le robot utilise du vrai argent.</b>':'<b>aucun vrai argent n\'est utilisé</b> : on regarde si la méthode gagne avant de mettre de l\'argent.'}</div></div>
 <details style="margin-top:8px"><summary><b>📖 Les mots à connaître</b></summary><ul class="r" style="color:var(--txt);font-size:13px;line-height:1.55">
  <li><b>Token</b> : une petite crypto, souvent toute nouvelle. Ça peut monter très vite… ou tomber à zéro.</li>
  <li><b>SOL</b> : la monnaie de Solana, avec laquelle on achète les tokens (1 SOL ≈ ${(D.achat.sol||{}).eur?Math.round(D.achat.sol.eur)+' €':'quelques dizaines d\'euros'}).</li>
  <li><b>×1,6</b> : le prix a été multiplié par 1,6, soit +60 %. <b>×0,5</b> = la moitié perdue.</li>
  <li><b>Wallet</b> : un portefeuille. Ici, chaque wallet teste une façon d'acheter ou de revendre.</li>
  <li><b>Fictif / simulation</b> : on fait comme si on achetait, mais sans dépenser d'argent.</li>
  <li><b>Rug</b> : arnaque, les créateurs vident la caisse et le prix s'effondre.</li>
  <li><b>Market cap (valeur)</b> : ce que vaut le token en tout. <b>Liquidité (caisse)</b> : l'argent disponible pour acheter et vendre.</li></ul></details></details>`;
 $('#novD').ontoggle=e=>{if(!e.target.open)localStorage.setItem('nov_vu','1')}}
function rAccueil(){const p=D.passages[0],r=D.reglages;rNovice();rGraph();
 $('#etatRobot').innerHTML=!r.actif?'<div class="banniere ko">⏸ Le robot est en pause (Réglages → Général).</div>':!p?'<div class="banniere ko">Le robot n\'a encore fait aucun passage.</div>':p.erreur?`<div class="banniere ko">⚠️ Le robot a eu un problème ${ilya(p.t)} : ${E(p.erreur)}</div>`:(Date.now()/1000-p.t>1800?`<div class="banniere ko">⚠️ Le robot n'a rien fait depuis ${ilya(p.t)} : il est peut-être arrêté.</div>`:`<div class="banniere ok">✅ Tout marche — le robot a regardé ${p.examines} tokens ${ilya(p.t)}.</div>`);
 const debut=new Date();debut.setHours(0,0,0,0);const auj=D.journal.filter(j=>j.publie&&j.t0*1000>=debut);
 const best=auj.filter(j=>j.p0).sort((a,b)=>b.pmax/b.p0-a.pmax/a.p0)[0];
 let h=`<h2>📅 Aujourd'hui</h2><div class="gros">${auj.length} alerte${auj.length>1?'s':''}</div><div class="mut">${['TOT (<100k)','LANCE','REVEIL'].map(t=>rond(t)+' '+auj.filter(j=>j.tag===t).length+' '+NOMCAT[t]).join(' · ')}</div>`;
 if(best)h+=`<p>Meilleure : <b>${rond(best.tag)} ${E(best.symbol)}</b>, monté jusqu'à <b class="pos">${X(best.pmax/best.p0)}</b></p>`;
 else h+='<p class="mut">Pas encore d\'alerte aujourd\'hui. C\'est normal le matin : la plupart arrivent entre 16 h et 2 h.</p>';
 $('#aujourdhui').innerHTML=h;
 const R=D.robots||{};$('#etatRobot').insertAdjacentHTML('beforeend',`<div class="robots">📡 Radar : ${R.radar_vivants||0} tokens vivants suivis${R.radar_t?' ('+ilya(R.radar_t)+')':''} · ⚡ PumpPortal : ${R.pp_connecte?`connecté, ${R.pp_nouveaux_1h} nouveaux tokens/h, ${R.pp_migrations_3h} lancements en 3 h`:'<span class="neg">déconnecté</span>'}</div>`);
 const S=(D.selection||{}).bilan;$('#miniSel').innerHTML=S?`<h2>🎯 TOP ⭐ · meilleures notes</h2><div class="gros ${S.solde>=S.capital?'pos':'neg'}">${EUR2(S.solde)}</div><div class="mut">parti de ${EUR2(S.capital)} · ${SOLf(S.solde)}</div><p>${S.n?`${S.n} achat${S.n>1?'s':''}${S.ouverts?', '+S.ouverts+' en cours':''}`:'Pas encore d\'achat : il attend un token noté ⭐ 70 ou plus.'}</p><a href="#" data-aller="porte">Voir les wallets →</a>`:'<h2>🎯 TOP ⭐ · meilleures notes</h2><p class="mut">Pas encore démarré.</p>';
 const DJ=D.journal.filter(j=>j.publie).slice(0,5);$('#dernieres').innerHTML='<h2>🔔 Dernières alertes</h2>'+(DJ.length?DJ.map(j=>`<div class="li"><div><div class="nom">${rond(j.tag)} ${E(j.symbol)}${j.note!=null?` <span class="tag ${j.note>=70?'ok':''}">⭐ ${j.note}</span>`:''}</div><div class="det">${ilya(j.t0)}${j.risque?' · ⚠️ risqué':''}</div></div><div class="res">${j.p0&&j.pmax?`<b class="${cx(j.pmax/j.p0)}">${X(j.pmax/j.p0)}</b><div class="det">plus haut</div>`:''}</div></div>`).join(''):'<p class="mut">Pas encore d\'alerte.</p>')+'<a href="#" data-aller="alertes">Toutes les alertes →</a>';
 const W=D.achat.fictif;$('#miniWallet').innerHTML=`<h2>🤖 Robot d'achat</h2><div class="mut" style="margin:-6px 0 4px">${D.reglages.achat_reel?'🟢 vrai argent':'🧪 simulation'}</div><div class="gros ${W.solde>=W.capital?'pos':'neg'}">${SOLf(W.solde)}</div><div class="mut">parti de ${SOLf(W.capital)} · résultat ${SOLf(W.solde-W.capital,1)}${EURf(W.solde-W.capital)}</div><p>${W.n?`${W.gagnants} achat${W.gagnants>1?'s':''} gagnant${W.gagnants>1?'s':''}, ${W.perdants} perdant${W.perdants>1?'s':''}${W.ouvertes?', '+W.ouvertes+' en cours':''}`:'Pas encore d\'achat fictif.'}</p><a href="#" data-aller="robot">Voir le robot →</a>`;
 const V=vivants();$('#enCours').innerHTML='<h2>🔥 Pépites en cours</h2>'+(V.length?V.slice(0,8).map(j=>`<div class="li"><div><div class="nom">${rond(j.tag)} ${E(j.symbol)}</div><div class="det">${quand(j.t0)} · plus haut ${X(j.pmax/j.p0)}</div></div><div class="res"><b class="${cx(j.p_actuel/j.p0)}">${X(j.p_actuel/j.p0)}</b><div class="det">maintenant</div></div></div>`).join(''):'<p class="mut">Aucune alerte encore vivante pour l\'instant.</p>');
 const G=[...D.veille.filter(v=>!(v.p&&(v.pmax||v.p)/v.p>1000)).map(v=>({...v,ic:v.genre==='escalier'?'📶':'🟣'})),...D.tendance.map(v=>({...v,ic:'🟤'}))].sort((a,b)=>b.t-a.t).slice(0,6);
 $('#miniGuet').innerHTML='<details><summary><b>👀 Dernières trouvailles des guetteurs</b> (test)</summary>'+(G.length?G.map(ligneG).join(''):'<p class="mut">Rien pour l\'instant.</p>')+'<a href="#" data-aller="guet">Tout voir →</a></details>';
 $('#bilan').textContent=D.bilan.replace(/<[^>]+>/g,'').replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&quot;/g,'"').replace(/&#x27;/g,"'").replace(/&amp;/g,'&')}
function ligneG(v){const now=v.p_actuel!=null?v.p_actuel:v.p,mx=v.pmax||v.p;if(mx/v.p>1000)return '';const ag=v.age_h>24?` · ⏳ ${Math.round(v.age_h/24)} j`:'';const al=v.alerte?` · <b>alerté ensuite ${X(v.alerte.x)}</b> (${v.alerte.minutes} min après)`:'';const wt=v.w||{};const wl=wt.mise?(wt.ouvert?' · ⏩ acheté, en cours':` · ⏩ <b class="${wt.recu>=wt.mise?'pos':'neg'}">${wt.recu>=wt.mise?'+':'−'}${Math.abs(wt.recu-wt.mise).toFixed(3)} SOL</b>`):(wt.saute?' · ⏩ pas acheté (sécurité)':'');return `<div class="li"><div><div class="nom">${v.ic} ${E(v.symbol||'?')}</div><div class="det">${quand(v.t)}${ag} · plus haut ${X(mx/v.p)}${al}${wl}</div></div><div class="res"><b class="${cx(now/v.p)}">${X(now/v.p)}</b><div class="det">maintenant</div></div></div>`}
function rGuet(){const blocs=[['🟣 Guetteur rapide','Vieux token qui bondit dans les 5 dernières minutes (publié sur Telegram, en test).',D.veille.filter(v=>v.genre!=='escalier'),'🟣'],
 ['📶 Montée en escalier','Vieux token qui monte régulièrement depuis 2 heures (observation : aucun message Telegram).',D.veille.filter(v=>v.genre==='escalier'),'📶'],
 ['🟤 Tendance longue','Token qui monte doucement depuis plusieurs jours, avant l\'explosion (publié sur Telegram, en test).',D.tendance,'🟤'],
 ['⏩ Lancé précoce · wallet test','Token qui aurait été « lancé » avec des seuils plus bas (dès 100 k$), ou token de 1 à 7 jours (⏳). Le ⏩ wallet test l\'achète en fictif s\'il passe la sécurité (tout à ×2, stop −30 %, sinon sortie après 2 h). 🆕 = trouvé seulement par la nouvelle source (en test, jamais publié). « alerté ensuite ×2 » = le vrai robot l\'a alerté plus tard, 2 fois plus cher.',D.precoce||[],'⏩']];
 $('#listeG').innerHTML=blocs.map(([t,d,l,ic])=>{const ok=l.filter(v=>v.p&&(v.pmax||v.p)/v.p>=1.3).length;return `<div class="tok"><h2>${t}</h2><p class="note">${d}</p>${l.length?`<p><b>${l.length}</b> trouvaille${l.length>1?'s':''} · <b class="pos">${ok}</b> sont montées d'au moins +30 % après</p>`+l.map(v=>ligneG({...v,ic:v.src==='nouv'?'🆕':v.src==='radar'?'📡':ic})).join(''):'<p class="mut">Rien trouvé pour l\'instant.</p>'}</div>`}).join('')}
function rWallet(){const A=D.achat,e=A.etat||{},r=D.reglages,W=A[fW],reel=fW==='reel';
 let h='<div class="tok">';
 if(reel){h+=`<h2>👛 Vrai wallet ${r.achat_reel?'<span class="tag ko">MODE RÉEL ACTIVÉ</span>':'<span class="tag">pas encore activé</span>'}</h2>`;
  h+=`<div class="gros">${e.solde!=null?SOLf(e.solde):'?'}</div><div class="mut">solde réel du wallet${e.solde!=null?EURf(e.solde):''} · vérifié ${e.t?ilya(e.t):'?'}</div>`;
  h+=`<p class="note">Adresse (pour y mettre des SOL, et pour le copy trading de tes amis) :<br><code style="word-break:break-all;color:var(--txt)">${E(e.adresse||'?')}</code></p>`;
  if(!r.achat_reel)h+='<div class="aide">Le vrai wallet n\'achète rien tant que « Mode RÉEL » n\'est pas coché dans Réglages → Robot d\'achat. Avant, regarde le wallet fictif : il fait <b>exactement</b> les mêmes achats et ventes, avec les vrais prix.</div>'}
 else{h+=`<h2>🧪 Wallet fictif ${r.achat_reel?'':'<span class="tag ok">actif</span>'}</h2><div class="gros ${W.solde>=W.capital?'pos':'neg'}">${SOLf(W.solde)}</div><div class="mut">soit environ${EURf(W.solde)} · parti de ${SOLf(W.capital)} fictifs</div>
  <div class="aide" style="margin-top:10px">Il fait <b>exactement ce que fera le vrai wallet</b> : il « achète » ${String(r.achat_mise_sol).replace('.',',')} SOL à chaque alerte ${[r.achat_tot&&'🟡 tôt',r.achat_lance&&'🟢 lancé',r.achat_reveil&&'🔵 réveil'].filter(Boolean).join(', ')||'(aucune catégorie cochée !)'}, au vrai prix, et revend avec les mêmes règles (moitié à ×${r.sortie_x}, tout à −${r.sortie_chute} % ou au rug). Aucun argent réel. Quand il gagne régulièrement, on passe le vrai wallet en réel.</div>`}
 if(reel&&!W.n){$('#wallet').innerHTML=h+'</div>';return}
 h+=`<div class="grid" style="margin-top:12px"><div class="card"><div class="k">Résultat total</div><div class="v ${W.ferme+W.ouvert>=0?'pos':'neg'}">${SOLf(W.ferme+W.ouvert,1)}</div><div class="k">${EURf(W.ferme+W.ouvert)}</div></div>
  <div class="card"><div class="k">Aujourd'hui</div><div class="v ${W.jour>=0?'pos':'neg'}">${SOLf(W.jour,1)}</div><div class="k">${EURf(W.jour)}</div></div>
  <div class="card"><div class="k">Achats gagnants</div><div class="v pos">${W.gagnants}</div><div class="k">gains ${SOLf(W.gains,1)}</div></div>
  <div class="card"><div class="k">Achats perdants</div><div class="v neg">${W.perdants}</div><div class="k">pertes ${SOLf(W.pertes,1)}</div></div>
  <div class="card"><div class="k">En cours</div><div class="v">${W.ouvertes}</div><div class="k">valeur ${SOLf(W.ouvert,1)}</div></div></div>`;
 h+=courbe(W)+'</div>';
 h+='<div class="tok"><h2>📜 Tous les achats</h2>'+(W.lignes.length?W.lignes.map(l=>`<div class="li"><div><div class="nom">${rond(l.tag)} ${E(l.symbol)} ${l.ouverte?'<span class="tag w">en cours '+X(l.x)+'</span>':''}</div><div class="det">${quand(l.t)} · misé ${SOLf(l.mise)} · plus haut ${X(l.xmax)}${l.ventes.length?' · '+l.ventes.map(v=>'vendu '+E(v.raison)+' à '+X(v.x)).join(', '):''}</div></div><div class="res"><b class="${l.resultat>=0?'pos':'neg'}">${SOLf(l.resultat,1)}</b><div class="det">${EURf(l.resultat)}</div></div></div>`).join(''):'<p class="mut">Pas encore d\'achat. Il achète dès la prochaine alerte d\'une catégorie cochée.</p>')+'</div>';
 $('#wallet').innerHTML=h}
function courbe(W){const c=W.courbe;if(c.length<2)return '';const w=600,hh=120,v=[0,...c.map(p=>p[1])],mn=Math.min(...v),mx=Math.max(...v),sp=(mx-mn)||1;
 const pts=v.map((y,i)=>`${(i/(v.length-1)*w).toFixed(1)},${(hh-6-(y-mn)/sp*(hh-12)).toFixed(1)}`).join(' '),z=(hh-6-(0-mn)/sp*(hh-12)).toFixed(1);
 return `<p class="k" style="margin:10px 0 2px">Évolution du résultat (achats terminés)</p><svg viewBox="0 0 ${w} ${hh}" style="width:100%;height:120px"><line x1="0" x2="${w}" y1="${z}" y2="${z}" stroke="#3a3f4b" stroke-dasharray="4"/><polyline fill="none" stroke="${v[v.length-1]>=0?'#3ecf8e':'#ff6b6b'}" stroke-width="2.5" points="${pts}"/></svg>`}
function carteToken(t){const ok=!!t.tag;const sec=t.securite;
 return `<div class="tok"><h3>${E(t.symbol)} <span class="tag ${ok?'ok':'ko'}">${ok?'RETENU · '+E(t.tag):'refusé · proche « '+E(t.proche)+' »'}</span>${t.deja?'<span class="tag">déjà annoncé</span>':''}${sec&&sec.ok===false?'<span class="tag ko">bloqué sécurité</span>':''}${t.mode?'<span class="tag w">🔥 mode « '+E(t.mode.mot)+' »</span>':''}${t.attente?'<span class="tag w">'+(t.det_rythme==null?'1re mesure d\'engouement':'pas assez d\'engouement')+'</span>':''}${t.det_rythme!=null&&!t.attente?'<span class="tag">👥 +'+t.det_rythme+'/h</span>':''}</h3>
 <div class="row"><span>Âge <b>${t.age_h.toFixed(1)} h</b></span><span>MC <b>${usd(t.mc)}</b></span><span>Liq <b>${usd(t.liq)}</b></span><span>Vol 24 h <b>${usd(t.vol)}</b></span><span>Achats/ventes <b>${t.b}/${t.s}</b></span><span>1 h ${pct(t.h1p)}</span><span>24 h ${pct(t.h24p)}</span><span>${E(t.dex)}</span><span>${E([...t.socials,...(t.site?['site']:[])].join(', ')||'aucun réseau')}</span></div>
 ${t.raisons.length?`<ul class="r">${t.raisons.map(r=>`<li class="ko">${E(r)}</li>`).join('')}</ul>`:''}
 ${sec?`<ul class="r">${sec.bloque.map(r=>`<li class="ko">🛡 ${E(r)}</li>`).join('')}${sec.alertes.map(r=>`<li>⚠️ ${E(r)}</li>`).join('')}</ul>`:''}
 ${liens(t.addr)}<div class="links"><a href="#" data-sec="${E(t.addr)}">Vérifier la sécurité maintenant</a></div><div id="sec-${E(t.addr)}"></div></div>`}
function rA(){const a=scanLive||D.analyse;if(!a){$('#listeA').innerHTML='<p class="note">Aucune analyse pour l\'instant.</p>';return}
 $('#scanInfo').textContent=(scanLive?'Analyse en direct':'Dernier passage du robot')+' — '+quand(a.t)+' — '+a.tokens.length+' tokens examinés';
 const l=a.tokens.filter(t=>fA==='tous'||(fA==='ok')===!!t.tag);$('#listeA').innerHTML=l.map(carteToken).join('')||'<p class="note">Rien dans ce filtre.</p>'}
function rJ(){const l=D.journal.filter(j=>fJ==='tous'||(fJ==='pub'&&j.publie)||(fJ==='blo'&&!j.publie)||(fJ==='suivi'&&j.publie&&D.maintenant-j.t0<=D.reglages.sortie_jours*86400));
 $('#listeJ').innerHTML=l.map(j=>{const mx=j.p0?j.pmax/j.p0:null,nw=j.p0&&j.p_actuel!=null?j.p_actuel/j.p0:null,so=(j.sorties||[]).filter(s=>!s.muet);
 return `<div class="tok"><h3>${rond(j.tag)} ${E(j.symbol)} <span class="tag">${E(NOMCAT[j.tag]||j.tag)}</span>${j.publie?'':'<span class="tag ko">🛡 bloqué</span>'}</h3>
 <div class="mut" style="font-size:13px">${quand(j.t0)} · valait ${usd(j.mc0)} à l'alerte</div>
 <div class="duo" style="margin:8px 0 0;grid-template-columns:1fr 1fr"><div><div class="k">Plus haut</div><div class="moyen ${cx(mx)}">${X(mx)}</div></div><div><div class="k">Maintenant</div><div class="moyen ${cx(nw)}">${X(nw)}</div></div></div>${jaugeX(nw)}
 ${so.length?`<div class="row" style="margin-top:6px">${so.map(s=>`<span class="tag ${s.genre==='rug'||s.genre==='chute'?'ko':s.genre==='retombe'?'w':'ok'}">${s.genre==='rug'?'🟥 rug':s.genre==='chute'?'🟥 chute':s.genre==='retombe'?'🟧 retombé':'🟩 ×'+E(s.genre)} · ${quand(s.t)}</span>`).join('')}</div>`:''}
 <details><summary>Plus de détails</summary><div class="row"><span>après 1 h ${xf(j,'p1h')}</span><span>6 h ${xf(j,'p6h')}</span><span>24 h ${xf(j,'p24h')}</span></div>
 ${(j.bloque||[]).length||(j.alertes||[]).length?`<ul class="r">${(j.bloque||[]).map(r=>`<li class="ko">🛡 ${E(r)}</li>`).join('')}${(j.alertes||[]).map(r=>`<li>⚠️ ${E(r)}</li>`).join('')}</ul>`:''}
 ${j.analyse?`<p>🔬 Analyse : <b>${j.analyse.note}/10</b> — ${E(j.analyse.verdict)}</p>${blocAna(j.analyse)}`:''}</details>
 ${liens(j.addr)}</div>`}).join('')||'<p class="note">Rien ici pour l\'instant. Le robot ne publie que les tokens qui passent tous les critères : il peut rester silencieux pendant des heures.</p>'}
function blocAna(a){return `${a.forts.length?`<ul class="r">${a.forts.map(x=>`<li class="pos">✅ ${E(x)}</li>`).join('')}</ul>`:''}${a.faibles.length?`<ul class="r">${a.faibles.map(x=>`<li class="ko">❌ ${E(x)}</li>`).join('')}</ul>`:''}
 ${a.sections.map(([t,l])=>`<p style="margin:.6em 0 .2em"><b>${E(t)}</b></p><ul class="r" style="color:var(--txt)">${l.map(x=>`<li>${E(x)}</li>`).join('')}</ul>`).join('')}
 <p class="note">Liens déclarés par le créateur, non vérifiés par DexScreener. Non lu : ${E(a.limites.join(' ; '))}. Ce n'est pas un conseil d'achat.</p>`}
function carteAna(a){return `<div class="tok"><h3>${E(a.symbol)} <span class="tag ${a.note>=7?'ok':a.note>=4?'w':'ko'}">${a.note}/10</span></h3><p><b>${E(a.verdict)}</b></p>${blocAna(a)}${liens(a.addr)}</div>`}
function rRg(){$('#listeRg').innerHTML=D.regles.map(([t,l])=>`<div class="tok"><h3>${E(t)}</h3><ul class="r" style="color:var(--txt)">${l.map(x=>`<li>${E(x.replace(/^• /,''))}</li>`).join('')}</ul></div>`).join('')}
function rP(){$('#listeP').innerHTML=D.passages.map(p=>`<tr><td>${quand(p.t)}</td><td>${p.examines}</td><td>${p.candidats}</td><td>${p.publies}</td><td>${p.bloques}</td><td>${p.erreur?`<span class="neg">${E(p.erreur)}</span>`:p.pause?'<span class="mut">pause</span>':'<span class="pos">OK</span>'}</td></tr>`).join('')}
const SECR=[
 {ic:'⚙️',t:'Général',d:'L\'interrupteur principal des alertes et l\'heure du bilan.',b:[{k:[
  ['actif','Robot des alertes allumé','Non = pause complète : plus aucune alerte dans le groupe Telegram.'],
  ['bilan_heure','Heure du bilan du jour','Le robot envoie son résumé de la journée à cette heure (heure de Paris).','h'],
  ['lecture_claude','Autoriser Claude à lire les résultats','Lecture seule : Claude peut analyser, mais ne peut rien modifier ni acheter.']]}]},
 {ic:'🤖',t:'Robot d\'achat (ton wallet)',d:'Le robot qui achète et revend tout seul. Il copie le wallet 🎯 TOP.',ouvert:1,b:[
  {t:'Marche / arrêt',k:[
   ['achat_actif','Robot d\'achat allumé','Non = il n\'achète plus rien, mais il revend quand même ce qu\'il a déjà.'],
   ['achat_reel','Vrai argent ou simulation',''],
   ['achat_top','Copier le wallet 🎯 TOP','Oui (conseillé) : il achète exactement ce que le 🎯 TOP achète. Non : il achète les alertes choisies tout en bas de ce bloc.']]},
  {t:'Combien il met',k:[
   ['achat_mise_sol','Mise par achat','Ce qu\'il dépense pour chaque token acheté.','SOL'],
   ['achat_max_ouverts','Tokens gardés en même temps, au maximum','Quand il en a déjà autant, il attend d\'en revendre un.',''],
   ['achat_max_jour','Achats par jour, au maximum','1000 = pas de limite.',''],
   ['achat_perte_max_jour','Arrêt si la journée perd plus de','Au-delà de cette perte, il n\'achète plus jusqu\'au lendemain (il revend quand même).','SOL'],
   ['achat_capital_fictif','Argent de départ en simulation','Sert seulement à calculer le solde quand il est en simulation.','SOL']]},
  {t:'Sécurité des ordres',k:[
   ['achat_slippage','Écart de prix accepté','Si le prix bouge plus que ça pendant l\'achat ou la vente, l\'ordre est annulé.','%'],
   ['achat_impact_max','Ne pas acheter si notre achat ferait monter le prix de plus de','Évite les tokens où il y a trop peu d\'argent en caisse.','%'],
   ['achat_ecart_max','Ne pas acheter si le vrai prix a déjà monté de plus de','Juste avant d\'acheter, le robot demande le vrai prix à Jupiter. Si le token est déjà parti trop haut depuis qu\'il a été choisi, il n\'achète pas : on évite d\'acheter le haut de la vague.','%']]},
  {t:'Seulement si « Copier le wallet 🎯 TOP » est sur Non',k:[
   ['achat_lance','Acheter les alertes 🟢 « lancé »',''],
   ['achat_reveil','Acheter les alertes 🔵 « réveil »',''],
   ['achat_tot','Acheter les alertes 🟡 « tôt »','']]}]},
 {ic:'🎯',t:'Wallet TOP (ce que le robot copie)',d:'Le wallet fictif qui choisit les meilleurs tokens, et comment il les revend.',b:[
  {t:'Ce qu\'il achète',k:[
   ['sel_actif','Wallet 🎯 TOP allumé','Il achète seulement les tokens les mieux notés ⭐ et l\'annonce sur Telegram.'],
   ['sel_note_min','Note minimum pour acheter','Chaque token reçoit une note ⭐ sur 100. En dessous de ce chiffre, il n\'achète pas.','/100'],
   ['sel_max','Achats en cours en même temps, au maximum','',''],
   ['sel_mise','Mise par achat (fictive)','','SOL'],
   ['sel_capital_eur','Argent de départ (fictif)','','€']]},
  {t:'Quand il revend',k:[
   ['top_x','Revendre TOUT quand le prix est multiplié par','1,6 = +60 %. Mettre 0 pour revenir à l\'ancienne règle (moitié à ×2, puis le reste quand ça redescend).','×'],
   ['top_recul','Ancienne règle : revendre le reste si le prix recule de','Sert seulement si le réglage juste au-dessus est à 0.','%']]},
  {t:'🪜 Tokens « escalier »',d:'Des tokens qui montent lentement et régulièrement, poussés par un robot.',k:[
   ['esc_actif','Repérer les tokens « escalier »','⚠️ Cet interrupteur sert à 2 choses : le 🎯 TOP peut les acheter (même si l\'anti-rug liquidité les bloquerait), et le guetteur les note en observation.'],
   ['esc_x','Escalier : revendre tout à','','×'],
   ['esc_tx_min','Escalier : au moins ce nombre de transactions sur 24 h','',''],
   ['esc_tx_usd_max','Escalier : transactions minuscules, en moyenne moins de','','$'],
   ['esc_age_min','Escalier : token âgé d\'au moins','Les jeunes tokens avec le même profil se sont effondrés.','min']]}]},
 {ic:'🛡',t:'Protection contre les arnaques',d:'Ce qui empêche d\'acheter un token piégé (« rug » : les créateurs partent avec la caisse).',b:[
  {t:'Anti-rug (🎯 TOP et robot)',k:[
   ['antirug_actif','Anti-rug actif','Oui = le 🎯 TOP et le robot n\'achètent pas un token jugé dangereux. Non = ils achètent quand même et préviennent seulement.'],
   ['antirug_seuil','Dangereux si un groupe de wallets liés détient au moins','Ces « initiés » peuvent tout revendre d\'un coup.','%'],
   ['antirug_liq','Dangereux si la caisse (liquidité) est sous','Un token tout juste arrivé qui n\'a pas encore monté s\'effondre très souvent.','$'],
   ['antirug_age_min','Dangereux s\'il est arrivé sur PumpSwap depuis moins de','','min']]},
  {t:'Contrôle Rugcheck (toutes les alertes)',d:'Rugcheck regarde qui possède le token.',k:[
   ['sec_actif','Contrôle Rugcheck actif',''],
   ['sec_top10_max','Les 10 plus gros détenteurs ont au maximum','Au-dessus : trop concentré, un seul gros vendeur peut faire chuter le prix.','%'],
   ['tot_top10_max','Tokens 🟡 tôt : limite tolérée (alerte marquée ⚠️ RISQUÉ)','Entre la limite normale et celle-ci, l\'alerte part quand même avec un avertissement.','%'],
   ['sec_max1','Un seul wallet a au maximum','','%'],
   ['sec_createur_max','Le créateur garde au maximum','','%'],
   ['sec_inities_alerte','Avertir si les réseaux d\'initiés dépassent','','%'],
   ['sec_secours','Si Rugcheck n\'a pas encore analysé le token : contrôle simplifié','Il attend un peu, puis vérifie avec GeckoTerminal.'],
   ['sec_attente_min','Attente maximum de Rugcheck','','min'],
   ['sec_bloquer_si_indispo','Bloquer si Rugcheck ne répond pas','']]},
  {t:'Copies et faux volumes',k:[
   ['copie_bloquer','Bloquer les copies','Un token qui reprend le nom d\'un token plus ancien et plus gros.'],
   ['copie_jours','Copie : comparer aux alertes des derniers','','jours'],
   ['copie_ratio','Copie : le vrai doit valoir au moins','','×'],
   ['mc_liq_max','Valeur / caisse au maximum','Au-delà, le prix est trop facile à manipuler.','×'],
   ['vol_liq_max','Volume / caisse au maximum','Au-delà, c\'est souvent du faux volume fait par des robots.','×']]}]},
 {ic:'🔔',t:'Alertes publiées dans le groupe',d:'Les 3 familles de tokens annoncées sur Telegram, et leurs conditions.',b:[
  {t:'🟡 Tokens « tôt » — tout nouveaux, moins de 100 k$',k:[
   ['tot_actif','Alertes « tôt » allumées',''],
   ['tot_age_max_h','Âge maximum','','h'],
   ['tot_mc_min','Valeur minimum (market cap)','','$'],
   ['tot_mc_max','Valeur maximum (market cap)','','$'],
   ['tot_liq_min','Caisse minimum (liquidité)','','$'],
   ['tot_tx_min','Transactions minimum sur 24 h','',''],
   ['tot_ratio_achats','Achats / ventes minimum','1,2 = 20 % d\'achats en plus que de ventes.','×'],
   ['tot_hausse_1h','Exiger un prix en hausse sur 1 h',''],
   ['tot_x_et_tg','Exiger un compte X + un Telegram ou un site','']]},
  {t:'🟢 Tokens « lancés » — jeunes qui décollent déjà',k:[
   ['lance_actif','Alertes « lancé » allumées',''],
   ['lance_age_max_h','Âge maximum','168 h = 7 jours.','h'],
   ['lance_mc_min','Valeur minimum (market cap)','','$'],
   ['lance_mc_max','Valeur maximum (market cap)','','$'],
   ['lance_liq_min','Caisse minimum (liquidité)','','$'],
   ['lance_vol_min','Volume minimum sur 24 h','','$'],
   ['lance_tx_min','Transactions minimum sur 24 h','',''],
   ['lance_hausse_1h','Exiger un prix en hausse sur 1 h','']]},
  {t:'🔵 « Réveil » — vieux tokens qui repartent d\'un coup',k:[
   ['reveil_actif','Alertes « réveil » allumées',''],
   ['reveil_age_min_j','Âge minimum','','jours'],
   ['reveil_mc_min','Valeur minimum (market cap)','','$'],
   ['reveil_mc_max','Valeur maximum (market cap)','','$'],
   ['reveil_liq_min','Caisse minimum (liquidité)','','$'],
   ['reveil_vol1h_min','Volume minimum sur la dernière heure','','$'],
   ['reveil_pic','Volume de la dernière heure : au moins … fois une heure normale','','×'],
   ['reveil_hausse_1h','Hausse du prix minimum sur 1 h','','%']]},
  {t:'Conditions en plus',k:[
   ['det_actif','Exiger beaucoup de nouveaux détenteurs',''],
   ['det_par_heure_min','Nouveaux détenteurs par heure, au minimum','',''],
   ['ana_actif','Envoyer l\'analyse complète sous chaque alerte','']]}]},
 {ic:'🚪',t:'Alertes de sortie',d:'Le robot prévient le groupe quand il faut penser à revendre.',b:[{k:[
  ['sortie_actif','Alertes de sortie allumées',''],
  ['sortie_x','Prévenir quand le prix est multiplié par','','×'],
  ['sortie_chute','Prévenir si le prix chute de','Depuis le moment de l\'alerte.','%'],
  ['sortie_rug','Rug : prévenir si la caisse baisse de','','%'],
  ['sortie_jours','Surveiller les tokens pendant','','jours']]}]},
 {ic:'📡',t:'Sources de tokens',d:'Où le robot va chercher les nouveaux tokens.',av:1,b:[
  {t:'📡 Radar pump.fun',d:'Il note chaque token qui sort de pump.fun (environ 1 500 par jour).',k:[
   ['radar_actif','Radar allumé',''],
   ['radar_pumpportal','Recevoir les tokens en direct (PumpPortal, gratuit)',''],
   ['radar_publier','Publier les alertes trouvées par le radar','Non = test seulement, rien n\'est publié dans le groupe.'],
   ['radar_pages','Pages de nouveaux tokens lues par minute','20 tokens par page.',''],
   ['radar_mc_min','Valeur minimum pour rester suivi','','$'],
   ['radar_liq_min','Caisse minimum pour rester suivi','','$'],
   ['radar_verif_max','Tokens revérifiés au maximum par minute','',''],
   ['radar_max_scan','Tokens examinés au maximum par passage','','']]},
  {t:'🆕 Nouvelle source (GeckoTerminal)',k:[
   ['nouv_actif','Nouvelle source allumée','Ses tokens ne sont jamais publiés : seuls les wallets fictifs les achètent.'],
   ['nouv_minutes','Relire les listes toutes les','','min']]},
  {t:'🔭 Exploration (wallets fictifs seulement)',k:[
   ['explo_actif','Exploration allumée','Achète aussi en fictif les jeunes tokens sans réseaux sociaux.'],
   ['explo_mc_max','Valeur maximum','','$']]}]},
 {ic:'🔬',t:'Tests et observations',d:'Des essais pour trouver de meilleures règles. Rien n\'est acheté avec du vrai argent.',av:1,b:[
  {t:'⏩ Entrer plus tôt',k:[
   ['precoce_actif','Test « entrer plus tôt » allumé','Note les tokens qui seraient « lancés » avec des seuils un peu plus bas.'],
   ['precoce_age_max_j','Âge maximum','','jours'],
   ['precoce_mc_min','Valeur minimum','','$'],
   ['precoce_vol_min','Volume minimum sur 24 h','','$'],
   ['precoce_tx_min','Transactions minimum sur 24 h','',''],
   ['precoce_wallet','⏩ Wallet test : acheter ces tokens (fictif) et l\'annoncer',''],
   ['precoce_w_mise','⏩ Wallet test : mise par achat','','SOL'],
   ['precoce_w_objectif','⏩ Wallet test : tout revendre à','','×'],
   ['precoce_w_stop','⏩ Wallet test : tout revendre s\'il perd','','%'],
   ['precoce_w_temps_h','⏩ Wallet test : sinon tout revendre au bout de','','h'],
   ['tot_7','Les wallets de revente achètent aussi ces tokens (fictif)',''],
   ['radar_7','Les wallets de revente achètent aussi les tokens du radar (fictif)','']]},
  {t:'🟣 Réveil rapide (toutes les minutes)',k:[
   ['veille_actif','Guetteur allumé',''],
   ['veille_telegram','Publier ses repérages en violet 🟣 (marqués « test »)',''],
   ['veille_hausse_5m','Hausse minimum sur 5 min','','%'],
   ['veille_vol5m_min','Volume minimum sur 5 min','','$'],
   ['veille_pic','Volume 5 min : au moins … fois la normale','','×']]},
  {t:'📶 Montée en escalier (observation)',d:'L\'interrupteur est dans 🎯 Wallet TOP › Tokens « escalier ».',k:[
   ['esc_hausse_2h','Hausse minimum sur 2 h','','%'],
   ['esc_x_max','Au-delà de … sur 2 h : trop tard','','×'],
   ['esc_vol1h_min','Volume minimum sur 1 h','','$']]},
  {t:'🟤 Tendance longue (toutes les heures)',k:[
   ['tendance_actif','Guetteur longue durée allumé','Vieux tokens qui montent doucement depuis plusieurs jours.'],
   ['tendance_telegram','Publier ses repérages en marron 🟤 (marqués « test »)',''],
   ['tendance_vol_x','Volume des 3 derniers jours : au moins … fois l\'habitude','','×'],
   ['tendance_vol_min','Volume moyen minimum par jour','','$'],
   ['tendance_hausse','Hausse minimum depuis le creux des 10 derniers jours','','%'],
   ['tendance_hausse_max','Hausse maximum depuis le creux (au-delà : trop tard)','','%'],
   ['tendance_saut_max','Pas de jour à plus de … sur les 5 derniers jours','','%']]}]},
 {ic:'🏆',t:'Wallets fictifs de test',d:'Les wallets qui testent différentes façons de revendre, sans vrai argent.',av:1,b:[
  {t:'Wallets éteints',d:'Oui = le wallet n\'achète plus. Ses anciens achats restent visibles.',k:[
   ['eteint_actuelle','Éteindre 1️⃣ Actuelle',''],['eteint_x1_13','Éteindre 2️⃣ Revente ×1 dès ×1,3',''],['eteint_x1_15','Éteindre 3️⃣ Revente ×1 dès ×1,5',''],
   ['eteint_temps1h','Éteindre 4️⃣ Actuelle + sortie 1 h',''],['eteint_x2_2h','Éteindre 5️⃣ Tout à ×2 + sortie 2 h',''],['eteint_petits','Éteindre 6️⃣ Petits gains ×1,3',''],['eteint_x15_1h','Éteindre 7️⃣ Tout à ×1,5 + sortie 1 h','']]},
  {t:'Argent fictif',k:[
   ['test_capital','Argent de départ de chaque wallet de test','','SOL'],
   ['test_mise','Mise par achat des wallets de test','','SOL'],
   ['methodes_telegram','Messages Telegram des wallets de test','Achats, ventes et classement.']]},
  {t:'Entraînement à 5 € par alerte',k:[
   ['entr_actif','Bilan du jour du portefeuille d\'entraînement',''],
   ['entr_mise','Mise fictive par alerte','','€'],
   ['entr_frais_pct','Frais simulés par achat ou vente','Échange + écart de prix.','%'],
   ['entr_frais_fixe','Frais fixes simulés par opération','Frais du réseau Solana.','€']]}]},
 {ic:'💬',t:'Telegram et affichage',d:'Ce que le robot écrit dans le groupe.',av:1,b:[{k:[
  ['maj_message','Annoncer chaque mise à jour du robot',''],
  ['tg_fond_image','Vrai fond de couleur sur les messages','Une image de couleur au-dessus du texte (jaune, vert, bleu, rouge…). Décoché : petite bande de 3 carrés.'],
  ['cadre_couleur','Messages du robot dans un cadre coloré','Pour les distinguer des messages des membres.'],
  ['tableau_actif','Message épinglé « Pépites en cours »','Mis à jour toutes les minutes.'],
  ['bouton_achat','Bouton « Acheter sur Jupiter » sous chaque alerte','Chacun achète avec son propre wallet.'],
  ['tg_tests_detail','Messages de test un par un','Non = un seul résumé de temps en temps.'],
  ['tg_resume_min','Résumé des tests toutes les','','min']]}]}
];
const fmtR=(v,u)=>{if(typeof v==='boolean')return v?'Oui':'Non';const n=Number(v);const s=isFinite(n)?n.toLocaleString('fr-FR',{maximumFractionDigits:3}):String(v);return u?(u==='×'?'×'+s:u==='/100'?s+'/100':s+' '+u):s};
const egalR=(a,b)=>typeof b==='boolean'?!!a===b:Number(a)===Number(b);
let filtreR='';
function ligneR([k,ti,ex,u]){const s=D.schema[k];if(!s)return '';const v=D.reglages[k],pat=patron(),bool=typeof s.defaut==='boolean';
 if(k==='achat_reel')return `<div class="rg" data-k="${k}" data-txt="vrai argent simulation reel réel"><div class="rg-t"><div class="rg-n">${ti}</div><div class="rg-d">Se change seulement avec le bouton de la page <a href="#" data-aller="robot">🤖 Robot</a> : c'est plus sûr.</div></div><div class="rg-c"><span class="tag ${v?'ok':''}" style="font-size:13px;padding:5px 10px">${v?'🟢 VRAI ARGENT':'🧪 Simulation'}</span></div></div>`;
 const ctrl=bool?`<label class="sw"><input type="checkbox" id="r_${k}" data-k="${k}" ${v?'checked':''} ${pat?'':'disabled'}><i></i><em>${v?'Oui':'Non'}</em></label>`
  :`<div class="num"><input type="number" inputmode="decimal" step="any" id="r_${k}" data-k="${k}" value="${v}" ${pat?'':'readonly'}>${u?`<b>${E(u)}</b>`:''}</div><div class="rg-f"></div>`;
 const txt=(ti+' '+ex+' '+s.libelle).toLowerCase().replace(/<[^>]*>/g,'');
 return `<div class="rg" data-k="${k}" data-u="${E(u||'')}" data-txt="${E(txt)}"><div class="rg-t"><div class="rg-n">${ti||E(s.libelle)}</div>${ex?`<div class="rg-d">${ex}</div>`:''}<div class="rg-o">D'origine : <b>${fmtR(s.defaut,u)}</b><span class="dif"> · <span class="tag w">changé</span> <a href="#" data-orig="${k}">↺ remettre</a></span></div></div><div class="rg-c">${ctrl}</div></div>`}
function rR(){const vus=new Set(),r=D.reglages,pat=patron();
 const L=SECR.map(S=>{S.b.forEach(b=>b.k.forEach(x=>vus.add(x[0])));return S});
 const reste=Object.keys(D.schema).filter(k=>!vus.has(k));
 const secs=reste.length?L.concat([{ic:'📦',t:'Autres réglages',d:'',av:1,b:[{k:reste.map(k=>[k,'',''])}]}]):L;
 const oui=k=>r[k]?'<b class="pos">oui</b>':'<b class="neg">non</b>';
 const resume=`<div class="tok rres"><h2 style="margin-top:0">📋 En ce moment</h2><ul>
  <li>🔔 Alertes : ${r.actif?'<b class="pos">allumées</b>':'<b class="neg">en pause</b>'} — 🟡 tôt ${oui('tot_actif')}, 🟢 lancé ${oui('lance_actif')}, 🔵 réveil ${oui('reveil_actif')}</li>
  <li>🤖 Robot d'achat : ${r.achat_actif?'<b class="pos">allumé</b>':'<b class="neg">éteint</b>'}, ${r.achat_reel?'<b class="pos">🟢 vrai argent</b>':'<b>🧪 simulation</b> (aucun vrai argent)'}, ${fmtR(r.achat_mise_sol,'SOL')} par achat${r.achat_top?', copie le 🎯 TOP':''}</li>
  <li>🎯 Revente : ${r.top_x?`tout à <b>×${fmtR(r.top_x)}</b>`:'ancienne règle (moitié à ×2)'} · stop à −50 %</li>
  <li>🛡 Anti-rug : ${r.antirug_actif?'<b class="pos">actif</b>':'<b class="neg">coupé</b>'} · Rugcheck ${r.sec_actif?'<b class="pos">actif</b>':'<b class="neg">coupé</b>'}</li></ul></div>`;
 $('#formR').className=pat?'':'lect';
 $('#formR').innerHTML=resume+`<div class="aide">Les réglages sont rangés <b>du plus important au plus technique</b>. Touche une rubrique pour l'ouvrir. Rien ne change tant que tu n'appuies pas sur <b>Enregistrer</b>. Sous chaque réglage, sa valeur d'origine.</div>
  <input id="chR" type="search" placeholder="🔍 Chercher un réglage (ex : mise, rug, ×1,6…)" value="${E(filtreR)}">`
  +secs.map((S,i)=>`${S.av&&!(secs[i-1]||{}).av?'<h2 class="grp">🔧 Réglages avancés</h2>':''}<details class="rsec" ${S.ouvert?'open':''}><summary><span class="ric">${S.ic}</span><span class="rtx"><b>${E(S.t)}</b><small>${E(S.d)}</small></span><span class="rnb"></span></summary><div class="rcorps">`
   +S.b.map(b=>`${b.t?`<div class="rbt">${E(b.t)}</div>`:''}${b.d?`<div class="rbd">${E(b.d)}</div>`:''}${b.k.map(ligneR).join('')}`).join('')+'</div></details>').join('')
  +'<p class="mut" id="rVide" style="display:none">Aucun réglage ne correspond.</p>';
 $('#chR').oninput=e=>{filtreR=e.target.value;filtrerR()};majR();if(filtreR)filtrerR()}
function filtrerR(){const q=filtreR.trim().toLowerCase().replace(',', '.');let n=0;
 document.querySelectorAll('#formR .rsec').forEach(d=>{let m=0;d.querySelectorAll('.rg').forEach(g=>{const ok=!q||g.dataset.txt.replace(/,/g,'.').includes(q);g.style.display=ok?'':'none';m+=ok});
  d.querySelectorAll('.rbt,.rbd').forEach(x=>x.style.display=q?'none':'');d.style.display=m?'':'none';if(q)d.open=m>0;n+=m});
 $('#rVide').style.display=n?'none':''}
function valR(el){return el.type==='checkbox'?el.checked:el.value}
function majR(){let ch=0;document.querySelectorAll('#formR .rsec').forEach(d=>{let dif=0;
  d.querySelectorAll('.rg').forEach(g=>{const k=g.dataset.k,el=$('#r_'+k);if(!el)return;const v=valR(el),s=D.schema[k];
   g.classList.toggle('chg',!egalR(v,s.defaut));g.classList.toggle('enc',!egalR(v,D.reglages[k]));if(!egalR(v,s.defaut))dif++;if(!egalR(v,D.reglages[k]))ch++;
   if(el.type==='checkbox')g.querySelector('em').textContent=el.checked?'Oui':'Non';
   else{const f=g.querySelector('.rg-f'),n=Number(el.value);f.textContent=el.value!==''&&isFinite(n)&&Math.abs(n)>=10000?'= '+fmtR(n,g.dataset.u):''}});
  d.querySelector('.rnb').innerHTML=dif?`<span class="tag w">${dif} changé${dif>1?'s':''}</span>`:''});
 const b=$('#barR');b.classList.toggle('cache',!ch||!patron());$('#barRn').textContent=ch+' changement'+(ch>1?'s':'')+' pas encore enregistré'+(ch>1?'s':'')}
document.addEventListener('input',e=>{if(e.target.closest('#formR')&&e.target.dataset.k)majR()});
document.addEventListener('change',e=>{if(e.target.closest('#formR')&&e.target.dataset.k)majR()});
document.addEventListener('click',e=>{const a=e.target.closest('[data-orig]');if(!a)return;e.preventDefault();if(!patron())return;const k=a.dataset.orig,el=$('#r_'+k),d=D.schema[k].defaut;
 if(el.type==='checkbox')el.checked=d;else el.value=d;majR()});
function valeursR(){const o={};for(const k of Object.keys(D.schema)){const el=$('#r_'+k);o[k]=el?valR(el):D.reglages[k]}return o}
let formPret=false;async function charger(){const premier=!D;D=await api('/api/etat');
 $('#moiNom').textContent=D.moi.nom;$('#moiRole').textContent=D.moi.role;$('#moiRole').className='tag '+(patron()?'ok':'');
 $('#blocUsers').classList.toggle('cache',!patron());['#saveR','#resetR'].forEach(i=>$(i).classList.toggle('cache',!patron()));
 if(!patron())$('#msgR').innerHTML='<div class="msg ko">👀 Lecture seule : tu vois les réglages mais tu ne peux pas les changer.</div>';$('#noteR').textContent=patron()?'Les nouveaux réglages s\'appliquent au prochain passage du robot (moins d\'une minute).':'Lecture seule : ton compte peut voir les réglages mais pas les changer.';
 $('#majP').textContent='🔄 Mis à jour à '+new Date().toLocaleTimeString('fr-FR')+' (toutes les minutes, et quand tu reviens sur la page)';
 rAccueil();rServeur();rRobot();rWallets();rWallet();rGuet();rA();rJ();rP();rRg();if(!formPret){rR();formPret=true}if(premier)chargerU()}
$('#anaBtn').onclick=async()=>{const b=$('#anaBtn'),d=$('#anaRes');b.disabled=true;d.innerHTML='<p class="note">Analyse en cours (10 à 30 secondes)…</p>';
 try{d.innerHTML=carteAna(await api('/api/analyse',{addr:$('#anaAddr').value}))}catch(x){d.innerHTML=`<p class="neg">${E(x.erreur||'Erreur')}</p>`}b.disabled=false};
$('#scanBtn').onclick=async()=>{const b=$('#scanBtn');b.disabled=true;b.textContent='Analyse en cours…';try{scanLive=await api('/api/scanner',{});rA()}catch(e){$('#scanInfo').textContent=e.erreur||'Erreur'}b.disabled=false;b.textContent='Scanner maintenant'};
document.addEventListener('click',async e=>{const a=e.target.closest('[data-sec]');if(!a)return;e.preventDefault();const d=$('#sec-'+CSS.escape(a.dataset.sec));d.innerHTML='<p class="note">Vérification…</p>';
 try{const s=await api('/api/securite',{addr:a.dataset.sec});const i=s.infos||{};d.innerHTML=`<ul class="r">${s.ok===false?'<li class="ko"><b>BLOQUÉ</b></li>':s.ok===null?'<li>Rugcheck indisponible</li>':'<li class="pos">Sécurité OK</li>'}${s.bloque.map(r=>`<li class="ko">🛡 ${E(r)}</li>`).join('')}${s.alertes.map(r=>`<li>⚠️ ${E(r)}</li>`).join('')}${i.top10!=null?`<li>Top 10 : ${i.top10} % · créateur : ${i.createur} % · initiés : ${i.inities} % · détenteurs : ${i.detenteurs} · LP verrouillée : ${i.lp_verrou} %</li>`:''}</ul>`}catch(x){d.innerHTML=`<p class="neg">${E(x.erreur||'Erreur')}</p>`}});
async function sauver(body,txt){try{const r=await api('/api/reglages',body);D.reglages=r.reglages;rR();$('#msgR').innerHTML=`<div class="msg ok">${txt}</div>`}catch(e){$('#msgR').innerHTML=`<div class="msg ko">${(e.erreurs||[e.erreur||'Erreur']).map(E).join('<br>')}</div>`}window.scrollTo(0,0)}
$('#saveR').onclick=()=>sauver(valeursR(),'✅ Réglages enregistrés. Ils s\'appliquent au prochain passage du robot.');
$('#saveR2').onclick=()=>$('#saveR').click();$('#annR').onclick=()=>rR();
$('#resetR').onclick=()=>{if(confirm('Remettre tous les réglages d\'origine ?'))sauver({reinitialiser:true},'✅ Réglages d\'origine remis.')};
api('/api/moi').then(entrer).catch(e=>{if(!e||!('code_actif' in e)){$('#login').classList.remove('cache');msg('#msgL',false,'Le tableau de bord ne répond pas.')}});
setInterval(()=>{if(D)charger().catch(()=>{})},60000);
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&D)charger().catch(()=>{})});
window.addEventListener('pageshow',e=>{if(e.persisted&&D)charger().catch(()=>{})});
const EUR2=s=>{const e=(D.achat.sol||{}).eur;return e?(s*e).toFixed(2).replace('.',',')+' €':SOLf(s)};
function rHisto(){const OK=new Set((D.classement||[]).filter(w=>w.groupe==='argent'||w.groupe==='test').map(w=>w.nom));const H=(D.historique||[]).filter(m=>OK.has(m.w)).slice().reverse();const sg=v=>(v>0?'+':v<0?'−':'')+Math.abs(v).toFixed(3).replace('.',',');
 const hm=t=>new Date(t*1000).toLocaleTimeString('fr-FR',{hour:'2-digit',minute:'2-digit'});
 const jour=t=>new Date(t*1000).toLocaleDateString('fr-FR',{weekday:'long',day:'numeric',month:'long'});
 const COUL=['#6cb6ff','#f69d50','#c297ff','#57ab5a','#e5534b','#daaa3f','#39c5cf','#ff80c0','#96d0ff','#b4f0a0'];
 const coul=s=>{let h=0;for(const ch of String(s))h=(h*31+ch.codePointAt(0))>>>0;return COUL[h%COUL.length]};
 let dj='';const ligne=m=>{let h='';const d=jour(m.t);if(d!==dj){dj=d;h+=`<div class="jr">— ${E(d)} —</div>`}
  const tok=m.url?`<a href="${E(m.url)}" target="_blank" rel="noopener"><b>${E(m.s||'?')}</b></a>`:`<b>${E(m.s||'?')}</b>`;
  let msg;if(m.g==='achat')msg=`🛒 achète ${tok} · ${SOLf(m.sol||0)}`;
  else if(m.res!=null)msg=`${m.res>=0?'🟩':'🟥'} vend ${tok} à ${X(m.x)} → <b class="${m.res>=0?'pos':'neg'}">${sg(m.res)} SOL</b>${m.pq?' <span class="mut">('+E(m.pq)+')</span>':''}`;
  else msg=`🟨 vend une partie de ${tok} à ${X(m.x)}${m.pq?' <span class="mut">('+E(m.pq)+')</span>':''}`;
  return h+`<div class="cl1"><span class="hr">${hm(m.t)}</span> <b style="color:${coul(m.w)}">${E(m.w)}</b> : ${msg}</div>`};
 const box=$('#fil'),bas=!box||box.scrollHeight-box.scrollTop-box.clientHeight<40,pos=box?box.scrollTop:0;
 const ach=H.filter(m=>m.g==='achat'&&m.t>Date.now()/1000-86400).length,fins=H.filter(m=>m.res!=null&&m.t>Date.now()/1000-86400),res=fins.reduce((a,m)=>a+m.res,0);
 $('#histo').innerHTML=`<h2>💬 Le fil des wallets</h2><div class="q mut" style="margin-bottom:8px">Sur 24 h : 🛒 ${ach} achats · ${fins.length} ventes finies → <b class="${res>=0?'pos':'neg'}">${sg(res)} SOL</b> · le plus récent en bas</div>`
  +`<div class="fil" id="fil">${H.length?H.map(ligne).join(''):'<p class="mut">Aucun mouvement depuis 48 h.</p>'}</div>`;
 const f=$('#fil');f.scrollTop=bas?f.scrollHeight:pos}
let wSel='';
function wChoisir(n){wSel=n;rWallets();window.scrollTo(0,0)}
document.addEventListener('click',e=>{const a=e.target.closest('[data-wsel]');if(a){e.preventDefault();wChoisir(a.dataset.wsel)}});
const sg3=v=>(v>0?'+':v<0?'−':'')+Math.abs(v).toFixed(3).replace('.',',');
const pctW=w=>`<b class="${w.pct>0?'pos':w.pct<0?'neg':''}">${w.pct>0?'+':w.pct<0?'−':''}${Math.abs(w.pct).toFixed(1).replace('.',',')} %</b>`;
function chipsW(w){return `<div class="chips"><span>🛒 ${w.n} achat${w.n>1?'s':''}</span>${w.gagnants?`<span>🟩 ${w.gagnants} gagné${w.gagnants>1?'s':''} <b class="pos">${sg3(w.gains)}</b></span>`:''}${w.perdants?`<span>🟥 ${w.perdants} perdu${w.perdants>1?'s':''} <b class="neg">${sg3(w.pertes)}</b></span>`:''}${w.ouverts?`<span>⏳ ${w.ouverts} en cours <b class="${w.en_cours>=0?'pos':'neg'}">${sg3(w.en_cours)}</b></span>`:''}</div>`}
function rRobot(){const A=D.achat||{},e=A.etat||{},r=D.reglages,reel=!!r.achat_reel,W=(reel?A.reel:A.fictif)||{},pat=patron();
 const eur=v=>{const x=(A.sol||{}).eur;return x?' ≈ '+(v*x).toFixed(2).replace('.',',')+' €':''};
 const vieux=e.t&&Date.now()/1000-e.t>180;
 let h='';
 if(!r.achat_actif)h+=`<div class="etat pause"><div class="big">⏸ En pause</div><div>Il n'achète plus rien. Il continue de revendre ce qu'il a déjà, tout seul.</div>${pat?'<button class="bt vert" data-rb="reprendre" style="margin-top:10px">▶️ Reprendre les achats</button>':''}</div>`;
 else if(reel)h+=`<div class="etat reel"><div class="big">🟢 EN MARCHE · vrai argent</div><div>Il achète et revend tout seul avec les SOL de son wallet.</div>${pat?'<button class="bt gris" data-rb="pause" style="margin-top:10px">⏸ Mettre en pause</button>':''}</div>`;
 else h+=`<div class="etat sim"><div class="big">🧪 En simulation</div><div>Il fait exactement comme en vrai, avec les vrais prix, mais <b>sans dépenser d'argent</b>.</div>${pat?'<button class="bt gris" data-rb="pause" style="margin-top:10px">⏸ Mettre en pause</button>':''}</div>`;
 if(vieux)h+=`<div class="msg ko">⚠️ Le robot ne donne plus de nouvelles depuis ${ilya(e.t)} : il est peut-être arrêté.</div>`;
 if(e.erreur)h+=`<div class="msg ko">⚠️ ${E(e.erreur)}</div>`;
 h+=`<div class="tok"><h2>💰 Le wallet du robot</h2><div class="gros">${e.solde!=null?SOLf(e.solde):'?'}</div><div class="mut">${e.solde!=null?eur(e.solde):''} · vrai solde, vérifié ${e.t?ilya(e.t):'?'}</div>
  <p style="margin:12px 0 6px">Son adresse :</p><div class="adr"><code id="adrRobot">${E(e.adresse||'?')}</code><button class="btn sec" id="copAdr">Copier</button></div></div>`;
 h+=`<div class="tok"><h2>📏 Ce qu'il fait</h2><ul class="r regles" style="color:var(--txt)">
  <li>🛒 <b>Il achète :</b> ${r.achat_top?'les mêmes tokens que le wallet <b>🎯 TOP ⭐</b>, c\'est-à-dire seulement les tokens notés ⭐ '+r.sel_note_min+'/100 ou plus (petits, jeunes, pas encore partis), avec la sécurité vérifiée.'+(r.antirug_actif?' 🛡 Anti-rug : jamais un token arrivé depuis moins de '+r.antirug_age_min+' min, ni à moins de '+r.antirug_liq+' $ de liquidité ou à '+r.antirug_seuil+' % d\'insiders ou plus.':''):'les alertes '+[r.achat_tot&&'🟡 tôt',r.achat_lance&&'🟢 lancé',r.achat_reveil&&'🔵 réveil'].filter(Boolean).join(', ')+'.'}</li>
  <li>💸 <b>Mise :</b> ${SOLf(r.achat_mise_sol)} par token${eur(r.achat_mise_sol)}</li>
  <li>📦 <b>Au maximum :</b> ${r.achat_max_ouverts} tokens en même temps${r.achat_max_jour>=1000?', pas de limite d\'achats par jour':', '+r.achat_max_jour+' achats par jour'}</li>
  <li>💰 <b>Il revend tout seul :</b> ${r.achat_top&&r.top_x?'<b>tout à ×'+String(r.top_x).replace('.',',')+'</b> ; tout au prix d\'achat s\'il retombe après ×1,5':'la moitié à ×'+String(r.sortie_x).replace('.',',')+', '+(r.achat_top?'le reste dès qu\'il recule de '+r.top_recul+' % depuis son plus haut ; tout au prix d\'achat s\'il retombe après ×1,5':'le reste plus haut (×5, ×10…)')} ; tout s'il perd ${r.sortie_chute} % ou en cas de rug</li>
  <li>⛔ <b>Sécurité :</b> s'il perd ${SOLf(r.achat_perte_max_jour)}${eur(r.achat_perte_max_jour)} dans la journée, il n'achète plus jusqu'au lendemain</li></ul>
  ${pat?`<details><summary>Changer la mise et les limites</summary><div class="f"><label>Mise par token (SOL)</label><input type="number" step="0.01" id="rbMise" value="${r.achat_mise_sol}"></div>
   <div class="f"><label>Tokens en même temps (maximum)</label><input type="number" step="1" id="rbOuv" value="${r.achat_max_ouverts}"></div>
   <div class="f"><label>Perte maximum par jour (SOL)</label><input type="number" step="0.01" id="rbPerte" value="${r.achat_perte_max_jour}"></div>
   <button class="btn" id="rbSave">Enregistrer</button></details>`:''}</div>`;
 if(pat){h+=`<div class="tok"><h2>▶️ Commandes</h2>`;
  if(!reel)h+=`<div class="etape"><b class="n">1</b><div>Depuis ton application (Phantom, Solflare…), <b>envoie des SOL</b> à l'adresse du robot ci-dessus. Garde-lui toujours au moins 0,02 SOL pour les frais.</div></div>
   <div class="etape"><b class="n">2</b><div>Vérifie la <b>mise</b> au-dessus (avec 50 € ≈ 1 SOL : 0,1 SOL par token, 5 en même temps).</div></div>
   <div class="etape"><b class="n">3</b><div>Appuie sur le bouton vert. Tu peux revenir en simulation à tout moment.</div></div>
   <button class="bt vert" data-rb="reel">🟢 Démarrer avec de vrais SOL</button>`;
  else h+=`<button class="bt bleu" data-rb="sim">🧪 Arrêter le vrai argent (repasser en simulation)</button><p class="note">Les tokens déjà achetés en vrai continuent d'être revendus tout seuls.</p>`;
  h+=`<div id="rbMsg"></div></div>`}
 const Lg=W.lignes||[],ouv=Lg.filter(l=>l.ouverte),fin=Lg.filter(l=>!l.ouverte);
 h+=`<div class="tok"><h2>📈 Ses résultats ${reel?'en vrai':'en simulation'}</h2>${W.n?`<div class="chips"><span>Total <b class="${(W.ferme+W.ouvert)>=0?'pos':'neg'}">${sg3(W.ferme+W.ouvert)} SOL</b></span><span>Aujourd'hui <b class="${W.jour>=0?'pos':'neg'}">${sg3(W.jour)}</b></span><span>🟩 ${W.gagnants} gagnés</span><span>🟥 ${W.perdants} perdus</span><span>⏳ ${W.ouvertes} en cours</span></div>`:'<p class="mut">Pas encore d\'achat'+(reel?' en vrai.':'.')+'</p>'}</div>`;
 const tk=l=>l.url?`<a href="${E(l.url)}" target="_blank" rel="noopener">${E(l.symbol)}</a>`:E(l.symbol);
 if(W.n){h+=`<div class="tit3">⏳ Tokens en cours (${ouv.length})</div><div class="tok">`+(ouv.length?ouv.map(l=>`<div class="li"><div><div class="nom">${tk(l)}</div><div class="det">acheté ${quand(l.t)} · ${SOLf(l.mise)}</div></div><div class="res"><b class="${l.resultat>=0?'pos':'neg'}">${sg3(l.resultat)} SOL</b><div class="det">vaut ${X(l.x)}</div>${pat?(venteDem[l.addr]?'<div class="det">⏳ vente demandée…</div>':`<button class="btn sec" data-vendre="${E(l.addr)}" data-sym="${E(l.symbol)}" style="margin-top:6px">💰 Vendre</button>`):''}</div></div>`).join(''):'<p class="mut">Aucun.</p>')+'</div>';
  h+=`<div class="tit3">📜 Historique (${fin.length})</div><div class="tok">`+(fin.length?fin.map(l=>`<div class="li"><div><div class="nom">${l.resultat>0?'🟩':'🟥'} ${tk(l)}</div><div class="det">acheté ${quand(l.t)}${l.ventes.length?' · '+l.ventes.map(v=>E(v.raison)+' à '+X(v.x)).join(', '):''}</div></div><div class="res"><b class="${l.resultat>0?'pos':'neg'}">${sg3(l.resultat)} SOL</b><div class="det">${EURf(l.resultat)}</div></div></div>`).join(''):'<p class="mut">Pas encore de vente.</p>')+'</div>'}
 $('#robotVue').innerHTML=h;
 const c=$('#copAdr');if(c)c.onclick=()=>{navigator.clipboard&&navigator.clipboard.writeText(e.adresse||'').then(()=>{c.textContent='Copié ✓'})};
 const s=$('#rbSave');if(s)s.onclick=()=>robotRegle({achat_mise_sol:+$('#rbMise').value,achat_max_ouverts:+$('#rbOuv').value,achat_perte_max_jour:+$('#rbPerte').value},'✅ Enregistré.')}
const venteDem={};
document.addEventListener('click',async ev=>{const b=ev.target.closest('[data-vendre]');if(!b)return;const a=b.dataset.vendre,reel=!!D.reglages.achat_reel;
 if(!confirm('Vendre tout '+b.dataset.sym+' maintenant'+(reel?' (vrais SOL)':' (simulation)')+' ?\n\nLe robot le vend au prix du marché dans les 20 secondes.'))return;
 try{await api('/api/robot_vendre',{addr:a});venteDem[a]=1;rRobot();$('#rbMsg')&&($('#rbMsg').innerHTML='<div class="msg ok">💰 Vente demandée : le robot vend dans les 20 secondes. Tu recevras le message sur Telegram.</div>');setTimeout(()=>charger(),30000)}
 catch(err){alert(err.erreur||'Erreur')}});
async function robotRegle(body,txt){try{const x=await api('/api/reglages',body);D.reglages=x.reglages;rRobot();$('#rbMsg')&&($('#rbMsg').innerHTML=`<div class="msg ok">${txt}</div>`)}catch(err){rRobot();$('#rbMsg')&&($('#rbMsg').innerHTML=`<div class="msg ko">${(err.erreurs||[err.erreur||'Erreur']).map(E).join('<br>')}</div>`)}}
document.addEventListener('click',ev=>{const b=ev.target.closest('[data-rb]');if(!b)return;const a=b.dataset.rb,r=D.reglages,e=(D.achat||{}).etat||{};
 if(a==='reel'){if(e.solde!=null&&e.solde<r.achat_mise_sol+0.01){alert('Le wallet du robot n\'a pas assez de SOL ('+String(e.solde).replace('.',',')+' SOL). Envoie d\'abord des SOL à son adresse.');return}
  if(!confirm('Démarrer avec de VRAIS SOL ?\n\nLe robot va acheter et revendre tout seul avec l\'argent de son wallet ('+String(r.achat_mise_sol).replace('.',',')+' SOL par token, '+r.achat_max_ouverts+' au maximum en même temps).\n\nLes cryptos peuvent perdre toute leur valeur : ne mets que ce que tu acceptes de perdre.'))return;
  robotRegle({achat_reel:true,achat_actif:true},'🟢 Le robot est lancé avec de vrais SOL.')}
 else if(a==='sim'){if(confirm('Repasser en simulation ? Il n\'achètera plus avec de vrais SOL.'))robotRegle({achat_reel:false},'🧪 Retour en simulation.')}
 else if(a==='pause')robotRegle({achat_actif:false},'⏸ Robot en pause : il n\'achète plus, il revend.');
 else if(a==='reprendre')robotRegle({achat_actif:true},'▶️ Achats repris.')});
function rTop3(){const T0=1797647940,L=D.classement||[];
 const W=[['🎯 TOP','Le wallet principal',"Il achète les tokens les mieux notés (⭐ 65/100 ou plus), d'où qu'ils viennent, y compris du 📡 radar.",'<b>Nouvelle règle :</b> il revend TOUT dès que le prix fait ×1,6.'],
  ['🧪 TOP ancienne','Test : mêmes achats, ancienne revente','Il achète <b>exactement les mêmes tokens</b> que le 🎯 TOP ⭐, au même moment.','<b>Ancienne règle :</b> la moitié à ×2, puis le reste quand ça redescend.'],
  ['🧪 TOP sans radar','Test : sans les tokens du radar','Mêmes règles que le 🎯 TOP ⭐, mais il <b>refuse les tokens trouvés par le 📡 radar</b>.','Il revend comme le 🎯 TOP ⭐ (tout à ×1,6).']];
 const f=(v,n)=>(v>0?'+':v<0?'−':'')+Math.abs(v).toFixed(n).replace('.',',');
 const R=W.map(([d,sous,ach,rev])=>{const w=L.find(x=>x.nom.startsWith(d));if(!w)return null;const Lg=(w.lignes||[]).filter(l=>l.t>=T0),fin=Lg.filter(l=>!l.ouvert);
  const tot=fin.reduce((a,l)=>a+(l.resultat||0),0),eu=fin.reduce((a,l)=>a+(l.resultat||0)/(l.mise||0.1)*10,0),g=fin.filter(l=>l.resultat>0).length;
  return {w,sous,ach,rev,tot,eu,g,p:fin.length-g,n:fin.length,o:Lg.length-fin.length}}).filter(Boolean).sort((a,b)=>b.tot-a.tot);
 if(!R.length){$('#top3').innerHTML='';return}
 const best=R[0],h=new Date(T0*1000).toLocaleTimeString('fr-FR',{hour:'2-digit',minute:'2-digit',timeZone:'Europe/Paris'}).replace(':','h');
 $('#top3').innerHTML=`<div class="tok"><h2 style="margin-top:0">🏆 Où on en est : les 3 wallets TOP</h2>
  <div class="mut" style="margin:-4px 0 10px">Depuis la mise à jour ×1,6 du samedi 19/12 à ${h}. <b>Tout est fictif</b> : aucun vrai argent, on teste.</div>
  ${best.n?`<div class="aide">👉 <b>En tête : ${E(best.w.nom)}</b> (${f(best.tot,3)} SOL).${R.every(r=>r.n<20)?' Encore peu d\'achats : trop tôt pour être sûr.':''}</div>`:''}
  ${R.map((r,i)=>`<div class="wcarte" data-wsel="${E(r.w.nom)}" style="border-left:4px solid ${['#257de0','#f47230','#00b894'][W.findIndex(x=>r.w.nom.startsWith(x[0]))]}">
   <div class="wl1"><span class="n">${['🥇','🥈','🥉'][i]} ${E(r.w.nom)}</span><span class="p"><b class="${r.tot>0?'pos':r.tot<0?'neg':'mut'}">${f(r.tot,3)} SOL</b></span></div>
   <div class="${r.eu>0?'pos':r.eu<0?'neg':'mut'}" style="text-align:right;font-size:13px">soit ${f(r.eu,1)} € pour 10 € par achat</div><div class="mut" style="font-size:13px">${r.sous}</div>
   <div style="font-size:13.5px;line-height:1.5;margin-top:6px">🛒 ${r.ach}<br>💰 ${r.rev}</div>
   <div style="margin-top:6px;font-weight:600"><span class="pos">✅ ${r.g} gagné${r.g>1?'s':''}</span> &nbsp; <span class="neg">❌ ${r.p} perdu${r.p>1?'s':''}</span> &nbsp; <span class="mut" style="font-weight:400">sur ${r.n} vendu${r.n>1?'s':''}${r.o?` · ⏳ ${r.o} en cours`:''}</span></div>
   <div class="voir">Voir ses tokens et son historique →</div></div>`).join('')}
  <details style="margin-top:6px"><summary>❓ Comment lire</summary><ul class="r" style="color:var(--txt);font-size:13px">
   <li><b>×1,6</b> = le prix a été multiplié par 1,6 (+60 %). <b>×0,47</b> = il a perdu 53 %.</li>
   <li>Chaque achat met <b>0,1 SOL</b> (fictif). +0,064 SOL = +64 % sur cet achat.</li>
   <li>Ici on compte <b>seulement depuis la mise à jour</b>. Le % des boutons en haut compte tout depuis la création du wallet : c'est pour ça qu'il est différent.</li></ul></details></div>`}
function rWallets(){const L=D.classement||[];if(wSel&&!L.some(w=>w.nom===wSel))wSel='';
 const vis=L.filter(w=>w.groupe==='argent'||w.groupe==='test');
 $('#wnav').innerHTML=`<button data-wsel="" class="${wSel?'':'on'}">💬 Tous<small class="mut">fil + classement</small></button>`+vis.map(w=>`<button data-wsel="${E(w.nom)}" class="${wSel===w.nom?'on':''}">${E(w.nom)}<small class="${w.pct>0?'pos':w.pct<0?'neg':'mut'}">${w.pct>0?'+':w.pct<0?'−':''}${Math.abs(w.pct).toFixed(1).replace('.',',')} %</small></button>`).join('');
 const b=$('#wnav button.on'),nv=$('#wnav');if(b)nv.scrollLeft=b.offsetLeft-nv.clientWidth/2+b.clientWidth/2;
 if(!wSel){if(!$('#histo'))$('#wvue').innerHTML='<div id="top3"></div><div class="tok" id="histo"></div><div id="classement"></div>';rTop3();rHisto();rClassement();return}
 const w=L.find(x=>x.nom===wSel),Lg=w.lignes||[],ouv=Lg.filter(l=>l.ouvert),fin=Lg.filter(l=>!l.ouvert);
 const tok=l=>l.url?`<a href="${E(l.url)}" target="_blank" rel="noopener">${E(l.symbol)}</a>`:E(l.symbol);
 const note=l=>l.note!=null?` <span class="tag ${l.note>=70?'ok':''}">⭐ ${l.note}</span>`:'';
 let h=`<div class="tok"><h2>${E(w.nom)}${w.groupe==='eteint'?' <span class="tag">éteint</span>':''}</h2><div class="mut" style="margin:-4px 0 8px">Achète : ${E(w.quoi)}</div>
  <div class="wl1"><span class="gros ${w.solde>=w.capital?'pos':'neg'}">${SOLf(w.solde)}</span><span class="p">${pctW(w)}</span></div>
  <div class="mut">parti de ${SOLf(w.capital)} · résultat ${SOLf(w.solde-w.capital,1)}${EURf(w.solde-w.capital)}</div>${chipsW(w)}</div>
  <div class="tok"><h3 style="margin-top:0">❓ C'est quoi ce wallet ?</h3>${w.role?`<p>${E(w.role)}</p>`:''}<ul class="r" style="color:var(--txt)">
   <li><b>🛒 Il achète :</b> ${E(w.achete||w.quoi)}</li>${w.mise?`<li><b>💰 Mise :</b> ${SOLf(w.mise)} par token${EURf(w.mise).replace('−','')}</li>`:''}<li><b>💸 Il revend :</b> ${E(w.revend||'—')}</li></ul></div>`;
 h+=`<div class="tit3">⏳ Tokens en cours (${ouv.length})</div><div class="tok">`+(ouv.length?ouv.map(l=>`<div class="li"><div><div class="nom">${tok(l)}${note(l)}</div><div class="det">acheté ${quand(l.t)}${l.mise?' · '+SOLf(l.mise):''}${l.pourquoi?' · déjà vendu en partie : '+E(l.pourquoi):''}</div></div><div class="res"><b class="${l.resultat>=0?'pos':'neg'}">${sg3(l.resultat)} SOL</b><div class="det">vaut ${X(l.x)}</div></div></div>`).join(''):'<p class="mut">Aucun token en cours.</p>')+'</div>';
 h+=`<div class="tit3">📜 Historique des tokens vendus (${fin.length})</div><div class="tok">`+(fin.length?fin.map(l=>`<div class="li"><div><div class="nom">${l.resultat>0?'🟩':'🟥'} ${tok(l)}${note(l)}</div><div class="det">acheté ${quand(l.t)}${l.tf?' · vendu '+quand(l.tf):''}${l.pourquoi?'<br>'+E(l.pourquoi):''}</div></div><div class="res"><b class="${l.resultat>0?'pos':'neg'}">${sg3(l.resultat)} SOL</b><div class="det">vendu ${X(l.x)}</div></div></div>`).join(''):'<p class="mut">Pas encore de token vendu.</p>')+'</div>';
 $('#wvue').innerHTML=h}
function rClassement(){const L=D.classement||[];if(!L.length){$('#classement').innerHTML='<p class="mut">Pas encore de wallet.</p>';return}
 const carte=(w,i)=>{const med=w.groupe==='test'&&i<3?['🥇','🥈','🥉'][i]+' ':'';
  return `<div class="wcarte" data-wsel="${E(w.nom)}"><div class="wl1"><span class="n">${med}${E(w.nom)}</span><span class="p">${pctW(w)}</span></div>
   <div class="wl2"><span>${E(w.quoi)}</span><span>${SOLf(w.solde)}${EURf(w.solde-w.capital)}</span></div>${w.revend?`<div class="q mut" style="font-size:12.5px;margin-top:4px">💸 ${E(w.revend)}</div>`:''}${chipsW(w)}<div class="voir">Voir ses tokens et son historique →</div></div>`};
 const A=L.filter(w=>w.groupe==='argent'),T=L.filter(w=>w.groupe==='test'),Tn=T.filter(w=>w.n),T0=T.filter(w=>!w.n),X0=L.filter(w=>w.groupe==='eteint'),P0=L.filter(w=>w.groupe==='pause');
 $('#classement').innerHTML='<div class="aide">Tout est <b>fictif</b>. Choisis un wallet en haut (ou touche-le ici) pour voir ses tokens en cours et son historique.</div>'
  +'<h2 class="grp">🎯 Le wallet qu\'on suit</h2>'+A.map(carte).join('')
  +'<h2 class="grp">🏆 Les 3 meilleures façons de revendre</h2>'+Tn.map(carte).join('')
  +(T0.length?`<p class="note">Pas encore d\'achat : ${T0.map(w=>E(w.nom)).join(', ')}</p>`:'')
  +(X0.length?`<details class="tok"><summary>💤 Pas rentables (${X0.length}) — éteints, gardés pour mémoire</summary>${X0.map(w=>`<div class="li"><div><div class="nom">${E(w.nom)}</div><div class="det">${w.n} achats · 💸 ${E(w.revend||'')}</div></div><div class="res">${pctW(w)}</div></div>`).join('')}</details>`:'')
  +(P0.length?`<details class="tok"><summary>⏸ En pause (${P0.length})</summary>${P0.map(w=>`<div class="li"><div><div class="nom">${E(w.nom)}</div><div class="det">${E(w.note_groupe||(w.n+' achats · '+w.quoi))}</div></div><div class="res">${pctW(w)}</div></div>`).join('')}</details>`:'')}
function carteSolde(s){const d=s.solde-s.capital;return `<div class="gros ${d>=0?'pos':'neg'}">${SOLf(s.solde)}</div><div class="mut">parti de ${SOLf(s.capital)} · ${SOLf(d,1)}</div>
 <p>✅ ${s.gagnants} gagnant${s.gagnants>1?'s':''} : <b class="pos">${SOLf(s.gains,1)}</b> · ❌ ${s.perdants} perdant${s.perdants>1?'s':''} : <b class="neg">${SOLf(s.pertes,1)}</b>${s.ouverts?` · ⏳ ${s.ouverts} en cours : ${SOLf(s.en_cours,1)}`:''}</p>`}
function rSel(){const S=D.selection;if(!S){$('#selW').innerHTML='';return}const b=S.bilan;
 let h=`<h2>🎯 Sélection 50 € (fictif)</h2><div class="aide">Achète <b>seulement les tokens les mieux notés</b> (⭐ ${D.reglages.sel_note_min}/100 ou plus), ${SOLf(D.reglages.sel_mise)} par token, ${D.reglages.sel_max} en même temps au maximum. Revente : moitié à ×2, revend à ×1 si ça retombe après ×1,5, stop −50 %.</div>`+carteSolde(b);
 h+=S.lignes.length?S.lignes.map(l=>`<div class="li"><div><div class="nom">${E(l.symbol)} <span class="tag">⭐ ${l.note}</span></div><div class="det">${quand(l.t)} · ${E(l.source||'')}${l.ventes.length?' · '+l.ventes.map(v=>E(v[0])+' ×'+String(v[1]).replace('.',',')).join(', '):''}</div></div><div class="res"><b class="${l.resultat>=0?'pos':'neg'}">${SOLf(l.resultat,1)}</b><div class="det">${l.ouvert?'en cours '+X(l.x):'fini'}</div></div></div>`).join(''):'<p class="mut">Pas encore d\'achat : il attend un token noté assez haut.</p>';
 $('#selW').innerHTML=h}
function rWtest(){const T=D.wtest||{},noms={precoce:'⏩ Entrée plus tôt (dès 100 k$)',nouv:'⏩ 🆕 Nouvelle source',radar:'⏩ 📡 Radar'};
 let h='<h2>⏩ Wallet test (fictif)</h2><div class="aide">Achète 0,05 SOL de chaque token repéré <b>avant</b> les vraies alertes, et revend tout à ×2, stop −30 %, sinon après 2 h. Mêmes messages sur Telegram (« WALLET TEST »).</div>';
 const ks=Object.keys(noms).filter(k=>T[k]);if(!ks.length){$('#wtest').innerHTML=h+'<p class="mut">Pas encore d\'achat.</p>';return}
 for(const k of ks){const s=T[k];h+=`<h3>${noms[k]}</h3>`+carteSolde(s);
  h+=s.lignes.map(l=>`<div class="li"><div><div class="nom">${E(l.symbol||'?')}</div><div class="det">${quand(l.t)}${l.pourquoi?' · '+E(l.pourquoi):''}</div></div><div class="res">${l.ouvert?`<b class="${cx(l.x)}">${X(l.x)}</b><div class="det">en cours</div>`:`<b class="${l.resultat>=0?'pos':'neg'}">${SOLf(l.resultat,1)}</b><div class="det">vendu ${X(l.x)}</div>`}</div></div>`).join('')}
 $('#wtest').innerHTML=h}
</script></body></html>"""

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 3004
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
