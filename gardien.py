#!/usr/bin/env python3
"""🛡 Gardien IA : quand une stratégie ou le bot (simulation) vend à perte, Claude enquête sur le token
(courbe de prix minute par minute, détenteurs avant / après, comparaison avec TOUS les achats passés
et avec les dernières pertes) et propose AU PLUS un changement de réglage, sur Telegram.
Il ne change JAMAIS rien lui-même : c'est Laurent qui décide.
Tourne à part (service pepites-gardien, toutes les minutes) avec le SDK officiel anthropic.
La clé ANTHROPIC_API_KEY est dans /etc/pepites.env (posée par Laurent, jamais lue par Claude Code)."""
import html, json, os, sys, time, urllib.request
import reglages

FICHIER = os.path.join(reglages.DIR, "gardien.json")
MODELE = "claude-opus-5-5"
UA = {"User-Agent": "pepites-scanner/1.0 (script perso)", "Accept": "application/json"}
NOMS = {"🎯 TOP ⭐": "🎯 Stratégie ×1,6", "🧪 TOP ancienne": "🧪 Stratégie ×2", "🧪 TOP sans radar": "🧪 Stratégie sans radar",
        "🧪 TOP moitié": "🧪 Stratégie moitié tôt", "💼 PRINCIPAL": "🤖 Bot"}
# Les réglages que le gardien a le droit de proposer (jamais d'appliquer)
PROPOSABLES = ("sel_note_min", "sel_max", "top_x", "moitie_x", "antirug_actif", "antirug_age_min", "antirug_liq",
               "antirug_seuil", "esc_actif", "esc_x", "top_recul")

SYSTEME = """Tu es le « gardien » d'un bot qui achète et revend des memecoins Solana tout juste lancés (simulation, mises d'environ 0,1 SOL).
Son propriétaire, Laurent, n'est pas développeur et lit tes messages sur son téléphone, dans Telegram.

Quand une vente se termine en perte, tu mènes une vraie enquête. Tu reçois :
- la perte (quels wallets, à quel prix, combien de temps gardé) ;
- ce que la stratégie savait du token au moment de l'achat (source, note, catégorie, liquidité, sécurité Rugcheck) ;
- la courbe de prix minute par minute, de 30 min avant l'achat à 30 min après la vente (prix en multiple du prix d'achat, volume en $) ;
- la sécurité Rugcheck MAINTENANT (à comparer avec celle de l'achat : les initiés ou un gros portefeuille ont-ils vendu ?) ;
- la fiche de TOUS les achats récents de la stratégie (gagnants et perdants, avec les mêmes infos) ;
- tes conclusions sur les dernières pertes déjà analysées ;
- les réglages qu'on peut changer, avec leur valeur actuelle.

Ta méthode :
1. Raconte la chute en lisant la courbe : montée puis effondrement brutal en 1-2 minutes (grosse vente d'un initié / du créateur),
   lente glissade (plus d'acheteurs), ou achat déjà tard après le sommet ? Donne l'heure et l'ampleur.
2. Compare le token perdant aux autres achats : qu'avait-il de différent des gagnants au moment de l'achat
   (âge du token, liquidité, initiés, top 10, nombre de détenteurs, source, note, catégorie) ?
3. Regarde si les dernières pertes ont un point commun entre elles.
4. Teste une règle sur la fiche des achats : compte EXACTEMENT combien de pertes elle aurait évitées et combien de gains elle aurait ratés,
   et le résultat en SOL. Ne propose un changement que si le bilan est clairement positif (plus de SOL sauvés que de SOL ratés)
   et s'appuie sur au moins 2 pertes. Sinon, propose de ne rien changer (c'est une réponse normale : les memecoins s'effondrent
   parfois sans signal) ou de garder un œil sur un critère précis.
5. Si le meilleur remède n'est pas un des réglages existants (ex. un critère qui n'existe pas encore), dis-le dans « idee_test » :
   ce serait une nouvelle stratégie de test à faire tourner à côté, jamais un changement direct.

Écris en français simple, phrases courtes, sans anglais ni jargon (dis « initiés », « liquidité », « détenteurs »).
Chaque champ : 1 à 3 phrases maximum. Les chiffres comptent plus que les adjectifs."""

SCHEMA = {
    "type": "object",
    "properties": {
        "resume": {"type": "string", "description": "Le récit de la chute d'après la courbe : quand, combien, comment"},
        "cause": {"type": "string", "description": "La cause la plus probable, preuves à l'appui (courbe, détenteurs avant/après)"},
        "difference": {"type": "string", "description": "Ce que ce token avait de différent des gagnants au moment de l'achat, ou « rien de visible »"},
        "points_communs": {"type": "string", "description": "Ce qu'il a en commun avec les dernières pertes, ou « aucun point commun clair »"},
        "test_regle": {"type": "string", "description": "La règle testée sur la fiche des achats : X pertes évitées, Y gains ratés, bilan en SOL"},
        "evitable": {"type": "string", "enum": ["oui", "peut-être", "non"]},
        "proposition": {"type": "string", "description": "Le changement proposé en mots simples, ou « Ne rien changer » et pourquoi"},
        "reglage": {"type": "string", "description": "Le nom exact du réglage à changer (dans la liste fournie), ou vide"},
        "valeur": {"type": "string", "description": "La nouvelle valeur proposée (nombre, ou oui/non), ou vide"},
        "idee_test": {"type": "string", "description": "Une nouvelle stratégie de test à faire tourner à côté si aucun réglage existant ne convient, ou vide"},
        "confiance": {"type": "string", "enum": ["faible", "moyenne", "forte"]},
    },
    "required": ["resume", "cause", "difference", "points_communs", "test_regle", "evitable", "proposition", "reglage", "valeur",
                 "idee_test", "confiance"],
    "additionalProperties": False,
}

def nom_court(n):
    return next((v for k, v in NOMS.items() if n.startswith(k)), n)

def suivi(n):
    return any(n.startswith(k) for k in NOMS)

def hm(t):
    return time.strftime("%d/%m %H:%M", time.localtime(t)) if t else None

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

def get(url, timeout=20):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.load(r)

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
            g["t"] = min(g["t"], l["t"])
            g["tf"] = max(g["tf"], l.get("tf") or 0)
            g["wallets"].append({"wallet": nom_court(w["nom"]), "x_vente": l["x"], "resultat_sol": l["resultat"], "mise_sol": l.get("mise"),
                                 "vente": l.get("pourquoi"), "achat": hm(l["t"]), "vente_a": hm(l.get("tf")),
                                 "minutes_gardees": round(((l.get("tf") or l["t"]) - l["t"]) / 60)})
    return sorted(out.values(), key=lambda g: g["tf"])

def fiches(c):
    """La fiche de chaque achat de la stratégie ×1,6 (du plus récent au plus ancien) : ce qu'on savait à l'achat + le résultat."""
    import selection
    out = []
    for p in sorted(selection.lire().get("positions") or [], key=lambda p: -p["t"])[:60]:
        j = p.get("j") or {}
        st = (j.get("strat") or {}).get(selection.METHODE) or {}
        ouv = selection.ouverte(p)
        v = (st.get("ventes") or [[None, None, None]])[-1]
        out.append({"token": p.get("symbol"), "addr": p.get("addr"), "url": p.get("url"), "achete": hm(p["t"]), "t": p["t"],
                    "source": p.get("source"), "note": p.get("note"), "categorie": j.get("tag"), "liquidite_achat_usd": round(j.get("liq0") or 0),
                    "securite_achat": p.get("sec"), "plus_haut_x": round(st.get("max") or 0, 2),
                    "en_cours": ouv, "x_vente": None if ouv else (v[1] if len(v) > 1 else st.get("x")), "vente": None if ouv else v[0],
                    "minutes_gardees": round((v[2] - p["t"]) / 60) if not ouv and len(v) > 2 and v[2] else None,
                    "resultat_sol": round(selection.resultat(p, c), 4)})
    return out

def paire(addr):
    """La paire principale du token sur DexScreener (adresse exacte, plateforme, date de création, état actuel)."""
    try:
        ps = get("https://api.dexscreener.com/tokens/v1/solana/" + addr)
        p = max(ps, key=lambda p: (p.get("liquidity") or {}).get("usd") or 0)
        info = p.get("info") or {}
        return {"pairAddress": p.get("pairAddress"), "plateforme": p.get("dexId"), "cree": (p.get("pairCreatedAt") or 0) / 1000,
                "liquidite_usd": (p.get("liquidity") or {}).get("usd"), "market_cap": p.get("marketCap"), "volume": p.get("volume"),
                "transactions": p.get("txns"), "variation_prix_pct": p.get("priceChange"),
                "site_web": len(info.get("websites") or []), "reseaux": [s.get("type") for s in info.get("socials") or []]}
    except Exception as e:
        return {"erreur": type(e).__name__}

def courbe(pool, t_achat, t_fin):
    """Bougies d'1 minute (GeckoTerminal) de 30 min avant l'achat à 30 min après la vente, en multiple du prix d'achat."""
    if not pool:
        return []
    try:
        fin = int(min(t_fin + 1800, time.time()))
        l = get(f"https://api.geckoterminal.com/api/v2/networks/solana/pools/{pool}/ohlcv/minute?aggregate=1&limit=300"
                f"&before_timestamp={fin}&currency=usd")["data"]["attributes"]["ohlcv_list"]
        l = sorted(b for b in l if t_achat - 1800 <= b[0] <= fin)
        ref = next((b[4] for b in reversed(l) if b[0] <= t_achat), l[0][1] if l else None)
        if not ref:
            return []
        r = lambda v: round(v / ref, 3)
        return [{"min": round((b[0] - t_achat) / 60), "heure": time.strftime("%H:%M", time.localtime(b[0])), "ouv": r(b[1]), "haut": r(b[2]),
                 "bas": r(b[3]), "ferm": r(b[4]), "volume_usd": round(b[5])} for b in l]
    except Exception as e:
        return [{"erreur": type(e).__name__}]

def securite_maintenant(addr):
    try:
        import securite
        s = securite.verifier(addr)
        return {"infos": s.get("infos"), "dangers": s.get("bloque"), "alertes": s.get("alertes")}
    except Exception as e:
        return {"erreur": type(e).__name__}

def enquete(perte, c, e):
    fs = fiches(c)
    moi = next((f for f in fs if f["token"] == perte["symbol"] and (not perte["url"] or f["url"] == perte["url"])), None)
    addr = moi["addr"] if moi else None
    pr = paire(addr) if addr else {}
    age = round((perte["t"] - pr["cree"]) / 60) if pr.get("cree") else None
    regl = {k: {"valeur": c[k], "explication": reglages.SCHEMA[k][3]} for k in PROPOSABLES if k in reglages.SCHEMA}
    avant = [{"token": a["symbol"], "le": hm(a["t"]), "conclusion": {k: a["analyse"].get(k) for k in ("cause", "difference", "proposition")}}
             for a in (e.get("analyses") or [])[-5:]]
    donnees = {
        "perte": perte,
        "au_moment_de_l_achat": dict(moi or {}, age_du_token_minutes=age, cree_sur=pr.get("plateforme")),
        "courbe_minute_par_minute": courbe(pr.get("pairAddress"), perte["t"], perte["tf"]),
        "securite_maintenant": securite_maintenant(addr) if addr else {},
        "token_maintenant": {k: pr.get(k) for k in ("liquidite_usd", "market_cap", "volume", "transactions", "variation_prix_pct", "site_web", "reseaux")},
        "fiche_de_tous_les_achats_recents": [{k: v for k, v in f.items() if k not in ("addr", "url", "t")} for f in fs],
        "dernieres_pertes_analysees": avant,
        "reglages_modifiables": regl,
        "heure": hm(time.time()),
    }
    return ("Voici une vente perdante. Mène l'enquête. Les heures sont à l'heure de Paris.\n\n"
            + json.dumps(donnees, ensure_ascii=False, default=str, separators=(",", ":")))

def appeler(texte):
    import anthropic
    client = anthropic.Anthropic(max_retries=2, timeout=600)
    with client.beta.messages.stream(
            model=MODELE, max_tokens=32000, system=SYSTEME,
            betas=["server-side-fallback-2026-07-01"], fallbacks="default",
            output_config={"effort": "high", "format": {"type": "json_schema", "schema": SCHEMA}},
            messages=[{"role": "user", "content": texte}]) as s:
        r = s.get_final_message()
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
    lignes = [f"🛡 <b>Gardien IA</b> · enquête sur <b>{e(perte['symbol'])}</b>"]
    for w in perte["wallets"]:
        lignes.append(f"📉 {e(w['wallet'])} : ×{str(w['x_vente']).replace('.', ',')} ({sol(w['resultat_sol'])} SOL)")
    lignes += ["", f"📈 <b>La chute</b> : {e(a['resume'])}", "", f"❓ <b>Pourquoi</b> : {e(a['cause'])}",
               "", f"🔍 <b>Différent des gagnants</b> : {e(a['difference'])}", "", f"🔁 <b>Dernières pertes</b> : {e(a['points_communs'])}",
               "", f"🧮 <b>Test sur les achats passés</b> : {e(a['test_regle'])}", "", f"💡 <b>Ce que je propose</b> : {e(a['proposition'])}"]
    k, v = a.get("reglage") or "", a.get("valeur") or ""
    if k in reglages.SCHEMA and v:
        lignes.append(f"⚙️ Réglage : {e(reglages.SCHEMA[k][3].split(':')[-1].strip()[:90])}\n      {e(str(c.get(k)))} → <b>{e(v)}</b>")
    if a.get("idee_test"):
        lignes += ["", f"🧪 <b>Idée de test</b> : {e(a['idee_test'])}"]
    lignes += ["", f"🤔 Évitable : {e(a['evitable'])} · confiance : {e(a['confiance'])}",
               "✋ <i>Rien n'a été changé. Si tu es d'accord, dis « oui » à Claude.</i>",
               f"<i>Coût de l'enquête : {prix:.2f} $</i>".replace(".", ",")]
    return "\n".join(lignes)

def envoyer(texte):
    import bot
    bot.send(texte)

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
        e = {"vus": [p["cle"] for p in toutes[:-2]], "jours": {}, "v2": True}
    if not e.get("v2"):   # une seule fois : la version « enquête » refait les 2 dernières pertes (SHRINK, PQAI le 19/12)
        e["v2"] = True
        e["vus"] = [k for k in e["vus"] if k not in {p["cle"] for p in toutes[-2:]}]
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
            a, u = appeler(enquete(p, c, e))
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
