#!/usr/bin/env python3
"""Comptes du tableau de bord des pepites.
Deux roles : "patron" (voit tout, change les reglages, gere les comptes) et "lecteur" (voit tout, ne change rien).
Les mots de passe ne sont jamais enregistres en clair (PBKDF2-SHA256 + sel). Les sessions sont des jetons
aleatoires dont on ne garde que l'empreinte.
Code de creation : un code a usage unique (valable 24 h) permet de creer ou de remettre a zero un compte patron.
  comptes.py --code   -> fabrique un nouveau code et l'affiche (a lancer sur le serveur en cas d'oubli)"""
import hashlib, hmac, json, os, re, secrets, sys, threading, time

DIR = os.environ.get("PEPITES_DIR", "/var/lib/pepites")
FICHIER = os.path.join(DIR, "comptes.json")
CODE = os.path.join(DIR, "code_creation")
ITER = 200_000
DUREE_SESSION = 30 * 86400
DUREE_CODE = 86400
ROLES = ("patron", "lecteur")
_verrou = threading.Lock()

def _lire():
    try:
        with open(FICHIER) as f:
            d = json.load(f)
    except (FileNotFoundError, ValueError):
        d = {}
    d.setdefault("utilisateurs", {})
    d.setdefault("sessions", {})
    return d

def _ecrire(d):
    tmp = FICHIER + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, FICHIER)

def _hacher(mdp, sel):
    return hashlib.pbkdf2_hmac("sha256", mdp.encode(), bytes.fromhex(sel), ITER).hex()

def _empreinte(jeton):
    return hashlib.sha256(jeton.encode()).hexdigest()

def nom_valide(nom):
    return bool(re.fullmatch(r"[a-z0-9._-]{2,30}", nom or ""))

def erreur_mdp(mdp):
    if not isinstance(mdp, str) or len(mdp) < 6:
        return "Le mot de passe doit faire au moins 6 caractères."
    if len(mdp) > 200:
        return "Mot de passe trop long."
    return None

def _fixer_mdp(u, mdp):
    u["sel"] = secrets.token_hex(16)
    u["hash"] = _hacher(mdp, u["sel"])

def verifier(nom, mdp):
    """Renvoie le role si l'identifiant et le mot de passe sont bons, sinon None."""
    nom = (nom or "").strip().lower()
    with _verrou:
        u = _lire()["utilisateurs"].get(nom)
    if not u or not isinstance(mdp, str):
        _hacher("x", "00")  # meme temps de calcul que pour un vrai compte
        return None
    return u["role"] if hmac.compare_digest(_hacher(mdp, u["sel"]), u["hash"]) else None

def liste():
    with _verrou:
        us = _lire()["utilisateurs"]
    return [{"nom": n, "role": u["role"], "cree": u.get("cree")} for n, u in sorted(us.items())]

def nb_patrons(us):
    return sum(1 for u in us.values() if u["role"] == "patron")

def ajouter(nom, mdp, role):
    nom = (nom or "").strip().lower()
    if not nom_valide(nom):
        return "Identifiant : 2 à 30 caractères, lettres minuscules, chiffres, point, tiret ou tiret bas."
    if role not in ROLES:
        return "Rôle inconnu."
    e = erreur_mdp(mdp)
    if e:
        return e
    with _verrou:
        d = _lire()
        if nom in d["utilisateurs"]:
            return "Cet identifiant existe déjà."
        u = {"role": role, "cree": time.time()}
        _fixer_mdp(u, mdp)
        d["utilisateurs"][nom] = u
        _ecrire(d)
    return None

def supprimer(nom, par):
    with _verrou:
        d = _lire()
        us = d["utilisateurs"]
        if nom not in us:
            return "Compte introuvable."
        if nom == par:
            return "Tu ne peux pas supprimer ton propre compte."
        if us[nom]["role"] == "patron" and nb_patrons(us) <= 1:
            return "Il faut garder au moins un compte patron."
        del us[nom]
        d["sessions"] = {k: s for k, s in d["sessions"].items() if s["nom"] != nom}
        _ecrire(d)
    return None

def changer_mdp(nom, mdp, garder=None):
    """Change le mot de passe et ferme les sessions du compte (sauf celle dont l'empreinte est 'garder')."""
    e = erreur_mdp(mdp)
    if e:
        return e
    with _verrou:
        d = _lire()
        u = d["utilisateurs"].get(nom)
        if not u:
            return "Compte introuvable."
        _fixer_mdp(u, mdp)
        d["sessions"] = {k: s for k, s in d["sessions"].items() if s["nom"] != nom or k == garder}
        _ecrire(d)
    return None

def ouvrir_session(nom):
    jeton = secrets.token_urlsafe(32)
    with _verrou:
        d = _lire()
        now = time.time()
        d["sessions"] = {k: s for k, s in d["sessions"].items() if s["exp"] > now}
        d["sessions"][_empreinte(jeton)] = {"nom": nom, "exp": now + DUREE_SESSION}
        _ecrire(d)
    return jeton

def session(jeton):
    """Renvoie (nom, role, empreinte) pour un jeton valide, sinon None."""
    if not jeton:
        return None
    k = _empreinte(jeton)
    with _verrou:
        d = _lire()
    s = d["sessions"].get(k)
    if not s or s["exp"] < time.time():
        return None
    u = d["utilisateurs"].get(s["nom"])
    return (s["nom"], u["role"], k) if u else None

def fermer_session(jeton):
    if not jeton:
        return
    with _verrou:
        d = _lire()
        if d["sessions"].pop(_empreinte(jeton), None):
            _ecrire(d)

# ---------- e-mail et « mot de passe oublié » ----------
DUREE_REINIT = 3600

def mail_valide(m):
    return len(m) <= 120 and re.fullmatch(r"[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}", m) is not None

def mail_de(nom):
    with _verrou:
        u = _lire()["utilisateurs"].get(nom) or {}
    return u.get("mail") or ""

def fixer_mail(nom, mail):
    """Enregistre l'e-mail du compte (vide = le retirer)."""
    mail = (mail or "").strip().lower()
    if mail and not mail_valide(mail):
        return "Cette adresse e-mail n'a pas l'air correcte."
    with _verrou:
        d = _lire()
        u = d["utilisateurs"].get(nom)
        if not u:
            return "Compte introuvable."
        if mail:
            u["mail"] = mail
        else:
            u.pop("mail", None)
        _ecrire(d)
    return None

def demander_reinit(ident):
    """Identifiant ou e-mail -> (nom, mail, jeton) si le compte a un e-mail, sinon None. Un lien toutes les 2 min au plus."""
    ident = (ident or "").strip().lower()
    if not ident:
        return None
    with _verrou:
        d = _lire()
        nom = ident if ident in d["utilisateurs"] else next((n for n, u in d["utilisateurs"].items() if u.get("mail") == ident), None)
        u = d["utilisateurs"].get(nom) if nom else None
        if not u or not u.get("mail"):
            return None
        now = time.time()
        if now - (u.get("reinit") or {}).get("t", 0) < 120:
            return None
        jeton = secrets.token_urlsafe(32)
        u["reinit"] = {"h": _empreinte(jeton), "exp": now + DUREE_REINIT, "t": now}
        _ecrire(d)
    return nom, u["mail"], jeton

def utiliser_reinit(jeton, mdp):
    """Avec un lien valide : nouveau mot de passe. Renvoie (erreur, nom)."""
    h = _empreinte(jeton or "")
    with _verrou:
        d = _lire()
        nom = next((n for n, u in d["utilisateurs"].items() if hmac.compare_digest((u.get("reinit") or {}).get("h", ""), h)), None)
        if not nom or d["utilisateurs"][nom]["reinit"]["exp"] < time.time():
            return "Ce lien n'est plus valable (1 h maximum, et il ne sert qu'une fois). Redemande-en un.", None
        e = erreur_mdp(mdp)
        if e:
            return e, nom
        u = d["utilisateurs"][nom]
        _fixer_mdp(u, mdp)
        u.pop("reinit", None)
        d["sessions"] = {k: s for k, s in d["sessions"].items() if s["nom"] != nom}
        _ecrire(d)
    return None, nom

# ---------- code de creation (premier compte, ou mot de passe patron oublie) ----------
def code_actif():
    try:
        return time.time() - os.path.getmtime(CODE) < DUREE_CODE
    except FileNotFoundError:
        return False

def nouveau_code():
    code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))
    with open(os.open(CODE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(code)
    return code

def utiliser_code(code, nom, mdp):
    """Avec un code valide : cree le compte patron 'nom', ou lui remet un mot de passe s'il existe deja."""
    nom = (nom or "").strip().lower()
    with _verrou:
        try:
            with open(CODE) as f:
                bon = f.read().strip()
        except FileNotFoundError:
            return "Aucun code en attente. Il faut en fabriquer un sur le serveur."
        if not code_actif():
            return "Ce code a expiré (24 h). Il faut en fabriquer un nouveau sur le serveur."
        if not hmac.compare_digest((code or "").strip().upper(), bon):
            return "Code incorrect."
    if not nom_valide(nom):
        return "Identifiant : 2 à 30 caractères, lettres minuscules, chiffres, point, tiret ou tiret bas."
    e = erreur_mdp(mdp)
    if e:
        return e
    with _verrou:
        d = _lire()
        u = d["utilisateurs"].get(nom) or {"cree": time.time()}
        u["role"] = "patron"
        _fixer_mdp(u, mdp)
        d["utilisateurs"][nom] = u
        d["sessions"] = {k: s for k, s in d["sessions"].items() if s["nom"] != nom}
        _ecrire(d)
        try:
            os.remove(CODE)
        except FileNotFoundError:
            pass
    return None

if __name__ == "__main__":
    if "--code" in sys.argv:
        print(nouveau_code())
    elif "--liste" in sys.argv:
        for u in liste():
            print(u["nom"], u["role"])
    else:
        print(__doc__)
