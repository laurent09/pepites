#!/usr/bin/env python3
"""Robot d'achat/vente du patron, avec SON wallet sur le serveur (service pepites-achat, compte systeme a part).
- Le wallet est cree ici au premier demarrage ; sa cle secrete reste dans /var/lib/pepites-achat (lisible
  seulement par ce service). Le site et le bot Telegram ne peuvent pas la lire.
- Le bot principal depose une « demande » pour chaque alerte publiee ; ce service achete si les reglages
  le permettent (categorie, mise, limites du jour), puis surveille et revend tout seul :
  moitie au palier x2 (sortie_x), moitie du reste a chaque palier plus haut (x5, x10...), tout le reste
  sur chute, rug, retombee, ou apres sortie_jours jours.
- Mode SIMULATION (par defaut) : vrais prix demandes a Jupiter, mais aucun ordre envoye.
- Les echanges passent par Jupiter (lite-api.jup.ag), le reseau par un noeud RPC Solana (RPC_URL).
Usage : achat.py          boucle continue (service)
        achat.py --adresse affiche l'adresse publique du wallet"""
import base64, html, glob, json, os, sys, time, urllib.request
from datetime import datetime
import reglages

PUBLIC = os.path.join(reglages.DIR, "achats")                  # lu par le site (etat, positions)
DEMANDES = os.path.join(PUBLIC, "demandes")                    # ecrit par le bot principal
PRIVE = os.environ.get("ACHAT_PRIVE", "/var/lib/pepites-achat")  # cle du wallet : ce service seulement
CLE = os.path.join(PRIVE, "wallet.json")
ETAT, POSITIONS = os.path.join(PUBLIC, "etat.json"), os.path.join(PUBLIC, "positions.json")
REMISE = os.path.join(PUBLIC, "remise_1812")
REMISE_DEMANDE = os.path.join(DEMANDES, "remise_demande")   # ecrit par le site (dossier demandes : le seul où le site peut écrire) (bouton « Remettre à zéro »)
ROBOTS_SIM = (2, 3, 4)   # 🤖4 ajouté le 26/12 ; 🤖2 🤖3 robots 2 et 3 : simulation seulement (25/12), fichiers etatN.json, positionsN.json, demandes rN_*.json
TOPX = os.path.join(PUBLIC, "topx_1912")   # marque : achats en cours passes a « tout a x1,6 »   # marque : simulation remise a zero
RPC = os.environ.get("RPC_URL", "https://api.mainnet-beta.solana.com")
JUP = "https://lite-api.jup.ag/swap/v1"
SOL = "So11111111111111111111111111111111111111112"
LAMPORTS = 1_000_000_000
UA = {"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"}
RESERVE = 0.01          # SOL gardes pour les frais du reseau
FRAIS_SIM = 0.001       # frais estimes par operation en simulation (SOL) : frais de base + pourboire de priorite (plafond reel 0,001)
CAUTION_SIM = 0.00204   # caution bloquee par Solana au 1er achat d'un token (compte du token), comptee comme une depense tant qu'on ne la recupere pas
PAUSE = 20              # secondes entre deux tours
DEMANDE_MAX_AGE = 600   # une demande de plus de 10 min est trop vieille : on n'achete pas en retard
try:
    from zoneinfo import ZoneInfo
    PARIS = ZoneInfo("Europe/Paris")
except Exception:
    PARIS = None

# ---------- base58 ----------
B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"

def b58enc(b):
    n = int.from_bytes(b, "big")
    s = ""
    while n:
        n, r = divmod(n, 58)
        s = B58[r] + s
    return "1" * (len(b) - len(b.lstrip(b"\0"))) + s

def b58dec(s):
    n = 0
    for ch in s:
        n = n * 58 + B58.index(ch)
    b = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    return b"\0" * (len(s) - len(s.lstrip("1"))) + b

# ---------- wallet ----------
def wallet():
    """Charge (ou cree au premier demarrage) la cle du wallet. Renvoie (cle_privee, adresse)."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives import serialization as ser
    if not os.path.exists(CLE):
        os.makedirs(PRIVE, mode=0o700, exist_ok=True)
        k = Ed25519PrivateKey.generate()
        graine = k.private_bytes(ser.Encoding.Raw, ser.PrivateFormat.Raw, ser.NoEncryption())
        pub = k.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
        fd = os.open(CLE + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(list(graine + pub), f)       # meme format que les outils Solana (64 octets)
        os.replace(CLE + ".tmp", CLE)
    with open(CLE) as f:
        octets = bytes(json.load(f))
    k = Ed25519PrivateKey.from_private_bytes(octets[:32])
    return k, b58enc(octets[32:])

# ---------- reseau ----------
def http(url, corps=None, delai=20):
    data = json.dumps(corps).encode() if corps is not None else None
    h = dict(UA, **({"Content-Type": "application/json"} if data else {}))
    with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=delai) as r:
        return json.load(r)

def rpc(methode, *params):
    r = http(RPC, {"jsonrpc": "2.0", "id": 1, "method": methode, "params": list(params)})
    if "error" in r:
        raise RuntimeError(f"RPC {methode} : {r['error'].get('message', r['error'])}"[:200])
    return r["result"]

def solde_sol(adresse):
    return rpc("getBalance", adresse, {"commitment": "confirmed"})["value"] / LAMPORTS

def solde_token(adresse, mint):
    r = rpc("getTokenAccountsByOwner", adresse, {"mint": mint}, {"encoding": "jsonParsed", "commitment": "confirmed"})
    return sum(int(a["account"]["data"]["parsed"]["info"]["tokenAmount"]["amount"]) for a in r["value"])

def fermer_comptes(cle, adresse, mint):
    """🔒 Recupere la caution (~0,002 SOL) : ferme le(s) compte(s) VIDE(s) de ce token dans le wallet.
    Instruction CloseAccount (n° 9) du programme du token (Token ou Token-2022). Renvoie les SOL recuperes."""
    r = rpc("getTokenAccountsByOwner", adresse, {"mint": mint}, {"encoding": "jsonParsed", "commitment": "confirmed"})
    vides = [(a["pubkey"], a["account"]["owner"], a["account"]["lamports"]) for a in r["value"]
             if int(a["account"]["data"]["parsed"]["info"]["tokenAmount"]["amount"]) == 0]
    total = 0
    for compte, programme, lamports in vides:
        bh = b58dec(rpc("getLatestBlockhash", {"commitment": "confirmed"})["value"]["blockhash"])
        moi, cpt, prog = b58dec(adresse), b58dec(compte), b58dec(programme)
        # en-tete : 1 signataire, 0 signataire en lecture seule, 1 compte en lecture seule (le programme)
        message = (bytes([1, 0, 1, 3]) + moi + cpt + prog + bh
                   + bytes([1, 2, 3, 1, 0, 0, 1, 9]))   # 1 instruction : programme n°2, comptes [compte, destination=moi, proprietaire=moi], donnees [9]
        tx = bytes([1]) + cle.sign(message) + message
        sig = rpc("sendTransaction", base64.b64encode(tx).decode(),
                  {"encoding": "base64", "preflightCommitment": "confirmed"})
        for _ in range(20):
            time.sleep(2)
            st = rpc("getSignatureStatuses", [sig])["value"][0]
            if st and st.get("err"):
                raise RuntimeError(f"fermeture refusée ({json.dumps(st['err'])[:60]})")
            if st and st.get("confirmationStatus") in ("confirmed", "finalized"):
                total += lamports / LAMPORTS
                break
    return total

def devis(entree, sortie, montant, cfg):
    q = (f"{JUP}/quote?inputMint={entree}&outputMint={sortie}&amount={int(montant)}"
         f"&slippageBps={int(cfg['achat_slippage'] * 100)}&restrictIntermediateTokens=true")
    return http(q)

def decimales(mint):
    """Nombre de decimales du token (6 pour pump.fun)."""
    try:
        return int(rpc("getTokenSupply", mint)["value"]["decimals"])
    except Exception:
        return 6

def sol_net(p):
    """SOL vraiment echanges a l'achat (sans les frais ni la caution comptes en simulation)."""
    return p.get("sol_net") or (p["mise"] - (0 if p.get("reel") else FRAIS_SIM + CAUTION_SIM))

def valeurs_reelles(positions, prix, cfg):
    """💯 Prix REEL : pour chaque achat en cours, Jupiter dit combien de SOL on recevrait en vendant maintenant.
    x = SOL recus / SOL payes : c'est le vrai multiple, sans le retard de DexScreener. Le prix utilise par la
    surveillance devient px0 × x (DexScreener reste la roue de secours et sert a voir la liquidite / les rugs)."""
    for p in positions:
        if not p["ouverte"] or not p.get("tokens_restants") or not p.get("tokens"):
            continue
        try:
            q = devis(p["addr"], SOL, p["tokens_restants"], cfg)
            x = int(q["outAmount"]) / LAMPORTS / (sol_net(p) * p["tokens_restants"] / p["tokens"])
        except Exception:
            continue
        liq = (prix.get(p["addr"]) or (0, p.get("liq0") or 0))[1]
        prix[p["addr"]] = (p["px0"] * x, liq)
        p["x_reel"] = round(x, 4)

def compact_u16(b, i=0):
    n, dec = 0, 0
    while True:
        o = b[i]; i += 1
        n |= (o & 0x7F) << dec
        if not o & 0x80:
            return n, i
        dec += 7

def signer(tx_b64, cle):
    """Signe une transaction preparee par Jupiter (le wallet est le premier signataire)."""
    tx = bytearray(base64.b64decode(tx_b64))
    nb, debut = compact_u16(tx)
    if nb < 1:
        raise RuntimeError("transaction sans signature prevue")
    message = bytes(tx[debut + 64 * nb:])
    tx[debut:debut + 64] = cle.sign(message)
    return base64.b64encode(bytes(tx)).decode()

def echanger(q, cle, adresse):
    """Envoie l'echange pour de vrai et attend la confirmation. Renvoie la signature."""
    r = http(f"{JUP}/swap", {"quoteResponse": q, "userPublicKey": adresse, "wrapAndUnwrapSol": True,
                             "dynamicComputeUnitLimit": True,
                             "prioritizationFeeLamports": {"priorityLevelWithMaxLamports":
                                                           {"maxLamports": 1_000_000, "priorityLevel": "high"}}})
    sig = rpc("sendTransaction", signer(r["swapTransaction"], cle),
              {"encoding": "base64", "skipPreflight": False, "maxRetries": 3, "preflightCommitment": "confirmed"})
    for _ in range(45):
        time.sleep(2)
        st = rpc("getSignatureStatuses", [sig])["value"][0]
        if st and st.get("err"):
            raise RuntimeError(f"échange refusé par le réseau ({json.dumps(st['err'])[:80]})")
        if st and st.get("confirmationStatus") in ("confirmed", "finalized"):
            return sig
    raise RuntimeError("échange non confirmé après 90 s (vérifier sur Solscan)")

def marches(addrs):
    """Prix (USD) et liquidite de la paire la plus liquide, via DexScreener."""
    out, addrs = {}, list(addrs)
    for i in range(0, len(addrs), 30):
        for p in http("https://api.dexscreener.com/tokens/v1/solana/" + ",".join(addrs[i:i + 30])):
            a = (p.get("baseToken") or {}).get("address")
            liq = (p.get("liquidity") or {}).get("usd") or 0
            if a in addrs and (a not in out or liq > out[a][1]):
                out[a] = (float(p.get("priceUsd") or 0), liq)
    return out

# ---------- fichiers ----------
def lire(f, defaut):
    try:
        with open(f) as fh:
            return json.load(fh)
    except (FileNotFoundError, ValueError):
        return defaut

def ecrire(f, d):
    with open(f + ".tmp", "w") as fh:
        json.dump(d, fh, ensure_ascii=False)
    os.chmod(f + ".tmp", 0o644)
    os.replace(f + ".tmp", f)

def jour(t=None):
    return datetime.fromtimestamp(t or time.time(), PARIS).strftime("%Y-%m-%d")

def annoncer(texte):
    try:
        import bot
        if bot.TOKEN and bot.CHAT:
            bot.send(texte)
    except Exception as e:
        print(f"telegram : {type(e).__name__}", flush=True)

def wallet_nom(reel):
    """Etiquette en tete de chaque message, pour savoir d'un coup d'oeil quel wallet agit."""
    return "🤖 <b>ROBOT · RÉEL</b>" if reel else "🤖 <b>ROBOT · simulation</b>"

RAISONS = {"chute": "stop : chute de −50 %", "retombe": "ça retombe", "rug": "rug", "fin du suivi": "fin du suivi",
           "x1": "revenu au prix d'achat après ×1,5", "manuel": "vendu à la main depuis le tableau de bord",
           "escalier": "objectif du token escalier atteint", "objectif": "objectif atteint",
           "stop": "stop de la stratégie", "temps": "durée maximum atteinte", "moitié": "moitié vendue"}

def revente_regle(g):
    """La revente d'une stratégie du labo, en clair."""
    x = lambda v: f"×{v:g}".replace(".", ",")
    out = []
    if g.get("moitie"):
        out.append(f"moitié à {x(g['moitie'])}")
    if g.get("tout") and g["tout"] < 100:
        out.append(f"tout à {x(g['tout'])}")
    if g.get("stop"):
        out.append(f"stop −{round((1 - g['stop']) * 100):g} %")
    if g.get("temps"):
        out.append(f"tout revendu au bout de {g['temps'] / 60:g} min")
    return ", ".join(out) or "revente du TOP"

def raison_claire(r):
    return RAISONS.get(r, r.replace("palier x", "objectif ×"))

def sol(v):
    return f"{v:.4f}".rstrip("0").rstrip(".").replace(".", ",") + " SOL"

# ---------- logique ----------
CATEGORIES = {"TOT (<100k)": "achat_tot", "LANCE": "achat_lance", "REVEIL": "achat_reveil"}

def resultat_jour(positions, prix):
    """Gain ou perte (SOL) des achats du jour : ventes faites + valeur estimee de ce qui reste."""
    total = 0.0
    for p in positions:
        if jour(p["t"]) != jour():
            continue
        reste = p["tokens_restants"] / p["tokens"] if p["tokens"] else 0
        px = (prix.get(p["addr"]) or (0, 0))[0] or p.get("px_dernier") or p.get("px0") or 0
        x = px / p["px0"] if p.get("px0") and p["ouverte"] else 0
        total += p["sol_recu"] + p["mise"] * reste * x - p["mise"]
    return total

def acheter(dem, cfg, cle, adresse, positions, etat, prix):
    nom = dem.get("symbol", "?")
    reel = cfg["achat_reel"]
    top = cfg.get("achat_top") or dem.get("source") == "labo"   # 🧪 le robot suit une stratégie du labo : il prend ses achats (24/12)
    if top and dem.get("source") not in ("top", "labo"):
        return None   # le robot suit le wallet TOP : il ignore les autres alertes
    if not top and (dem.get("source") in ("top", "labo") or not cfg.get(CATEGORIES.get(dem.get("tag"), ""), False)):
        return None   # categorie non achetee : rien a dire
    if any(p["addr"] == dem["addr"] and p["ouverte"] for p in positions):
        return None
    if time.time() - dem.get("t", 0) > DEMANDE_MAX_AGE:
        return f"⏭ {wallet_nom(reel)} · <b>{html.escape(nom)}</b> pas acheté : alerte trop ancienne, pas d'achat en retard."
    exact = not reel and dem.get("source") == "labo"   # 🧪 simulation : il achète EXACTEMENT ce que la stratégie achète (26/12) ; en vrai argent, les protections restent
    if top and not exact and sum(1 for p in positions if p["ouverte"]) >= cfg["achat_max_ouverts"]:
        return f"⏭ {wallet_nom(reel)} · <b>{html.escape(nom)}</b> pas acheté : déjà {cfg['achat_max_ouverts']} tokens en cours (limite)."
    du_jour = [p for p in positions if jour(p["t"]) == jour()]
    if not exact and len(du_jour) >= cfg["achat_max_jour"]:
        return f"⏭ {wallet_nom(reel)} · <b>{html.escape(nom)}</b> pas acheté : déjà {len(du_jour)} achats aujourd'hui (limite {cfg['achat_max_jour']})."
    if not exact and resultat_jour(positions, prix) <= -cfg["achat_perte_max_jour"]:
        return None   # le message d'arret a deja ete envoye
    mise = cfg["achat_mise_sol"]
    if reel and etat.get("solde") is not None and etat["solde"] < mise + RESERVE:
        return f"⚠️ {wallet_nom(reel)} · <b>{html.escape(nom)}</b> pas acheté : solde insuffisant ({sol(etat['solde'])}), achat annulé. Ajoute des SOL sur le wallet du robot."
    q = devis(SOL, dem["addr"], mise * LAMPORTS, cfg)
    impact = float(q.get("priceImpactPct") or 0) * 100
    if not exact and impact > cfg["achat_impact_max"]:
        return f"⏭ {wallet_nom(reel)} · <b>{html.escape(nom)}</b> pas acheté : l'achat ferait bouger le prix de {str(round(impact, 1)).replace('.', ',')} % (limite {cfg['achat_impact_max']:g} %)."
    m = marches([dem["addr"]]).get(dem["addr"], (0, 0))
    if not m[0]:
        return f"⏭ {wallet_nom(reel)} · <b>{html.escape(nom)}</b> pas acheté : prix introuvable, pas d'achat."
    # 💯 prix REEL de cet achat (devis Jupiter), compare au prix vu quand le token a ete choisi
    try:
        px_reel = float(q["swapUsdValue"]) / (int(q["outAmount"]) / 10 ** decimales(dem["addr"]))
    except (KeyError, ValueError, TypeError, ZeroDivisionError):
        px_reel = 0
    ref = dem.get("prix") or m[0]
    ecart = (px_reel / ref - 1) * 100 if px_reel and ref else 0
    if not exact and ecart > cfg["achat_ecart_max"]:
        return (f"⏭ {wallet_nom(reel)} · <b>{html.escape(nom)}</b> pas acheté : <b>trop tard</b>, le vrai prix a déjà monté de "
                f"<b>{ecart:.0f} %</b> depuis qu'il a été choisi (limite {cfg['achat_ecart_max']:g} %). On n'achète pas le haut de la vague.")
    sig = None
    if reel:
        sig = echanger(q, cle, adresse)
        time.sleep(2)
        tokens = solde_token(adresse, dem["addr"])
        if not tokens:
            raise RuntimeError(f"{nom} : achat confirmé mais tokens introuvables")
    else:
        tokens = int(q["outAmount"])
    positions.append({"id": f"{int(time.time())}-{dem['addr'][:6]}", "addr": dem["addr"], "symbol": nom,
                      "tag": dem.get("tag"), "url": dem.get("url"), "t": time.time(), "reel": reel,
                      "mise": mise + (0 if reel else FRAIS_SIM + CAUTION_SIM), "tokens": tokens, "tokens_restants": tokens,
                      "px0": px_reel or m[0], "px_affiche": m[0], "ecart": round(ecart, 1), "sol_net": mise,
                      "liq0": m[1], "pmax": px_reel or m[0], "paliers": [], "ventes": [],
                      "sol_recu": 0.0, "ouverte": True, "sig": sig, "strategie": "top" if top else "alertes",
                      "note": dem.get("note"), "esc_x": dem.get("esc_x"), "escalier": dem.get("escalier", True),
                      "regle": dem.get("regle"), "strat_nom": dem.get("strat"),
                      "signaux": dem.get("source") == "labo"})   # 🤖 revend quand sa stratégie revend (26/12)
    lien = f"\n<a href=\"https://solscan.io/tx/{sig}\">Voir la transaction</a>" if sig else ""
    import bot
    return (f"🛒 {wallet_nom(reel)} · <b>ACHAT</b>\n"
            f"💎 <b>{html.escape(nom)}</b> {bot.rond(dem.get('tag'))}" + (f"   ⭐ {dem['note']}/100" if dem.get("note") is not None else "") + "\n"
            f"💸 {sol(mise)} misés"
            + (f" · prix payé {'+' if ecart >= 0 else '−'}{abs(ecart):.0f} % par rapport au prix vu au choix" if px_reel else "") + "\n"
            + (f"🧪 <i>Stratégie « {html.escape(dem.get('strat') or '?')} » : {revente_regle(dem['regle'])}.</i>{lien}" if dem.get("regle") else
               f"{'🪜 <i>Token escalier : r' if dem.get('escalier', True) else '🎯 <i>R'}evente de tout à ×{str(dem['esc_x']).replace('.', ',')}"
               + (", tout au prix d'achat s'il retombe après ×1,5" if top else "") + f", tout à −{cfg['sortie_chute']:g} % ou au rug.</i>{lien}" if dem.get("esc_x") else
               f"<i>Revente auto : moitié à ×{cfg['sortie_x']:g}"
               + (f", le reste s'il recule de {cfg['top_recul']:g} % depuis son plus haut, tout au prix d'achat s'il retombe après ×1,5" if top else "")
               + f", tout à −{cfg['sortie_chute']:g} % ou au rug.</i>{lien}"))

def vendre(p, part, raison, cfg, cle, adresse, x):
    """Vend `part` (0-1) des tokens restants. Renvoie le message."""
    quantite = p["tokens_restants"] if part >= 1 else int(p["tokens_restants"] * part)
    if quantite <= 0:
        p["ouverte"] = False
        return None
    q = devis(p["addr"], SOL, quantite, cfg)
    sig = None
    if p["reel"]:
        sig = echanger(q, cle, adresse)
        recu = int(q["outAmount"]) / LAMPORTS   # estimation ; le solde reel est relu a chaque tour
    else:
        recu = max(int(q["outAmount"]) / LAMPORTS - FRAIS_SIM, 0)
    p["tokens_restants"] -= quantite
    p["sol_recu"] += recu
    p["ventes"].append({"t": time.time(), "raison": raison, "x": round(x, 2), "tokens": quantite, "sol": recu, "sig": sig})
    if p["tokens_restants"] <= 0 or part >= 1:
        p["ouverte"] = False
    if not p["ouverte"] and not p.get("caution"):   # 🔒 on recupere la caution du compte du token
        if p["reel"]:
            try:
                time.sleep(3)
                p["caution"] = round(fermer_comptes(cle, adresse, p["addr"]), 6)
            except Exception as e:
                print(f"caution {p['symbol']} : {type(e).__name__} {e}", flush=True)
        else:
            p["caution"] = CAUTION_SIM
        p["sol_recu"] += p.get("caution") or 0
    bilan = p["sol_recu"] - p["mise"]
    fin = (f"\n{'✅' if bilan >= 0 else '❌'} <b>Terminé : {'+' if bilan >= 0 else '−'}{sol(abs(bilan))}</b> "
           f"({sol(p['mise'])} misés → {sol(p['sol_recu'])} récupérés"
           + (f", dont {sol(p['caution'])} de caution" if p.get("caution") else "") + ")") if not p["ouverte"] else "\n<i>Le reste continue.</i>"
    lien = f"\n<a href=\"https://solscan.io/tx/{sig}\">Voir la transaction</a>" if sig else ""
    icone = "🟩" if x >= 1 else "🟥"
    import bot
    return (f"{icone} {wallet_nom(p['reel'])} · <b>VENTE</b>\n"
            f"💎 <b>{html.escape(p['symbol'])}</b> {bot.rond(p.get('tag'))} — {'tout' if part >= 1 else f'{part * 100:.0f} %'} à <b>{bot.xx(x)}</b> "
            f"({raison_claire(raison)})\n💰 {sol(recu)} récupérés{fin}{lien}")

def surveiller(positions, prix, cfg, cle, adresse):
    messages = []
    for p in positions:
        if not p["ouverte"] or p["addr"] not in prix:
            continue
        px, liq = prix[p["addr"]]
        if not px:
            continue
        p["pmax"] = max(p.get("pmax", px), px)
        p["px_dernier"] = px
        x = px / p["px0"]
        action = None
        g = p.get("regle")
        if p.get("liq0") and liq < p["liq0"] * (1 - cfg["sortie_rug"] / 100):
            action = (1, "rug probable", None)
        elif p.get("signaux"):
            pass   # 🤖 il vend quand sa stratégie vend (signaux s{n}_), seule sécurité gardée : le rug ci-dessus
        elif g:   # 🧪 stratégie du labo suivie par le robot : sa propre revente (stop, objectif, durée maximum)
            if g.get("stop") and x <= g["stop"]:
                action = (1, "stop", None)
            elif g.get("tout") and x >= g["tout"]:
                action = (1, "objectif", None)
            elif g.get("moitie") and x >= g["moitie"] and "moitie" not in p["paliers"]:
                action = (0.5, "moitié", "moitie")
            elif g.get("temps") and time.time() - p["t"] >= g["temps"] and not any(k.startswith("x") for k in p["paliers"]):
                action = (1, "temps", None)   # comme le labo : la durée ne joue plus une fois ×2 atteint (il continue de courir)
            elif g.get("x1") and p["pmax"] >= g["x1"] * p["px0"] and x <= 1.0:
                action = (1, "x1", None)   # 🔒 comme le labo : dès ×x1, revendu s'il retombe au prix d'achat
            elif any(k.startswith("x") for k in p["paliers"]) and px <= (1 - g.get("recul", 0.5)) * p["pmax"]:
                action = (1, "retombe", None)   # comme le labo : après ×2, le reste est revendu s'il recule depuis son plus haut
            elif time.time() - p["t"] > cfg["sortie_jours"] * 86400:
                action = (1, "fin du suivi", None)
            elif not g.get("tout"):   # « laisse courir » comme le labo : la moitié à ×2, puis la moitié du reste à ×5, ×10, ×50, ×100
                for m in [cfg["sortie_x"]] + [m for m in (5, 10, 50, 100) if m > cfg["sortie_x"]]:
                    if x >= m and f"x{m:g}" not in p["paliers"]:
                        action = (0.5, f"palier x{m:g}", f"x{m:g}")
                        break
        elif x <= 1 - cfg["sortie_chute"] / 100:
            action = (1, "chute", None)
        elif p.get("esc_x") and x >= p["esc_x"]:
            action = (1, "escalier" if p.get("escalier", True) else "objectif", None)   # 🪜 token escalier : on prend le gain et on sort avant que la reserve soit retiree
        elif p.get("strategie") == "top" and p["pmax"] >= 1.5 * p["px0"] and x <= 1.0:
            action = (1, "x1", None)   # methode du wallet TOP : on ne laisse pas un gain redevenir une perte
        elif f"x{cfg['sortie_x']:g}" in p["paliers"] and px <= (1 - (cfg["top_recul"] / 100 if p.get("strategie") == "top" else 0.5)) * p["pmax"]:
            action = (1, "retombe", None)
        elif time.time() - p["t"] > cfg["sortie_jours"] * 86400:
            action = (1, "fin du suivi", None)
        else:
            for m in [cfg["sortie_x"]] + [m for m in (5, 10, 50, 100) if m > cfg["sortie_x"]]:
                if x >= m and f"x{m:g}" not in p["paliers"]:
                    action = (0.5, f"palier x{m:g}", f"x{m:g}")
                    break   # un palier par tour
        if action and action[0] >= 1 and action[1] not in ("fin du suivi", "escalier", "objectif", "temps", "moitié"):
            # tout vendre seulement si c'est encore vrai 3 tours de suite (environ 1 min) : un token qui change
            # de bourse (pump.fun -> PumpSwap) semble « vide » quelques instants, ce n'est pas un rug
            p["alerte_vente"] = p.get("alerte_vente", 0) + 1
            if p["alerte_vente"] < 3:
                continue
        else:
            p.pop("alerte_vente", None)
        if not action:
            continue
        part, raison, palier = action
        try:
            messages.append(vendre(p, part, raison, cfg, cle, adresse, x))
            if palier:
                p["paliers"].append(palier)   # seulement une fois la vente faite
            p["echecs"] = 0
        except Exception as e:
            p["echecs"] = p.get("echecs", 0) + 1
            if p["echecs"] in (1, 10, 50):   # pas un message toutes les 20 s
                messages.append(f"⚠️ Vente de {p['symbol']} ({raison}) ratée : {str(e)[:120]}. "
                                "Le robot réessaie tout seul toutes les 20 secondes.")
    return [m for m in messages if m]

def ventes_signaux(fichiers, positions, prix, cfg, cle, adresse):
    """🤖 Sa stratégie vient de vendre : il vend la même part, tout de suite (26/12)."""
    messages = []
    for f in fichiers:
        dem = lire(f, {})
        try:
            os.remove(f)
        except OSError:
            pass
        p = next((p for p in positions if p["ouverte"] and p.get("signaux") and p["addr"] == dem.get("addr")), None)
        if not p or time.time() - dem.get("t", 0) > 600:
            continue
        px = (prix.get(p["addr"]) or [None])[0] or p.get("px_dernier") or p["px0"]
        try:
            messages.append(vendre(p, dem.get("part") or 1, f"stratégie : {dem.get('raison') or '?'}", cfg, cle, adresse, px / p["px0"]))
        except Exception as e:
            messages.append(f"⚠️ Vente de {p['symbol']} (signal de la stratégie) ratée : {str(e)[:120]}.")
    return [m for m in messages if m]

def vendre_a_la_main(fichiers, positions, prix, cfg, cle, adresse):
    """Le patron a appuye sur « Vendre » sur un token en cours : on vend tout, tout de suite."""
    messages = []
    for f in fichiers:
        dem = lire(f, {})
        p = next((p for p in positions if p["ouverte"] and p["addr"] == dem.get("addr")), None)
        if p:
            px = (prix.get(p["addr"]) or [None])[0] or p.get("px_dernier") or p["px0"]
            try:
                messages.append(vendre(p, 1, "manuel", cfg, cle, adresse, px / p["px0"]))
            except Exception as e:
                messages.append(f"⚠️ Vente à la main de {p['symbol']} ratée : {str(e)[:120]}. Réessaie dans une minute.")
        try:
            os.remove(f)
        except OSError:
            pass
    return [m for m in messages if m]

def tour(cle, adresse):
    cfg = reglages.lire()
    etat = lire(ETAT, {})
    positions = lire(POSITIONS, [])
    if not os.path.exists(REMISE):   # une seule fois : la simulation repart de zero (demande du 18/12) ; l'ancienne est archivee
        archive = os.path.join(PUBLIC, "positions_archive_1812.json")
        ecrire(archive, [p for p in positions if not p.get("reel")])
        positions = [p for p in positions if p.get("reel")]
        ecrire(POSITIONS, positions)
        with open(REMISE, "w") as fh:
            fh.write(str(time.time()))
        etat.pop("arret_jour", None)
    if os.path.exists(REMISE_DEMANDE):   # 🔄 bouton « Remettre à zéro » du site : la simulation repart de zéro (le vrai wallet ne bouge pas)
        t = int(time.time())
        ecrire(os.path.join(PUBLIC, f"positions_archive_{t}.json"), [p for p in positions if not p.get("reel")])
        positions = [p for p in positions if p.get("reel")]
        ecrire(POSITIONS, positions)
        try:
            os.remove(REMISE_DEMANDE)
        except OSError:
            pass
        etat.pop("arret_jour", None)
        etat["remise_t"] = t
    if not os.path.exists(TOPX) and cfg.get("top_x"):   # une seule fois (19/12) : les achats TOP en cours sans vente passent a « tout a x1,6 »
        for p in positions:
            if p["ouverte"] and p.get("strategie") == "top" and not p.get("ventes") and not p.get("esc_x"):
                p["esc_x"], p["escalier"] = cfg["top_x"], False
        ecrire(POSITIONS, positions)
        with open(TOPX, "w") as fh:
            fh.write(str(time.time()))
    etat.update(adresse=adresse, t=time.time(), mode="réel" if cfg["achat_reel"] else "simulation",
                actif=cfg["achat_actif"], erreur=None)
    try:
        etat["solde"] = round(solde_sol(adresse), 6)
    except Exception as e:
        etat["erreur"] = f"solde : {str(e)[:120]}"
    ouvertes = {p["addr"] for p in positions if p["ouverte"]}
    ventes_main = sorted(glob.glob(os.path.join(DEMANDES, "vendre_*.json")))   # bouton « Vendre » du site
    demandes = sorted(d for d in glob.glob(os.path.join(DEMANDES, "*.json"))
                      if d not in ventes_main and not os.path.basename(d)[:3] in ("r2_", "r3_", "s1_", "s2_", "s3_"))   # rN_ : robots 2 et 3 ; sN_ : signaux de vente
    besoin = ouvertes | {lire(d, {}).get("addr") for d in demandes} - {None}
    try:
        prix = marches(besoin) if besoin else {}
    except Exception as e:
        prix, etat["erreur"] = {}, f"prix : {str(e)[:120]}"
    valeurs_reelles(positions, prix, cfg)   # 💯 objectif et stop calcules sur le VRAI prix paye et le vrai prix de vente
    messages = surveiller(positions, prix, cfg, cle, adresse)   # les ventes continuent meme si l'achat est coupe
    messages += vendre_a_la_main(ventes_main, positions, prix, cfg, cle, adresse)
    messages += ventes_signaux(sorted(glob.glob(os.path.join(DEMANDES, "s1_*.json"))), positions, prix, cfg, cle, adresse)
    arret = resultat_jour(positions, prix) <= -cfg["achat_perte_max_jour"]
    if arret and etat.get("arret_jour") != jour():
        etat["arret_jour"] = jour()
        messages.append(f"⛔ <b>Limite de perte du jour atteinte</b> ({sol(cfg['achat_perte_max_jour'])}) : "
                        "le robot n'achète plus jusqu'à demain. Les ventes automatiques continuent.")
    for d in demandes:
        dem = lire(d, {})
        try:
            os.remove(d)
        except OSError:
            pass
        if not cfg["achat_actif"] or not dem.get("addr"):
            continue
        try:
            m = acheter(dem, cfg, cle, adresse, positions, etat, prix)
        except Exception as e:
            m = f"⚠️ Achat de {dem.get('symbol', '?')} raté : {str(e)[:150]}"
        etat["decisions"] = ([{"t": time.time(), "symbol": dem.get("symbol"), "source": dem.get("source"),
                               "msg": (m or "ignoré (pas pour ce robot)").replace("<b>", "").replace("</b>", "")[:200]}]
                             + (etat.get("decisions") or []))[:20]   # 🔎 pourquoi il a acheté ou pas (diagnostic du 24/12)
        if m and not (m.startswith("⏭") and not cfg.get("achat_refus_telegram", True)):   # ⏭ « pas acheté » : interrupteur (tri du 20/12)
            messages.append(m)
    ecrire(POSITIONS, positions[-500:])
    fermees = [p for p in positions if not p["ouverte"]]
    etat["resultat_jour"] = round(resultat_jour(positions, prix), 6)
    etat["resultat_total"] = round(sum(p["sol_recu"] - p["mise"] for p in fermees), 6)
    etat["ouvertes"] = sum(1 for p in positions if p["ouverte"])
    etat["prix"] = {a: v[0] for a, v in prix.items()}
    ecrire(ETAT, etat)
    for m in messages:
        print(m.replace("<b>", "").replace("</b>", ""), flush=True)
        annoncer(m)
        time.sleep(1)
    for n in ROBOTS_SIM:
        try:
            tour_n(n, cle, adresse)
        except Exception as e:
            print(f"robot {n} : {type(e).__name__} {e}", flush=True)
            fe = os.path.join(PUBLIC, f"etat{n}.json")
            en = lire(fe, {})
            en.update(t=time.time(), erreur=f"{type(e).__name__} : {str(e)[:150]}")
            ecrire(fe, en)

def tour_n(n, cle, adresse):
    """🤖2 🤖3 Robot n (demande de Laurent du 25/12) : copie une autre stratégie du labo, TOUJOURS en simulation (jamais de vrai argent),
    avec les mêmes règles que le robot 1 (vrais prix Jupiter, frais, écart max, limites). Pas de message Telegram."""
    cfg = dict(reglages.lire(), achat_reel=False, achat_actif=True, achat_top=True)
    ETAT2, POSITIONS2 = os.path.join(PUBLIC, f"etat{n}.json"), os.path.join(PUBLIC, f"positions{n}.json")
    REMISE2_DEMANDE = os.path.join(DEMANDES, f"remise{n}_demande")
    etat, positions = lire(ETAT2, {}), lire(POSITIONS2, [])
    if os.path.exists(REMISE2_DEMANDE):   # 🔄 repart de zéro (nouvelle stratégie ou bouton)
        t = int(time.time())
        try:   # le fichier commence par l'heure de la demande : on repart de CE moment-là (achats faits après gardés)
            with open(REMISE2_DEMANDE) as fh:
                t = int(float(fh.read().split()[0]))
        except (OSError, ValueError, IndexError):
            pass
        if positions:
            ecrire(os.path.join(PUBLIC, f"positions{n}_archive_{int(time.time())}.json"), positions)
        positions = [p for p in positions if p["t"] >= t]
        try:
            os.remove(REMISE2_DEMANDE)
        except OSError:
            pass
        etat.pop("arret_jour", None)
        etat["remise_t"] = t
    etat.setdefault("remise_t", int(time.time()))
    etat.update(t=time.time(), mode="simulation", actif=True, erreur=None)
    demandes = sorted(glob.glob(os.path.join(DEMANDES, f"r{n}_*.json")))
    besoin = {p["addr"] for p in positions if p["ouverte"]} | {lire(d, {}).get("addr") for d in demandes} - {None}
    try:
        prix = marches(besoin) if besoin else {}
    except Exception as e:
        prix, etat["erreur"] = {}, f"prix : {str(e)[:120]}"
    valeurs_reelles(positions, prix, cfg)
    surveiller(positions, prix, cfg, cle, adresse)
    ventes_signaux(sorted(glob.glob(os.path.join(DEMANDES, f"s{n}_*.json"))), positions, prix, cfg, cle, adresse)
    for d in demandes:
        dem = lire(d, {})
        try:
            os.remove(d)
        except OSError:
            pass
        if not dem.get("addr"):
            continue
        try:
            m = acheter(dem, cfg, cle, adresse, positions, etat, prix)
        except Exception as e:
            m = f"⚠️ Achat de {dem.get('symbol', '?')} raté : {str(e)[:150]}"
        etat["decisions"] = ([{"t": time.time(), "symbol": dem.get("symbol"), "source": "labo",
                               "msg": (m or "ignoré").replace("<b>", "").replace("</b>", "").replace("ROBOT", f"ROBOT {n}")[:200]}]
                             + (etat.get("decisions") or []))[:20]
    ecrire(POSITIONS2, positions[-500:])
    fermees = [p for p in positions if not p["ouverte"]]
    etat["resultat_jour"] = round(resultat_jour(positions, prix), 6)
    etat["resultat_total"] = round(sum(p["sol_recu"] - p["mise"] for p in fermees), 6)
    etat["ouvertes"] = sum(1 for p in positions if p["ouverte"])
    etat["prix"] = {a: v[0] for a, v in prix.items()}
    ecrire(ETAT2, etat)

def main():
    cle, adresse = wallet()
    if "--adresse" in sys.argv:
        return print(adresse)
    os.makedirs(DEMANDES, exist_ok=True)
    print(f"robot d'achat demarre, wallet {adresse}", flush=True)
    while True:
        try:
            tour(cle, adresse)
        except Exception as e:
            print(f"tour : {type(e).__name__} {e}", flush=True)
            etat = lire(ETAT, {})
            etat.update(t=time.time(), erreur=f"{type(e).__name__} : {str(e)[:150]}")
            try:
                ecrire(ETAT, etat)
            except OSError:
                pass
        attendre()

def attendre():
    """Pause entre deux tours, mais on repart tout de suite si une demande arrive (achat ou bouton Vendre) :
    le robot est « prevenu en direct » au lieu d'attendre sa prochaine ronde."""
    fin, deja = time.time() + PAUSE, set(glob.glob(os.path.join(DEMANDES, "*.json")))   # fichier coince : on ne boucle pas dessus
    while time.time() < fin:
        time.sleep(1)
        if set(glob.glob(os.path.join(DEMANDES, "*.json"))) - deja:
            return

if __name__ == "__main__":
    main()
