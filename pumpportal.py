#!/usr/bin/env python3
"""📡 PumpPortal : connexion permanente (service pepites-pumpportal) au flux gratuit de pumpportal.fun.
Il recoit EN DIRECT, sans limite de demandes :
  - chaque token qui SORT de pump.fun (« migration ») : ajoute aussitot a la liste du radar ;
  - chaque NOUVEAU token cree sur pump.fun : seulement compte (statistique), ils sont des dizaines par minute.
Le radar (radar.py) lit pumpportal.json a chaque minute. Aucune cle, aucun compte : flux public en lecture.
Petit client websocket ecrit a la main (bibliotheque standard de Python seulement, rien a installer)."""
import base64, json, os, socket, ssl, struct, sys, time
import reglages

FICHIER = os.path.join(reglages.DIR, "pumpportal.json")
URL_HOTE, URL_CHEMIN = "pumpportal.fun", "/api/data"
GARDE = 3 * 3600          # migrations gardees 3 h dans le fichier (le radar les garde ensuite 24 h)
ECRIRE_TOUTES = 15        # secondes

class Ferme(Exception):
    pass

def connecter(hote, chemin, port=443, tls=True):
    s = socket.create_connection((hote, port), timeout=30)
    if tls:
        s = ssl.create_default_context().wrap_socket(s, server_hostname=hote)
    cle = base64.b64encode(os.urandom(16)).decode()
    s.sendall((f"GET {chemin} HTTP/1.1\r\nHost: {hote}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
               f"Sec-WebSocket-Key: {cle}\r\nSec-WebSocket-Version: 13\r\n"
               "User-Agent: pepites-scanner/1.0 (script perso)\r\n\r\n").encode())
    entete = b""
    while b"\r\n\r\n" not in entete:
        b = s.recv(1)
        if not b:
            raise Ferme("poignee de main refusee")
        entete += b
    if b" 101 " not in entete.split(b"\r\n")[0]:
        raise Ferme(entete.split(b"\r\n")[0].decode(errors="replace"))
    return s

def envoyer(s, texte, op=1):
    data = texte.encode() if isinstance(texte, str) else texte
    masque = os.urandom(4)
    n = len(data)
    tete = bytes([0x80 | op])
    if n < 126:
        tete += bytes([0x80 | n])
    elif n < 65536:
        tete += bytes([0x80 | 126]) + struct.pack(">H", n)
    else:
        tete += bytes([0x80 | 127]) + struct.pack(">Q", n)
    s.sendall(tete + masque + bytes(b ^ masque[i % 4] for i, b in enumerate(data)))

def lire_exact(s, n):
    buf = b""
    while len(buf) < n:
        b = s.recv(n - len(buf))
        if not b:
            raise Ferme("connexion fermee")
        buf += b
    return buf

def recevoir(s):
    """Renvoie le prochain message texte (gere ping/pong et messages en plusieurs morceaux)."""
    morceaux = b""
    while True:
        b1, b2 = lire_exact(s, 2)
        op, n = b1 & 0x0F, b2 & 0x7F
        if n == 126:
            n = struct.unpack(">H", lire_exact(s, 2))[0]
        elif n == 127:
            n = struct.unpack(">Q", lire_exact(s, 8))[0]
        masque = lire_exact(s, 4) if b2 & 0x80 else None
        data = lire_exact(s, n)
        if masque:
            data = bytes(b ^ masque[i % 4] for i, b in enumerate(data))
        if op == 8:
            raise Ferme("fermee par le serveur")
        if op == 9:
            envoyer(s, data, op=10)   # pong
            continue
        if op == 10:
            continue
        morceaux += data
        if b1 & 0x80:
            return morceaux.decode(errors="replace")

def lire():
    try:
        with open(FICHIER) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return {}

def ecrire(d):
    with open(FICHIER + ".tmp", "w") as f:
        json.dump(d, f)
    os.replace(FICHIER + ".tmp", FICHIER)

def boucle(hote=URL_HOTE, chemin=URL_CHEMIN, port=443, tls=True, une_fois=False):
    etat = lire()
    migrations = {a: t for a, t in (etat.get("migrations") or {}).items() if time.time() - t < GARDE}
    nouveaux = [t for t in (etat.get("nouveaux") or []) if time.time() - t < 3600]
    pause = 5
    while True:
        c = reglages.lire()
        if not (c.get("radar_actif") and c.get("radar_pumpportal")):
            ecrire({"migrations": migrations, "nouveaux": [], "connecte": None, "erreur": "désactivé dans Réglages", "t": time.time()})
            time.sleep(60)
            continue
        try:
            s = connecter(hote, chemin, port, tls)
            s.settimeout(120)
            envoyer(s, json.dumps({"method": "subscribeMigration"}))
            envoyer(s, json.dumps({"method": "subscribeNewToken"}))
            print("PumpPortal : connecté", flush=True)
            pause, dernier_ecrit, connecte = 5, 0, time.time()
            while True:
                m = json.loads(recevoir(s))
                now = time.time()
                mint = m.get("mint")
                if mint and m.get("txType") == "migrate":
                    migrations[mint] = now
                    print(f"migration {mint}", flush=True)
                elif mint and m.get("txType") == "create":
                    nouveaux.append(now)
                if now - dernier_ecrit >= ECRIRE_TOUTES:
                    migrations = {a: t for a, t in migrations.items() if now - t < GARDE}
                    nouveaux = [t for t in nouveaux if now - t < 3600]
                    ecrire({"migrations": migrations, "nouveaux": nouveaux, "connecte": connecte, "erreur": None, "t": now})
                    dernier_ecrit = now
                    if une_fois:
                        return
        except (OSError, Ferme, ValueError) as e:
            print(f"PumpPortal : {type(e).__name__} {e}, reconnexion dans {pause} s", flush=True)
            ecrire({"migrations": migrations, "nouveaux": nouveaux, "connecte": None, "erreur": f"{type(e).__name__} {e}"[:200], "t": time.time()})
            if une_fois:
                return
            time.sleep(pause)
            pause = min(pause * 2, 300)   # on ne martele pas le service s'il est en panne

def migrations_recentes(depuis_s=600):
    """Pour le radar : tokens sortis de pump.fun ces 10 dernieres minutes, et si le flux est vivant."""
    d = lire()
    now = time.time()
    vivant = bool(d.get("connecte")) and now - (d.get("t") or 0) < 180
    return vivant, [a for a, t in (d.get("migrations") or {}).items() if now - t < depuis_s]

if __name__ == "__main__":
    boucle()
