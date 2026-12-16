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
        with open(CLE_LECTURE) as f:
            attendu = f.read().strip()
    except FileNotFoundError:
        return False
    if not cle or len(attendu) != 64:
        return False
    return hmac.compare_digest(hashlib.sha256(cle.encode()).hexdigest(), attendu)

VERROU_ANALYSE, DERNIERE_ANALYSE = threading.Lock(), [0.0]

def analyse_adresse(texte):
    import re
    m = re.findall(r"[1-9A-HJ-NP-Za-km-z]{32,44}", texte)
    return m[-1] if m else None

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
                                      "entrainement": entrainement.resultats(journal),
                                      "variantes": entrainement.variantes(journal),
                                      "achat": {"etat": lire("achats/etat.json", None), "positions": lire("achats/positions.json", [])}})
        moi = comptes.session(self.jeton())
        if not moi:
            return self.non_connecte()
        nom, role, _ = moi
        if self.path == "/api/moi":
            return self.envoyer(200, {"nom": nom, "role": role})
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
                "achat": {"etat": lire("achats/etat.json", None), "positions": lire("achats/positions.json", [])[-60:]},
                "serveur": serveur(),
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
        if self.path == "/api/deconnexion":
            comptes.fermer_session(self.jeton())
            return self.envoyer(200, {"ok": True}, cookie="")

        moi = comptes.session(self.jeton())
        if not moi:
            return self.non_connecte()
        nom, role, empreinte = moi

        # ----- pour tous les comptes (rien n'est modifie sur le robot) -----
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
<nav id="nav"><button data-s="accueil" class="on">Accueil</button><button data-s="analyse">Analyse</button><button data-s="alertes">Alertes</button><button data-s="passages">Passages</button><button data-s="regles">Comment ça marche</button><button data-s="reglages">Réglages</button><button data-s="compte">Compte</button></nav></header>
<main>
<section id="accueil" class="on"><div id="etatRobot"></div><div class="tok" id="serveur"></div><div class="grid" id="kpis"></div><div class="tok" id="achat"></div><div class="tok" id="entr"></div><h3>Bilan des alertes terminées</h3><pre class="bilan" id="bilan"></pre></section>
<section id="analyse"><div class="tok"><h3>🔬 Analyse complète d'un token</h3><p class="note">Colle l'adresse d'un token ou son lien DexScreener.</p><div class="bar"><input id="anaAddr" placeholder="Adresse ou lien DexScreener" style="flex:1;min-width:0"><button class="btn" id="anaBtn">Analyser</button></div><div id="anaRes"></div></div>
<div class="bar"><button class="btn" id="scanBtn">Scanner maintenant</button><span class="mut" id="scanInfo"></span></div>
<div class="filtres" id="filtreA"><button data-f="tous" class="on">Tous</button><button data-f="ok">Retenus</button><button data-f="ko">Refusés</button></div>
<p class="note">Chaque token qui vient de payer une promotion sur DexScreener est examiné. Pour les refusés, la liste montre ce qui manque (dans la catégorie dont il est le plus proche).</p><div id="listeA"></div></section>
<section id="alertes"><div class="filtres" id="filtreJ"><button data-f="tous" class="on">Toutes</button><button data-f="pub">Publiées</button><button data-f="blo">Bloquées</button><button data-f="suivi">En suivi</button></div><p class="note">Résultats mesurés depuis le prix au moment de l'alerte. x2 = le prix a doublé.</p><div id="listeJ"></div></section>
<section id="passages"><p class="note">Le robot passe toutes les 5 minutes.</p><div class="scroll"><table><thead><tr><th>Heure</th><th>Examinés</th><th>Retenus</th><th>Publiés</th><th>Bloqués</th><th>État</th></tr></thead><tbody id="listeP"></tbody></table></div></section>
<section id="reglages"><div id="msgR"></div><form id="formR"></form><div class="bar"><button class="btn" id="saveR">Enregistrer</button><button class="btn sec" id="resetR">Revenir aux réglages d'origine</button></div><p class="note" id="noteR">Les nouveaux réglages s'appliquent au prochain passage du robot (moins de 5 minutes).</p></section>
<section id="regles"><p class="note">Voici exactement comment le robot décide de publier un token, avec les réglages actuels. Dans Telegram, la commande /regles affiche le même texte.</p><div id="listeRg"></div></section>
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
let D=null, fA='tous', fJ='tous', scanLive=null;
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
document.querySelectorAll('#nav button').forEach(b=>b.onclick=()=>{document.querySelectorAll('#nav button,section').forEach(x=>x.classList.remove('on'));b.classList.add('on');$('#'+b.dataset.s).classList.add('on')});
function filtres(id,set){document.querySelectorAll(id+' button').forEach(b=>b.onclick=()=>{document.querySelectorAll(id+' button').forEach(x=>x.classList.remove('on'));b.classList.add('on');set(b.dataset.f)})}
filtres('#filtreA',f=>{fA=f;rA()});filtres('#filtreJ',f=>{fJ=f;rJ()});
function rServeur(){const s=D.serveur||{},m=s.maj,a=s.attente||{};
 let h='<h3>📱 Serveur</h3>';
 h+=m?`<p>${m.ok===false?'<span class="neg">⚠️ '+E(m.message||'Dernière mise à jour en échec')+'</span>':'✅ Version installée : <b>'+E((m.version||'').split(' ')[0])+'</b>'}<br><span class="mut">${E((m.version||'').split(' ').slice(1).join(' '))}</span><br><span class="mut">Installée ${m.t?ilya(m.t):'?'} · GitHub vérifié ${m.verifie?ilya(m.verifie):'?'}</span></p>`:'<p class="mut">Mise à jour automatique : pas encore d\'information (elle apparaît après la prochaine vérification, 5 minutes au plus).</p>';
 if(s.tableau_pin_erreur)h+=`<p class="neg">📌 Le message « Pépites en cours » n'a pas pu être épinglé : ${E(s.tableau_pin_erreur)}. Donne au robot le droit « Épingler des messages » dans le groupe.</p>`;
 if(patron())h+=`<div class="bar"><button class="btn" data-action="passage" ${a.passage?'disabled':''}>${a.passage?'Passage demandé…':'▶️ Lancer un passage maintenant'}</button><button class="btn" data-action="maj" ${a.maj?'disabled':''}>${a.maj?'Mise à jour demandée…':'⬇️ Installer la mise à jour maintenant'}</button></div><p class="note" id="msgAction">Le robot passe tout seul toutes les 5 min et les mises à jour s'installent toutes seules en 5 min : ces boutons servent seulement à ne pas attendre.</p>`;
 $('#serveur').innerHTML=h}
document.addEventListener('click',async e=>{const b=e.target.closest('[data-action]');if(!b)return;b.disabled=true;
 try{const r=await api('/api/action',{action:b.dataset.action});$('#msgAction').textContent=r.deja?'Déjà demandé, c\'est en cours.':(b.dataset.action==='passage'?'C\'est parti : résultat dans une minute environ (onglets Passages et Alertes, et sur Telegram).':'C\'est parti : s\'il y a du nouveau sur GitHub, il est installé dans la minute.');setTimeout(()=>charger(),60000)}catch(x){$('#msgAction').textContent=x.erreur||'Erreur'}});
function rAchat(){const A=D.achat||{},e=A.etat,r=D.reglages;if(!e){$('#achat').innerHTML='<h3>👛 Robot d\'achat</h3><p class="mut">Pas encore démarré (il démarre avec la mise à jour du serveur).</p>';return}
 const s=v=>(v>=0?'+':'−')+Math.abs(v).toFixed(4).replace('.',',')+' SOL';
 let h=`<h3>👛 Robot d'achat — ${r.achat_reel?'<span class="neg">RÉEL</span>':'🧪 simulation'}${r.achat_actif?'':' · ⏸ achats coupés'}</h3>`;
 h+=`<p>Adresse du wallet (pour y mettre des SOL, et pour le copy trading) :<br><code style="word-break:break-all">${E(e.adresse)}</code><br>Solde : <b>${e.solde!=null?String(e.solde).replace('.',','):'?'} SOL</b> · vérifié ${ilya(e.t)}</p>`;
 h+=`<p>Résultat des achats du jour : <b>${s(e.resultat_jour||0)}</b> · positions fermées : <b>${s(e.resultat_total||0)}</b></p>`;
 if(e.erreur)h+=`<p class="neg">⚠️ ${E(e.erreur)}</p>`;
 const P=(A.positions||[]).slice().reverse();
 if(P.length)h+='<details><summary>Positions ('+P.filter(p=>p.ouverte).length+' ouvertes)</summary><ul class="r">'+P.map(p=>{const px=(e.prix||{})[p.addr]||p.px_dernier||p.px0;return `<li>${p.reel?'':'🧪 '}${E(p.symbol)} : ${p.mise.toFixed(3)} SOL → ${p.ouverte?'x'+(px/p.px0).toFixed(2)+' (ouverte)':p.sol_recu.toFixed(4)+' SOL (fermée)'}${p.ventes.length?' — '+p.ventes.map(v=>E(v.raison)+' x'+v.x).join(', '):''}</li>`}).join('')+'</ul></details>';
 h+='<p class="note">Tout se règle dans Réglages → Robot d\'achat. En simulation, les prix sont réels mais aucun ordre n\'est envoyé.</p>';
 $('#achat').innerHTML=h}
function rEntr(){const r=D.entrainement;if(!r){$('#entr').innerHTML='';return}
 const eu=v=>v.toFixed(2).replace('.',',')+' €',sg=(t,m)=>`<span class="${t>=m?'pos':'neg'}">${t>=m?'+':'−'}${eu(Math.abs(t-m))}</span>`;
 let h=`<h3>🎮 Entraînement — portefeuille fictif</h3><p class="note">${eu(r.frais.mise)} « achetés » à chaque alerte publiée, revendus avec les règles de sortie, frais comptés (${r.frais.pct} % + ${eu(r.frais.fixe)} par opération). Aucun argent réel.</p>`;
 if(!r.n){$('#entr').innerHTML=h+'<p class="mut">Pas encore d\'alerte à simuler.</p>';return}
 h+=`<p><b>${r.n} alertes : ${eu(r.mise)} misés → ${eu(r.total)}</b> (${sg(r.total,r.mise)})</p><ul class="r">`+Object.entries(r.categories).map(([c,k])=>`<li>${E(c)} : ${k.n} alerte${k.n>1?'s':''}, ${eu(k.mise)} → ${eu(k.total)} (${sg(k.total,k.mise)})</li>`).join('')+'</ul>';
 const V=D.variantes;if(V&&V.n){h+=`<p><b>⚖️ Comparaison des façons de vendre</b> <span class="mut">(mêmes ${V.n} alerte${V.n>1?'s':''})</span></p><ul class="r">`+Object.values(V.variantes).map(v=>`<li>${E(v.nom)} : <b>${eu(v.total)}</b> (${sg(v.total,v.mise)})</li>`).join('')+'</ul>'}else h+='<p class="mut">⚖️ La comparaison des façons de vendre commence avec les prochaines alertes.</p>';
 h+='<details><summary>Détail par alerte</summary><ul class="r">'+r.lignes.slice().reverse().map(l=>`<li>${E(l.symbol)} [${E(l.categorie)}] : ${eu(l.mise)} → ${eu(l.total)} ${l.ferme?'(vendu)':'(en cours)'}${l.ventes.length?' — '+l.ventes.map(v=>E(v.pourquoi)+' à x'+v.x).join(', '):''}</li>`).join('')+'</ul></details>';
 $('#entr').innerHTML=h}
function rAccueil(){const s=D.stats,p=D.passages[0],r=D.reglages;
 let etat=!r.actif?'<div class="msg ko">⏸ Le robot est en pause (Réglages → Robot actif).</div>':!p?'<div class="msg ko">Le robot n\'a encore fait aucun passage.</div>':p.erreur?`<div class="msg ko">⚠️ Dernier passage ${ilya(p.t)} en erreur : ${E(p.erreur)}</div>`:(Date.now()/1000-p.t>1800?`<div class="msg ko">⚠️ Aucun passage depuis ${ilya(p.t)} : le robot est peut-être arrêté.</div>`:`<div class="msg ok">✅ Robot en marche — dernier passage ${ilya(p.t)} (${p.examines} tokens examinés, ${p.candidats} retenu${p.candidats>1?'s':''}).</div>`);
 $('#etatRobot').innerHTML=etat;
 const k=[['Alertes publiées',s.publiees],['Bloquées par la sécurité',s.bloquees],['En suivi (24 h)',s.en_suivi],['Suivi terminé',s.terminees]];
 if(s.terminees){k.push(['Ont touché x2',Math.round(s.taux_x2*100)+' %'],['En gain à 24 h',Math.round(s.gain_24h*100)+' %'],['Médiane à 24 h','x'+s.mediane_24h.toFixed(2)],['Stratégie 10 €/alerte',`${s.strategie_mise} € → ${Math.round(s.strategie_final)} €`])}
 $('#kpis').innerHTML=k.map(([a,b])=>`<div class="card"><div class="k">${a}</div><div class="v">${b}</div></div>`).join('');
 $('#bilan').textContent=D.bilan.replace(/<[^>]+>/g,'').replace(/&lt;/g,'<').replace(/&gt;/g,'>').replace(/&quot;/g,'"').replace(/&#x27;/g,"'").replace(/&amp;/g,'&')}
function carteToken(t){const ok=!!t.tag;const sec=t.securite;
 return `<div class="tok"><h3>${E(t.symbol)} <span class="tag ${ok?'ok':'ko'}">${ok?'RETENU · '+E(t.tag):'refusé · proche « '+E(t.proche)+' »'}</span>${t.deja?'<span class="tag">déjà annoncé</span>':''}${sec&&sec.ok===false?'<span class="tag ko">bloqué sécurité</span>':''}${t.mode?'<span class="tag w">🔥 mode « '+E(t.mode.mot)+' »</span>':''}${t.attente?'<span class="tag w">'+(t.det_rythme==null?'1re mesure d\'engouement':'pas assez d\'engouement')+'</span>':''}${t.det_rythme!=null&&!t.attente?'<span class="tag">👥 +'+t.det_rythme+'/h</span>':''}</h3>
 <div class="row"><span>Âge <b>${t.age_h.toFixed(1)} h</b></span><span>MC <b>${usd(t.mc)}</b></span><span>Liq <b>${usd(t.liq)}</b></span><span>Vol 24 h <b>${usd(t.vol)}</b></span><span>Achats/ventes <b>${t.b}/${t.s}</b></span><span>1 h ${pct(t.h1p)}</span><span>24 h ${pct(t.h24p)}</span><span>${E(t.dex)}</span><span>${E([...t.socials,...(t.site?['site']:[])].join(', ')||'aucun réseau')}</span></div>
 ${t.raisons.length?`<ul class="r">${t.raisons.map(r=>`<li class="ko">${E(r)}</li>`).join('')}</ul>`:''}
 ${sec?`<ul class="r">${sec.bloque.map(r=>`<li class="ko">🛡 ${E(r)}</li>`).join('')}${sec.alertes.map(r=>`<li>⚠️ ${E(r)}</li>`).join('')}</ul>`:''}
 ${liens(t.addr)}<div class="links"><a href="#" data-sec="${E(t.addr)}">Vérifier la sécurité maintenant</a></div><div id="sec-${E(t.addr)}"></div></div>`}
function rA(){const a=scanLive||D.analyse;if(!a){$('#listeA').innerHTML='<p class="note">Aucune analyse pour l\'instant.</p>';return}
 $('#scanInfo').textContent=(scanLive?'Analyse en direct':'Dernier passage du robot')+' — '+quand(a.t)+' — '+a.tokens.length+' tokens examinés';
 const l=a.tokens.filter(t=>fA==='tous'||(fA==='ok')===!!t.tag);$('#listeA').innerHTML=l.map(carteToken).join('')||'<p class="note">Rien dans ce filtre.</p>'}
function rJ(){const l=D.journal.filter(j=>fJ==='tous'||(fJ==='pub'&&j.publie)||(fJ==='blo'&&!j.publie)||(fJ==='suivi'&&!j.fini));
 $('#listeJ').innerHTML=l.map(j=>`<div class="tok"><h3>${E(j.symbol)} <span class="tag">${E(j.tag)}</span><span class="tag ${j.publie?'ok':'ko'}">${j.publie?'publiée':'bloquée'}</span>${j.fini?'':'<span class="tag w">suivi en cours</span>'}</h3>
 <div class="row"><span>${quand(j.t0)}</span><span>MC au départ <b>${usd(j.mc0)}</b></span><span>1 h ${xf(j,'p1h')}</span><span>6 h ${xf(j,'p6h')}</span><span>24 h ${xf(j,'p24h')}</span><span>plus haut ${xf(j,'pmax')}</span></div>
 ${(j.bloque||[]).length||(j.alertes||[]).length?`<ul class="r">${(j.bloque||[]).map(r=>`<li class="ko">🛡 ${E(r)}</li>`).join('')}${(j.alertes||[]).map(r=>`<li>⚠️ ${E(r)}</li>`).join('')}</ul>`:''}
 ${(j.sorties||[]).filter(s=>!s.muet).length?`<div class="row">${j.sorties.filter(s=>!s.muet).map(s=>`<span class="tag ${s.genre==='rug'||s.genre==='chute'?'ko':s.genre==='retombe'?'w':'ok'}">${s.genre==='rug'?'🚨 rug':s.genre==='chute'?'📉 chute':s.genre==='retombe'?'⚠️ retombé':'💰 x'+E(s.genre)} · ${quand(s.t)}</span>`).join('')}</div>`:''}
 ${j.analyse?`<details><summary>🔬 Analyse complète : <b>${j.analyse.note}/10</b> — ${E(j.analyse.verdict)}</summary>${blocAna(j.analyse)}</details>`:''}
 ${liens(j.addr)}</div>`).join('')||'<p class="note">Aucune alerte pour l\'instant. Le robot ne publie que les tokens qui passent tous les critères : il peut rester silencieux pendant des heures.</p>'}
function blocAna(a){return `${a.forts.length?`<ul class="r">${a.forts.map(x=>`<li class="pos">✅ ${E(x)}</li>`).join('')}</ul>`:''}${a.faibles.length?`<ul class="r">${a.faibles.map(x=>`<li class="ko">❌ ${E(x)}</li>`).join('')}</ul>`:''}
 ${a.sections.map(([t,l])=>`<p style="margin:.6em 0 .2em"><b>${E(t)}</b></p><ul class="r" style="color:var(--txt)">${l.map(x=>`<li>${E(x)}</li>`).join('')}</ul>`).join('')}
 <p class="note">Liens déclarés par le créateur, non vérifiés par DexScreener. Non lu : ${E(a.limites.join(' ; '))}. Ce n'est pas un conseil d'achat.</p>`}
function carteAna(a){return `<div class="tok"><h3>${E(a.symbol)} <span class="tag ${a.note>=7?'ok':a.note>=4?'w':'ko'}">${a.note}/10</span></h3><p><b>${E(a.verdict)}</b></p>${blocAna(a)}${liens(a.addr)}</div>`}
function rRg(){$('#listeRg').innerHTML=D.regles.map(([t,l])=>`<div class="tok"><h3>${E(t)}</h3><ul class="r" style="color:var(--txt)">${l.map(x=>`<li>${E(x.replace(/^• /,''))}</li>`).join('')}</ul></div>`).join('')}
function rP(){$('#listeP').innerHTML=D.passages.map(p=>`<tr><td>${quand(p.t)}</td><td>${p.examines}</td><td>${p.candidats}</td><td>${p.publies}</td><td>${p.bloques}</td><td>${p.erreur?`<span class="neg">${E(p.erreur)}</span>`:p.pause?'<span class="mut">pause</span>':'<span class="pos">OK</span>'}</td></tr>`).join('')}
function rR(){const g={};for(const[k,s]of Object.entries(D.schema))(g[s.groupe]=g[s.groupe]||[]).push([k,s]);
 $('#formR').className=patron()?'':'lect';$('#formR').innerHTML=Object.entries(g).map(([n,l])=>`<fieldset><legend>${E(n)}</legend>${l.map(([k,s])=>{const v=D.reglages[k];return typeof s.defaut==='boolean'
 ?`<div class="f"><label for="r_${k}">${E(s.libelle)}<small>d'origine : ${s.defaut?'oui':'non'}</small></label><input type="checkbox" id="r_${k}" name="${k}" ${v?'checked':''} ${patron()?'':'disabled'}></div>`
 :`<div class="f"><label for="r_${k}">${E(s.libelle)}<small>d'origine : ${s.defaut} · de ${s.min} à ${s.max}</small></label><input type="number" step="any" id="r_${k}" name="${k}" value="${v}" ${patron()?'':'readonly'}></div>`}).join('')}</fieldset>`).join('')}
let formPret=false;async function charger(){const premier=!D;D=await api('/api/etat');
 $('#moiNom').textContent=D.moi.nom;$('#moiRole').textContent=D.moi.role;$('#moiRole').className='tag '+(patron()?'ok':'');
 $('#blocUsers').classList.toggle('cache',!patron());['#saveR','#resetR'].forEach(i=>$(i).classList.toggle('cache',!patron()));
 if(!patron())$('#msgR').innerHTML='<div class="msg ko">👀 Lecture seule : tu vois les réglages mais tu ne peux pas les changer.</div>';$('#noteR').textContent=patron()?'Les nouveaux réglages s\'appliquent au prochain passage du robot (moins de 5 minutes).':'Lecture seule : ton compte peut voir les réglages mais pas les changer.';
 rAccueil();rServeur();rAchat();rEntr();rA();rJ();rP();rRg();if(!formPret){rR();formPret=true}if(premier)chargerU()}
$('#anaBtn').onclick=async()=>{const b=$('#anaBtn'),d=$('#anaRes');b.disabled=true;d.innerHTML='<p class="note">Analyse en cours (10 à 30 secondes)…</p>';
 try{d.innerHTML=carteAna(await api('/api/analyse',{addr:$('#anaAddr').value}))}catch(x){d.innerHTML=`<p class="neg">${E(x.erreur||'Erreur')}</p>`}b.disabled=false};
$('#scanBtn').onclick=async()=>{const b=$('#scanBtn');b.disabled=true;b.textContent='Analyse en cours…';try{scanLive=await api('/api/scanner',{});rA()}catch(e){$('#scanInfo').textContent=e.erreur||'Erreur'}b.disabled=false;b.textContent='Scanner maintenant'};
document.addEventListener('click',async e=>{const a=e.target.closest('[data-sec]');if(!a)return;e.preventDefault();const d=$('#sec-'+CSS.escape(a.dataset.sec));d.innerHTML='<p class="note">Vérification…</p>';
 try{const s=await api('/api/securite',{addr:a.dataset.sec});const i=s.infos||{};d.innerHTML=`<ul class="r">${s.ok===false?'<li class="ko"><b>BLOQUÉ</b></li>':s.ok===null?'<li>Rugcheck indisponible</li>':'<li class="pos">Sécurité OK</li>'}${s.bloque.map(r=>`<li class="ko">🛡 ${E(r)}</li>`).join('')}${s.alertes.map(r=>`<li>⚠️ ${E(r)}</li>`).join('')}${i.top10!=null?`<li>Top 10 : ${i.top10} % · créateur : ${i.createur} % · initiés : ${i.inities} % · détenteurs : ${i.detenteurs} · LP verrouillée : ${i.lp_verrou} %</li>`:''}</ul>`}catch(x){d.innerHTML=`<p class="neg">${E(x.erreur||'Erreur')}</p>`}});
function valeursR(){const o={};for(const k of Object.keys(D.schema)){const el=$('#r_'+k);o[k]=el.type==='checkbox'?el.checked:el.value}return o}
async function sauver(body,txt){try{const r=await api('/api/reglages',body);D.reglages=r.reglages;rR();$('#msgR').innerHTML=`<div class="msg ok">${txt}</div>`}catch(e){$('#msgR').innerHTML=`<div class="msg ko">${(e.erreurs||[e.erreur||'Erreur']).map(E).join('<br>')}</div>`}window.scrollTo(0,0)}
$('#saveR').onclick=()=>sauver(valeursR(),'✅ Réglages enregistrés. Ils s\'appliquent au prochain passage du robot.');
$('#resetR').onclick=()=>{if(confirm('Remettre tous les réglages d\'origine ?'))sauver({reinitialiser:true},'✅ Réglages d\'origine remis.')};
api('/api/moi').then(entrer).catch(e=>{if(!e||!('code_actif' in e)){$('#login').classList.remove('cache');msg('#msgL',false,'Le tableau de bord ne répond pas.')}});
setInterval(()=>{if(D)charger().catch(()=>{})},60000);
</script></body></html>"""

if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 3004
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
