#!/usr/bin/env python3
"""Analyse complete d'un token Solana, avec un avis et une note sur 10.
Sources (gratuites, publiques) :
  - DexScreener : marche, liens declares par le createur (site, X, Telegram), tokens du meme nom
  - Rugcheck    : securite, detenteurs, plateforme de lancement
  - le site web du token (lu une fois, comme un visiteur) et l'age de son nom de domaine (RDAP, registre officiel)
  - Telegram    : nom et nombre de membres du groupe public (API officielle des robots Telegram)
Limites : on ne lit PAS les messages sur X (API payante) ni dans le Telegram du token (le robot n'en est pas membre).
Utilisation : python3 analyse.py <adresse>   (affiche le message Telegram)"""
import html, ipaddress, json, re, socket, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone

UA = "pepites-scanner/1.0 (script perso)"
FAUX_SITES = ("x.com", "twitter.com", "t.me", "telegram.me", "linktr.ee", "pump.fun", "dexscreener.com",
              "tiktok.com", "instagram.com", "youtube.com", "youtu.be", "discord.gg", "discord.com", "facebook.com")

def _json(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)

def _hote(url):
    return (urllib.parse.urlsplit(url).hostname or "").lower().removeprefix("www.")

def _sur(url):
    """Refuse tout ce qui n'est pas une adresse internet publique en http(s) (protege le serveur)."""
    u = urllib.parse.urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname or u.port not in (None, 80, 443):
        return False
    try:
        ips = {ai[4][0] for ai in socket.getaddrinfo(u.hostname, u.port or 443)}
    except OSError:
        return False
    return all(ipaddress.ip_address(ip.split("%")[0]).is_global for ip in ips)

class _PasDeRedirection(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None

def lire_page(url, maxi=400_000):
    """Lit une page web en suivant 3 redirections au plus, chacune verifiee. Renvoie (url finale, statut, texte)."""
    ouvre = urllib.request.build_opener(_PasDeRedirection)
    for _ in range(4):
        if not _sur(url):
            raise ValueError("adresse refusée")
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html"})
        try:
            with ouvre.open(req, timeout=12) as r:
                return url, r.status, r.read(maxi).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                url = urllib.parse.urljoin(url, e.headers["Location"])
                continue
            return url, e.code, ""
    raise ValueError("trop de redirections")

def age_domaine(hote):
    dom = ".".join(hote.split(".")[-2:])
    try:
        d = _json(f"https://rdap.org/domain/{urllib.parse.quote(dom)}", timeout=12)
    except Exception:
        return None
    for ev in d.get("events") or []:
        if ev.get("eventAction") == "registration":
            try:
                t = datetime.fromisoformat(ev["eventDate"].replace("Z", "+00:00"))
                return (datetime.now(timezone.utc) - t).days
            except (KeyError, ValueError):
                return None
    return None

def lien_x(url):
    parts = [p for p in urllib.parse.urlsplit(url).path.split("/") if p]
    if not parts:
        return "vide", None
    if parts[0] == "i" and len(parts) > 1 and parts[1] == "communities":
        return "communaute", None
    if parts[0] in ("search", "hashtag", "explore"):
        return "recherche", None
    if len(parts) >= 3 and parts[1] == "status":
        return "tweet", parts[0]
    return "profil", parts[0]

def telegram_public(url, jeton):
    """Nom et membres d'un groupe/canal Telegram PUBLIC, via l'API officielle des robots."""
    parts = [p for p in urllib.parse.urlsplit(url).path.split("/") if p]
    if not parts or parts[0].startswith("+") or parts[0] == "joinchat":
        return {"type": "invitation"}
    nom = parts[0]
    if not re.fullmatch(r"[A-Za-z0-9_]{4,32}", nom) or not jeton:
        return {"type": "public", "nom": nom}
    base = f"https://api.telegram.org/bot{jeton}/"
    q = urllib.parse.urlencode({"chat_id": "@" + nom})
    info = {"type": "public", "nom": nom}
    try:
        c = _json(base + "getChat?" + q, timeout=12).get("result") or {}
        info.update(titre=c.get("title"), genre=c.get("type"))
        info["membres"] = _json(base + "getChatMemberCount?" + q, timeout=12).get("result")
    except urllib.error.HTTPError as e:
        if e.code == 400:          # Telegram repond « chat not found »
            info["introuvable"] = True
    except Exception:
        pass                       # Telegram ne repond pas : on ne conclut rien
    return info

def copies(symbole, addr):
    """Tokens Solana du meme symbole. Le token « de reference » est celui qui a, de loin, le plus gros volume d'echanges
    sur 24 h (toutes ses paires additionnees) : c'est lui que les gens achetent vraiment. On ne se fie pas a la liquidite
    affichee, qui peut etre gonflee artificiellement. Un petit token du meme nom sorti avant lui et mort depuis n'en fait
    pas une copie."""
    try:
        d = _json("https://api.dexscreener.com/latest/dex/search?q=" + urllib.parse.quote(symbole))
    except Exception:
        return None
    vus = {}
    for p in d.get("pairs") or []:
        b = p.get("baseToken") or {}
        if p.get("chainId") == "solana" and (b.get("symbol") or "").lower() == symbole.lower():
            t0, vol = p.get("pairCreatedAt") or 9e15, (p.get("volume") or {}).get("h24") or 0
            v = vus.setdefault(b["address"], {"t0": 9e15, "vol": 0})
            v["t0"], v["vol"] = min(v["t0"], t0), v["vol"] + vol
    vus.setdefault(addr, {"t0": 9e15, "vol": 0})
    moi = vus[addr]
    autres = {a: v for a, v in vus.items() if a != addr}
    ref = max(vus, key=lambda a: vus[a]["vol"])
    second = max((v["vol"] for a, v in vus.items() if a != ref), default=0)
    domine = vus[ref]["vol"] >= 3 * max(second, 1000)       # nettement plus echange que tous les autres
    avant = [v for v in autres.values() if v["t0"] < moi["t0"]]
    recents = [v for v in avant if moi["t0"] - v["t0"] < 30 * 86400 * 1000]
    return {"autres": len(autres), "premier": not avant, "avant": len(avant), "avant_recents": len(recents),
            "reference": ref == addr and domine, "ref_ailleurs": ref != addr and domine,
            "ref_plus_ancien": vus[ref]["t0"] < moi["t0"], "ref_vol": vus[ref]["vol"], "moi_vol": moi["vol"]}

def analyser(addr, sec=None, det_rythme=None, jeton=None):
    import securite
    now = time.time()
    forts, faibles, sections, limites = [], [], [], []
    points = 0

    paires = _json(f"https://api.dexscreener.com/token-pairs/v1/solana/{addr}") or []
    if not paires:   # peut-etre l'adresse d'une paire (lien DexScreener) plutot que celle du token
        try:
            pp = (_json(f"https://api.dexscreener.com/latest/dex/pairs/solana/{addr}").get("pairs") or [])
        except Exception:
            pp = []
        if pp and (pp[0].get("baseToken") or {}).get("address"):
            addr = pp[0]["baseToken"]["address"]
            sec = None
            paires = _json(f"https://api.dexscreener.com/token-pairs/v1/solana/{addr}") or []
    if not paires:
        raise ValueError("token introuvable sur DexScreener")
    p = max(paires, key=lambda x: (x.get("liquidity") or {}).get("usd") or 0)
    b, info = p.get("baseToken") or {}, p.get("info") or {}
    symbole, nom = b.get("symbol") or "?", b.get("name") or "?"
    try:
        rc = securite._report(addr)
    except Exception:
        rc = {}
    if sec is None:
        sec = securite.verifier(addr)
    i = sec.get("infos") or {}

    # 1. Identite
    age_h = (now * 1000 - (p.get("pairCreatedAt") or now * 1000)) / 3.6e6
    lp = (rc.get("launchpad") or {}).get("name")
    meta = rc.get("tokenMeta") or {}
    l = [f"{nom} ({symbole}), lancé il y a {age_h:.1f} h" + (f" sur {lp}" if lp else "")]
    if meta.get("mutable"):
        l.append("⚠️ le créateur peut encore changer le nom et l'image du token")
        faibles.append("nom et image encore modifiables")
        points -= 1
    desc = ((rc.get("fileMeta") or {}).get("description") or "").strip()
    l.append("Description : " + (desc[:200] if desc else "aucune"))
    sections.append(("Identité", l))

    # 2. Vrai ou copie ?
    cp = copies(symbole, addr)
    if cp is None:
        sections.append(("Vrai ou copie ?", ["recherche indisponible"]))
    elif cp["autres"] == 0:
        sections.append(("Vrai ou copie ?", ["Aucun autre token Solana avec ce nom trouvé."]))
    elif cp["reference"]:
        t = (f"C'est le token PRINCIPAL de ce nom : de loin le plus échangé parmi les {cp['autres'] + 1} tokens qui portent ce nom"
             + (" (et c'est le premier)." if cp["premier"] else ". Les autres sont des petites copies ou des tokens morts."))
        sections.append(("Vrai ou copie ?", [t]))
        forts.append("c'est le token principal de ce nom")
        points += 1
    elif cp["ref_ailleurs"] and cp["ref_plus_ancien"]:
        sections.append(("Vrai ou copie ?", [f"⚠️ Un token du même nom, plus ancien et bien plus échangé (volume 24 h ${cp['ref_vol']:,.0f}), existe déjà : "
                                             "celui-ci est probablement une copie qui profite de son succès."]))
        faibles.append("probablement une copie d'un token plus gros")
        points -= 2
    elif cp["ref_ailleurs"]:
        sections.append(("Vrai ou copie ?", [f"⚠️ Un token du même nom, plus récent, est devenu bien plus échangé (volume 24 h ${cp['ref_vol']:,.0f}) : "
                                             "c'est lui que les gens achètent, pas celui-ci."]))
        faibles.append("un autre token du même nom est bien plus gros")
        points -= 1
    elif cp["premier"]:
        sections.append(("Vrai ou copie ?", [f"C'est le PREMIER token de ce nom ({cp['autres']} autre(s) apparu(s) après, de taille proche)."]))
        forts.append("c'est l'original (le premier de ce nom)")
        points += 1
    elif cp["avant_recents"]:
        sections.append(("Vrai ou copie ?", [f"⚠️ {cp['avant_recents']} token(s) du même nom et de taille proche sont sortis peu avant lui : "
                                             "difficile de savoir lequel est le vrai."]))
        faibles.append("plusieurs tokens du même nom, de taille proche")
        points -= 1
    else:
        sections.append(("Vrai ou copie ?", [f"Le nom avait déjà servi il y a longtemps ({cp['avant']} ancien(s) token(s)), "
                                             f"mais c'est le premier de ce nom ce mois-ci."]))

    # 3. Site web
    sites = [w.get("url") for w in info.get("websites") or [] if w.get("url")]
    l = []
    if not sites:
        l.append("Aucun site web.")
        faibles.append("pas de site web")
        points -= 1
    else:
        s = sites[0]
        h = _hote(s)
        if any(h == f or h.endswith("." + f) for f in FAUX_SITES):
            l.append(f"⚠️ Le « site » est en fait un lien vers {h} : ce n'est pas un vrai site.")
            faibles.append("faux site web (simple lien vers " + h + ")")
            points -= 1
        else:
            try:
                fin, code, page = lire_page(s)
                titre = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
                titre = html.unescape(re.sub(r"\s+", " ", titre.group(1))).strip()[:80] if titre else ""
                if code >= 400 or not page:
                    l.append(f"⚠️ Site {h} : ne s'ouvre pas (erreur {code}).")
                    faibles.append("site web en panne")
                    points -= 1
                else:
                    l.append(f"Site {h} en ligne" + (f" — « {titre} »" if titre else ""))
                    if addr in page:
                        l.append("✅ le site affiche l'adresse exacte du token")
                        forts.append("le site officiel affiche la bonne adresse")
                        points += 2
                    else:
                        l.append("le site n'affiche pas l'adresse du token (impossible de confirmer que c'est le bon)")
                        points += 1
            except Exception as e:
                l.append(f"Site {h} : impossible à lire ({type(e).__name__}).")
            jours = age_domaine(h)
            if jours is not None:
                l.append(f"Nom de domaine créé il y a {jours} jour(s)")
                if jours > 60:
                    forts.append(f"site ancien ({jours} jours)")
                    points += 1
    sections.append(("Site web", l))

    # 4. X / Twitter
    socials = info.get("socials") or []
    xs = [x.get("url") for x in socials if x.get("type") == "twitter" and x.get("url")]
    if not xs:
        sections.append(("X (Twitter)", ["Aucun compte X."]))
        faibles.append("pas de compte X")
        points -= 1
    else:
        genre, qui = lien_x(xs[0])
        if genre == "profil":
            t = [f"Compte du projet : @{qui}"]
            forts.append("a un compte X dédié")
            points += 1
        elif genre == "tweet":
            t = [f"Le lien X n'est pas un compte du projet mais un tweet de @{qui} : le token surfe sur ce tweet "
                 "(il n'a souvent aucun lien avec son auteur)."]
            faibles.append(f"pas de compte X à lui, juste un tweet de @{qui}")
        elif genre == "communaute":
            t = ["Communauté X (groupe ouvert, pas un compte officiel)."]
        else:
            t = ["⚠️ Le lien X ne mène qu'à une recherche, pas à un compte."]
            faibles.append("pas de vrai compte X")
            points -= 1
        sections.append(("X (Twitter)", t))
    limites.append("ce qui se dit sur X (accès payant)")

    # 5. Telegram
    tgs = [x.get("url") for x in socials if x.get("type") == "telegram" and x.get("url")]
    if not tgs:
        sections.append(("Telegram", ["Aucun groupe Telegram."]))
    else:
        tg = telegram_public(tgs[0], jeton)
        if tg["type"] == "invitation":
            t = ["Lien d'invitation privé : impossible de compter les membres."]
        elif tg.get("introuvable"):
            t = [f"⚠️ @{tg['nom']} : groupe introuvable (supprimé ou faux lien)."]
            faibles.append("le Telegram annoncé n'existe pas")
            points -= 1
        elif tg.get("membres") is not None:
            m = tg["membres"]
            t = [f"@{tg['nom']}" + (f" « {tg['titre']} »" if tg.get("titre") else "") + f" : {m} membres"]
            if m >= 1000:
                forts.append(f"Telegram actif ({m} membres)")
                points += 2
            elif m >= 300:
                forts.append(f"Telegram correct ({m} membres)")
                points += 1
            elif m < 50:
                faibles.append(f"Telegram presque vide ({m} membres)")
        else:
            t = [f"@{tg['nom']}"]
        sections.append(("Telegram", t))
    limites.append("les messages du Telegram du token (le robot n'en est pas membre)")

    # 6. Securite et detenteurs
    l = []
    if sec.get("ok") is False:
        l.append("⛔ BLOQUÉ : " + "; ".join(sec["bloque"]))
        faibles.append("échoue au contrôle de sécurité")
        points -= 3
    elif sec.get("ok") is None or "top10" not in i:
        l.append("Rugcheck indisponible")
    else:
        l.append(f"Sécurité OK · top 10 : {i['top10']} % · plus gros portefeuille : {i['max1']} % · créateur : {i['createur']} %")
        l.append(f"Détenteurs : {i['detenteurs']} · initiés : {i['inities']} % · LP verrouillée : {i['lp_verrou']} %")
        points += 1
        if i["top10"] < 20:
            forts.append(f"bien réparti (top 10 = {i['top10']} %)")
            points += 1
        if i["inities"] >= 20:
            faibles.append(f"réseaux d'initiés à {i['inities']} %")
            points -= 1
        if (i.get("lp_verrou") or 0) >= 95:
            forts.append("liquidité verrouillée")
        for a in sec.get("alertes") or []:
            l.append("⚠️ " + a)
    sections.append(("Sécurité (Rugcheck)", l))

    # 7. Marche
    tx = (p.get("txns") or {}).get("h1") or {}
    ach, ven = tx.get("buys") or 0, tx.get("sells") or 0
    pc = p.get("priceChange") or {}
    mc, liq = p.get("marketCap") or p.get("fdv") or 0, (p.get("liquidity") or {}).get("usd") or 0
    vol = (p.get("volume") or {}).get("h1") or 0
    l = [f"Market cap ${mc:,.0f} · liquidité ${liq:,.0f} · volume 1 h ${vol:,.0f}",
         f"Dernière heure : {ach} achats / {ven} ventes · prix {pc.get('h1', 0)} % (24 h : {pc.get('h24', 0)} %)"]
    if ach + ven >= 20:
        if ach > 1.3 * ven:
            forts.append("plus d'acheteurs que de vendeurs")
            points += 1
        elif ven > 1.3 * ach:
            faibles.append("plus de vendeurs que d'acheteurs")
            points -= 1
    boosts = (p.get("boosts") or {}).get("active")
    if boosts:
        l.append(f"Promotion payée sur DexScreener : {boosts} boost(s) actifs (le créateur paie pour être vu)")
    if det_rythme is not None:
        l.append(f"Engouement : +{det_rythme} détenteurs par heure")
        if det_rythme >= 100:
            forts.append(f"engouement réel (+{det_rythme} détenteurs/h)")
            points += 1
    sections.append(("Marché", l))

    note = max(0, min(10, 5 + points))
    if sec.get("ok") is False:
        note = min(note, 2)
    if note >= 7:
        verdict = "Plutôt solide pour un memecoin : les signaux vérifiables sont bons."
    elif note >= 4:
        verdict = "Mitigé : quelques bons signaux mais des points faibles. Petite mise seulement."
    else:
        verdict = "Méfiance : trop de signaux négatifs."
    return {"t": now, "addr": addr, "symbol": symbole, "nom": nom, "note": note, "verdict": verdict,
            "forts": forts, "faibles": faibles, "sections": sections, "limites": limites}

def telegram(a):
    """Resume court en haut ; le detail est replie (« voir plus » dans Telegram)."""
    e = lambda v: html.escape(str(v), quote=False)
    n = a["note"]
    pastille = "🟩" if n >= 7 else "🟧" if n >= 4 else "🟥"
    haut = [f"🔬 <b>ANALYSE — {e(a['symbol'])}</b>", f"{pastille} Note <b>{n}/10</b> — {e(a['verdict'])}"]
    haut += ["✅ " + e(x) for x in a["forts"][:3]] + ["❌ " + e(x) for x in a["faibles"][:3]]
    bas = []
    if len(a["forts"]) > 3 or len(a["faibles"]) > 3:
        bas += ["✅ " + e(x) for x in a["forts"][3:]] + ["❌ " + e(x) for x in a["faibles"][3:]]
    for titre, lignes in a["sections"]:
        bas.append(f"\n<b>{e(titre)}</b>\n" + "\n".join(e(x) for x in lignes))
    bas.append("\n<i>Liens déclarés par le créateur, non vérifiés. Non lu : " + e(" ; ".join(a["limites"]))
               + ". Pas un conseil d'achat.</i>")
    txt = "<blockquote>" + "\n".join(haut) + "</blockquote><blockquote expandable>📖 <b>Détail</b>\n" + "\n".join(bas) + "</blockquote>"
    if len(txt) > 4000:
        txt = txt[:3970].rsplit("\n", 1)[0] + "\n…</blockquote>"
    return txt

if __name__ == "__main__":
    import os
    print(telegram(analyser(sys.argv[1], jeton=os.environ.get("TELEGRAM_TOKEN"))))
