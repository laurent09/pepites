#!/usr/bin/env python3
"""🛡 Gardien IA : quand une stratégie ou le bot (simulation) vend à perte, Claude cherche pourquoi
et propose AU PLUS un changement de réglage, sur Telegram.
Il ne change JAMAIS rien lui-même : c'est Laurent qui décide.
Tourne à part (service pepites-gardien, toutes les minutes) avec le SDK officiel anthropic.
La clé ANTHROPIC_API_KEY est dans /etc/pepites.env (posée par Laurent, jamais lue par Claude Code)."""
import html, json, os, sys, time, urllib.request
import reglages

FICHIER = os.path.join(reglages.DIR, "gardien.json")
MODELE = "claude-opus-5-5"
UA = "pepites-scanner/1.0 (script perso)"
NOMS = {"🎯 TOP ⭐": "🎯 Stratégie ×1,6", "🧪 TOP ancienne": "🧪 Stratégie ×2", "🧪 TOP sans radar": "🧪 Stratégie sans radar",
        "🧪 TOP moitié": "🧪 Stratégie moitié tôt", "💼 PRINCIPAL": "🤖 Bot"}
# Les réglages que le gardien a le droit de proposer (jamais d'appliquer)
PROPOSABLES = ("sel_note_min", "sel_max", "top_x", "moitie_x", "antirug_actif", "antirug_age_min", "antirug_liq",
               "antirug_seuil", "esc_actif", "esc_x", "top_recul")

SYSTEME = """Tu es le « gardien » d'un bot qui achète et revend des memecoins Solana tout juste lancés (simulation, mises d'environ 0,1 SOL).
Son propriétaire, Laurent, n'est pas développeur et lit tes messages sur son téléphone, dans Telegram.

Quand une vente se termine en perte, tu reçois : la perte, les infos du token au moment de l'achat, son état actuel sur DexScreener,
l'historique récent des achats de la même stratégie (gagnants ET perdants) et les réglages qu'on peut changer.

Ton travail :
1. Dire simplement ce qui s'est passé avec ce token.
2. Dire la cause la plus probable, d'après les données (pas d'invention : si une info manque, dis-le).
3. Proposer AU PLUS UN changement de réglage de la liste, ou aucun.

Règles importantes :
- Une seule perte n'est pas une tendance. Avant de proposer un réglage, regarde dans l'historique combien de GAGNANTS ce changement
  aurait aussi bloqués. S'il en aurait bloqué autant ou plus que de perdants, ne le propose pas.
- Les memecoins s'effondrent parfois sans aucun signal visible. Dans ce cas, dis-le franchement et propose de ne rien changer :
  c'est une réponse normale et utile.
- Écris en français simple, phrases courtes, sans anglais ni jargon technique. Chaque champ : 1 ou 2 phrases maximum.
- Dans « proposition », explique le changement en mots simples (ex. « Monter la note minimum de 70 à 80 : sur les 20 derniers achats,
  ça aurait évité 3 pertes et raté 1 gain »). Si tu ne proposes rien, laisse « reglage » et « valeur » vides."""

SCHEMA = {
    "type": "object",
    "properties": {
        "resume": {"type": "string", "description": "Ce qui s'est passé avec ce token, en 1-2 phrases simples"},
        "cause": {"type": "string", "description": "La cause la plus probable, en 1-2 phrases"},
        "evitable": {"type": "string", "enum": ["oui", "peut-être", "non"]},
        "proposition": {"type": "string", "description": "Le changement proposé en mots simples, chiffres de l'historique à l'appui, ou « Ne rien changer » et pourquoi"},
        "reglage": {"type": "string", "description": "Le nom exact du réglage à changer (dans la liste fournie), ou vide"},
        "valeur": {"type": "string", "description": "La nouvelle valeur proposée (nombre, ou oui/non), ou vide"},
        "confiance": {"type": "string", "enum": ["faible", "moyenne", "forte"]},
    },
    "required": ["resume", "cause", "evitable", "proposition", "reglage", "valeur", "confiance"],
    "additionalProperties": False,
}

def nom_court(n):
    return next((v for k, v in NOMS.items() if n.startswith(k)), n)

def suivi(n):
    return any(n.startswith(k) for k in NOMS)

def lire_etat():
    try:
        with open(FICHIER) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return None

def ecrire_etat(e):
    e["analyses"] = (e.get("analyses") or [])[-200:]
    e["vus"] = (e.get("vus") or [])[-2000:]
    with open(FICHIER + ".tmp", "w") as f:
        json.dump(e, f, ensure_ascii=False, indent=1)
    os.replace(FICHIER + ".tmp", FICHIER)

def cle(l):
    return f"{l['symbol']}|{l.get('url') or ''}"

def pertes(classe, c):
    """Les ventes perdantes (au-delà du seuil) depuis le « nouveau départ », regroupées par token."""
    seuil = 1 - c["gardien_seuil"] / 100
    depart = c.get("depart_t") or 0
    out = {}
    for w in classe:
        if not suivi(w["nom"]):
            continue
        for l in w["lignes"]:
            if l["ouvert"] or l.get("x") is None or l["x"] >= seuil or (l.get("t") or 0) < depart:
                continue
            g = out.setdefault(cle(l), {"cle": cle(l), "symbol": l["symbol"], "url": l.get("url"), "t": l["t"], "note": l.get("note"),
                                        "tf": l.get("tf") or l["t"], "wallets": []})
            g["note"] = g["note"] or l.get("note")
            g["tf"] = max(g["tf"], l.get("tf") or 0)
            g["wallets"].append({"wallet": nom_court(w["nom"]), "x": l["x"], "resultat_sol": l["resultat"], "mise_sol": l.get("mise"),
                                 "vente": l.get("pourquoi"), "minutes_gardees": round(((l.get("tf") or l["t"]) - l["t"]) / 60)})
    return sorted(out.values(), key=lambda g: g["tf"])

def historique(classe):
    """Les 30 derniers achats terminés de la stratégie principale (gagnants et perdants), pour éviter les fausses bonnes idées."""
    for w in classe:
        if w["nom"].startswith("🎯 TOP"):
            return [{"token": l["symbol"], "note": l.get("note"), "x_vente": l.get("x"), "resultat_sol": l["resultat"], "vente": l.get("pourquoi"),
                     "acheté": time.strftime("%d/%m %H:%M", time.localtime(l["t"]))}
                    for l in w["lignes"] if not l["ouvert"]][:30]
    return []

def achat(perte):
    """Ce que la stratégie savait du token au moment de l'achat (source, note, liquidité, sécurité, plus haut atteint)."""
    try:
        import selection
        d = selection.lire()
        for p in (d.get("positions") or []):
            if p.get("symbol") == perte["symbol"] and (p.get("url") == perte["url"] or not perte["url"]):
                j = p.get("j") or {}
                st = (j.get("strat") or {}).get(selection.METHODE) or {}
                sec = p.get("sec") or (d.get("sec") or {}).get(p.get("addr")) or {}
                return {"source": p.get("source"), "note": p.get("note"), "categorie": j.get("tag"), "liquidite_achat_usd": j.get("liq0"),
                        "plus_haut_atteint_x": st.get("max"), "ventes": st.get("ventes"), "securite": sec if len(json.dumps(sec)) < 3000 else str(sec)[:3000]}
    except Exception as e:
        return {"erreur": type(e).__name__}
    return {}

def dexscreener(url):
    """État actuel du token (âge, liquidité, volumes, mouvements de prix, réseaux)."""
    if not url or "/solana/" not in url:
        return {}
    try:
        req = urllib.request.Request("https://api.dexscreener.com/latest/dex/pairs/solana/" + url.rsplit("/", 1)[1], headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=15) as r:
            p = (json.load(r).get("pairs") or [{}])[0]
        info = p.get("info") or {}
        return {"plateforme": p.get("dexId"), "cree_le": time.strftime("%d/%m %H:%M", time.localtime(p["pairCreatedAt"] / 1000)) if p.get("pairCreatedAt") else None,
                "liquidite_usd": (p.get("liquidity") or {}).get("usd"), "market_cap": p.get("marketCap"), "volume": p.get("volume"),
                "transactions": p.get("txns"), "variation_prix_pct": p.get("priceChange"),
                "site_web": len(info.get("websites") or []), "reseaux": [s.get("type") for s in info.get("socials") or []]}
    except Exception as e:
        return {"erreur": type(e).__name__}

def demande(perte, classe, c):
    regl = {k: {"valeur": c[k], "explication": reglages.SCHEMA[k][3]} for k in PROPOSABLES if k in reglages.SCHEMA}
    donnees = {"perte": perte, "au_moment_de_l_achat": achat(perte), "token_maintenant_dexscreener": dexscreener(perte["url"]),
               "historique_strategie_x1_6": historique(classe), "reglages_modifiables": regl,
               "heure": time.strftime("%d/%m %H:%M")}
    return ("Voici une vente perdante à analyser. Les heures sont à l'heure de Paris.\n\n"
            + json.dumps(donnees, ensure_ascii=False, indent=1, default=str))

def appeler(texte):
    import anthropic
    client = anthropic.Anthropic(max_retries=2, timeout=300)
    r = client.beta.messages.create(
        model=MODELE, max_tokens=16000, system=SYSTEME,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "medium", "format": {"type": "json_schema", "schema": SCHEMA}},
        messages=[{"role": "user", "content": texte}])
    if r.stop_reason == "refusal":
        return None, r.usage
    t = next((b.text for b in r.content if b.type == "text"), "")
    return json.loads(t), r.usage

def cout(u):
    """Coût approximatif en $ (Opus 5.5 : 4 $ / million en entrée, 20 $ / million en sortie)."""
    try:
        return (u.input_tokens * 4 + u.output_tokens * 20) / 1e6
    except Exception:
        return 0

def sol(v):
    return (f"+{v:.3f}" if v >= 0 else f"−{abs(v):.3f}").replace(".", ",")

def message(perte, a, c, prix):
    e = html.escape
    lignes = [f"🛡 <b>Gardien IA</b> · perte sur <b>{e(perte['symbol'])}</b>"]
    for w in perte["wallets"]:
        lignes.append(f"📉 {e(w['wallet'])} : ×{str(w['x']).replace('.', ',')} ({sol(w['resultat_sol'])} SOL)")
    lignes += ["", f"🔎 <b>Ce qui s'est passé</b> : {e(a['resume'])}", "", f"❓ <b>Pourquoi</b> : {e(a['cause'])}",
               "", f"💡 <b>Ce que je propose</b> : {e(a['proposition'])}"]
    k, v = a.get("reglage") or "", a.get("valeur") or ""
    if k in reglages.SCHEMA and v:
        lignes.append(f"⚙️ Réglage : {e(reglages.SCHEMA[k][3].split(':')[-1].strip()[:90])}\n      {e(str(c.get(k)))} → <b>{e(v)}</b>")
    lignes += ["", f"🤔 Évitable : {e(a['evitable'])} · confiance : {e(a['confiance'])}",
               "✋ <i>Rien n'a été changé. Si tu es d'accord, dis « oui » à Claude.</i>",
               f"<i>Coût de l'analyse : {prix:.2f} $</i>".replace(".", ",")]
    return "\n".join(lignes)

def envoyer(texte):
    import bot
    bot.send(texte, boutons=None)

def prevenir(e, quoi):
    """Un seul message d'alerte par 24 h (clé refusée, crédits épuisés…)."""
    if time.time() - e.get("alerte_t", 0) > 86400:
        e["alerte_t"] = time.time()
        try:
            envoyer(f"🛡 <b>Gardien IA</b> : je ne peux plus analyser les pertes.\n{html.escape(quoi)}\n<i>Le bot continue normalement, seul le gardien est en pause.</i>")
        except Exception as x:
            print("telegram :", type(x).__name__)

def passage(essai=False):
    c = reglages.lire()
    if not c.get("gardien_actif") and not essai:
        return
    import wallets, anthropic
    classe = wallets.classement(c=c)
    toutes = pertes(classe, c)
    e = lire_etat()
    if e is None:   # 1er passage : les anciennes pertes sont marquées vues, sauf la dernière (pour un 1er message d'essai)
        e = {"vus": [p["cle"] for p in toutes[:-1]], "jours": {}}
    jour = time.strftime("%Y-%m-%d")
    for p in toutes:
        if p["cle"] in e["vus"]:
            continue
        if time.time() - p["tf"] < 120:   # le bot et les stratégies vendent à quelques secondes d'écart : on attend qu'ils aient tous fini
            continue
        if e["jours"].get(jour, 0) >= c["gardien_max_jour"]:
            print("plafond du jour atteint")
            break
        if not os.environ.get("ANTHROPIC_API_KEY"):
            prevenir(e, "La clé n'est pas installée sur le serveur.")
            break
        try:
            a, u = appeler(demande(p, classe, c))
        except anthropic.AuthenticationError:
            prevenir(e, "La clé a été refusée (supprimée ou expirée ?). Il faut en créer une nouvelle.")
            break
        except anthropic.PermissionDeniedError:
            prevenir(e, "Accès refusé par Anthropic (crédits épuisés ?).")
            break
        except anthropic.BadRequestError as x:
            if "credit" in str(x).lower():
                prevenir(e, "Les crédits API sont épuisés.")
                break
            print("demande refusee :", str(x)[:300])
            e["vus"].append(p["cle"])
            continue
        except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError) as x:
            print("API indisponible, nouvel essai au prochain passage :", type(x).__name__)
            break
        except (ValueError, KeyError) as x:
            print("reponse illisible :", type(x).__name__)
            e["vus"].append(p["cle"])
            continue
        e["vus"].append(p["cle"])
        e["jours"][jour] = e["jours"].get(jour, 0) + 1
        if a is None:
            print("analyse refusee par le modele pour", p["symbol"])
            continue
        prix = cout(u)
        e["analyses"] = (e.get("analyses") or []) + [{"t": time.time(), "symbol": p["symbol"], "perte": p, "analyse": a, "cout": round(prix, 4)}]
        e["cout_total"] = round(e.get("cout_total", 0) + prix, 4)
        try:
            envoyer(message(p, a, c, prix))
        except Exception as x:
            print("telegram :", type(x).__name__)
        print("analyse envoyee :", p["symbol"], f"{prix:.3f} $")
    e["jours"] = {k: v for k, v in e["jours"].items() if k >= time.strftime("%Y-%m-%d", time.localtime(time.time() - 7 * 86400))}
    ecrire_etat(e)

if __name__ == "__main__":
    passage(essai="--essai" in sys.argv)
