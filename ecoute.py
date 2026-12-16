#!/usr/bin/env python3
"""Ecoute les commandes Telegram envoyees au robot des pepites et y repond tout de suite.
Tourne en continu (service pepites-tg). Commandes :
  /aide    liste des commandes
  /regles  comment le robot choisit un token (avec les reglages actuels)
  /etat    le robot tourne-t-il ? dernier passage, alertes du jour
  /bilan   bilan des alertes terminees sur 7 jours
  /entrainement  portefeuille fictif (aucun argent reel)
Repond dans le groupe des alertes (TELEGRAM_CHAT_ID) et en message prive.
Ne change jamais rien : ces commandes ne font que lire."""
import html, json, os, sys, time, urllib.parse, urllib.request
import analyse, bot, entrainement, regles, reglages

TOKEN, CHAT = bot.TOKEN, str(bot.CHAT)
COMMANDES = [("analyse", "Analyse complète d'un token : /analyse adresse"),
             ("passage", "Lancer un passage du robot maintenant"),
             ("regles", "Comment le robot choisit un token"),
             ("etat", "Le robot tourne-t-il ? Dernières alertes"),
             ("bilan", "Résultats des alertes sur 7 jours"),
             ("entrainement", "Portefeuille fictif : combien on aurait gagné ou perdu"),
             ("wallet", "Wallet du robot d'achat : adresse (pour le copy trading), solde, positions"),
             ("aide", "Liste des commandes")]
ALIAS = {"start": "aide", "help": "aide", "aide": "aide", "regles": "regles", "règles": "regles", "criteres": "regles",
         "comment": "regles", "fonctionnement": "regles", "etat": "etat", "état": "etat", "statut": "etat", "bilan": "bilan",
         "analyse": "analyse", "analyser": "analyse", "a": "analyse",
         "passage": "passage", "scan": "passage", "go": "passage",
         "entrainement": "entrainement", "entraînement": "entrainement", "fictif": "entrainement",
         "wallet": "wallet", "portefeuille": "wallet", "achat": "wallet"}

def txt_passage():
    f = os.path.join(bot.DIR, "demandes", "passage")
    if os.path.exists(f):
        return "⏳ Un passage est déjà demandé, résultat dans une minute environ."
    try:
        with open(f, "w") as fh:
            fh.write(str(time.time()))
    except OSError as e:
        return f"Impossible de lancer le passage ({type(e).__name__}). La prochaine mise à jour du serveur réglera ça."
    return ("▶️ C'est parti : le robot fait un passage maintenant. "
            "S'il trouve une pépite, l'alerte arrive ici dans une minute environ. Le tableau épinglé est mis à jour aussi.")
DERNIERE_ANALYSE = [0.0]

def adresse(texte):
    """Adresse Solana trouvee dans le texte (adresse seule ou lien DexScreener / Rugcheck / pump.fun)."""
    import re
    m = re.findall(r"[1-9A-HJ-NP-Za-km-z]{32,44}", texte)
    return m[-1] if m else None

def txt_analyse(texte):
    a = adresse(texte)
    if not a:
        return "Écris /analyse suivi de l'adresse du token ou de son lien DexScreener.\nExemple : /analyse HdngvFTYVLF…"
    if time.time() - DERNIERE_ANALYSE[0] < 20:
        return "⏳ Une analyse vient d'être faite, réessaie dans 20 secondes."
    DERNIERE_ANALYSE[0] = time.time()
    try:
        return analyse.telegram(analyse.analyser(a, jeton=TOKEN))
    except Exception as e:
        return f"Analyse impossible : {html.escape(str(e) or type(e).__name__, quote=False)}"

def appel(method, delai=20, **params):
    req = urllib.request.Request(f"https://api.telegram.org/bot{TOKEN}/{method}", data=urllib.parse.urlencode(params).encode())
    with urllib.request.urlopen(req, timeout=delai) as r:
        return json.load(r)

def repondre(chat_id, texte, reply_to=None):
    p = {"chat_id": chat_id, "text": bot.cadre(texte[:4000]), "parse_mode": "HTML", "disable_web_page_preview": "true"}
    if reply_to:
        p["reply_to_message_id"] = reply_to
        p["allow_sending_without_reply"] = "true"
    appel("sendMessage", **p)

def ilya(t):
    m = int((time.time() - t) / 60)
    return f"il y a {m} min" if m < 60 else f"il y a {m // 60} h {m % 60:02d}"

def txt_aide():
    return ("🤖 <b>Robot des pépites</b>\n"
            "Il examine les nouveaux tokens Solana toutes les 5 minutes et publie ici ceux qui passent tous ses critères.\n\n"
            + "\n".join(f"/{c} — {html.escape(d)}" for c, d in COMMANDES))

def txt_etat():
    e = lambda v: html.escape(v, quote=False)
    c = reglages.lire()
    passages = bot.lire(bot.PASSAGES, [])
    journal = bot.lire(bot.JOURNAL, [])
    out = ["📡 <b>ÉTAT DU ROBOT</b>"]
    if not c["actif"]:
        out.append("⏸ En pause (réglage « Robot actif » décoché) : aucune alerte n'est publiée.")
    if passages:
        p = passages[-1]
        if p.get("erreur"):
            out.append(f"⚠️ Dernier passage {ilya(p['t'])} en erreur : {e(str(p['erreur']))}")
        else:
            ok = time.time() - p["t"] < 1800
            out.append(f"{'✅' if ok else '⚠️'} Dernier passage {ilya(p['t'])} : {p.get('examines', '?')} tokens examinés, "
                       f"{p.get('candidats', 0)} retenu(s), {p.get('publies', 0)} publié(s), {p.get('bloques', 0)} bloqué(s), {p.get('attente', 0)} en attente d'engouement.")
            if not ok:
                out.append("Le robot n'est peut-être plus en marche.")
    else:
        out.append("Aucun passage enregistré pour l'instant.")
    jour = [j for j in journal if j["t0"] > time.time() - 86400]
    pub = [j for j in jour if j.get("publie")]
    out.append(f"\nDernières 24 h : {len(pub)} alerte(s) publiée(s), {len(jour) - len(pub)} bloquée(s) par la sécurité, "
               f"{sum(1 for j in journal if not j.get('fini'))} en suivi.")
    for j in sorted(pub, key=lambda j: -j["t0"])[:5]:
        xm = bot.x(j, "pmax")
        out.append(f"{bot.rond(j['tag'])} {e(j['symbol'])} {ilya(j['t0'])} — plus haut "
                   + (f"x{xm:.2f}" if xm is not None else "…"))
    out.append("\nTableau de bord complet : https://pepite-lolo.duckdns.org")
    return "\n".join(out)

def txt_wallet():
    e = html.escape
    d = os.path.join(bot.DIR, "achats")
    etat, pos = bot.lire(os.path.join(d, "etat.json"), {}), bot.lire(os.path.join(d, "positions.json"), [])
    if not etat.get("adresse"):
        return "Le robot d'achat n'a pas encore démarré."
    c = reglages.lire()
    f = lambda v: f"{v:+.4f}".replace(".", ",") + " SOL"
    out = [f"👛 <b>WALLET DU ROBOT D'ACHAT</b> — {'🟢 réel' if c.get('achat_reel') else '🧪 simulation'}"
           + ("" if c.get("achat_actif") else " · ⏸ achats coupés"),
           f"Adresse (pour le copy trading) :\n<code>{e(etat['adresse'])}</code>",
           f"Solde : {etat.get('solde', '?')} SOL",
           f"Résultat du jour : {f(etat.get('resultat_jour') or 0)} · positions fermées : {f(etat.get('resultat_total') or 0)}"]
    ouvertes = [p for p in pos if p.get("ouverte")]
    if ouvertes:
        out.append(f"\n<b>Positions ouvertes : {len(ouvertes)}</b>")
        for p in ouvertes[-10:]:
            px = (etat.get("prix") or {}).get(p["addr"]) or p.get("px_dernier") or p["px0"]
            out.append(f"• {e(p['symbol'])} : x{px / p['px0']:.2f} ({ilya(p['t'])})")
    if etat.get("erreur"):
        out.append(f"\n⚠️ {e(etat['erreur'])}")
    out.append("\n<i>Copy trading : dans ton bot (Trojan…), menu Copy Trade, colle cette adresse. Petites sommes seulement.</i>")
    return "\n".join(out)

def traiter(msg, debut):
    texte = (msg.get("text") or "").strip()
    if not texte.startswith("/") or msg.get("date", 0) < debut - 120:
        return
    chat = msg["chat"]
    if str(chat["id"]) != CHAT and chat.get("type") != "private":
        return  # on ne repond pas dans les groupes inconnus
    cmd = ALIAS.get(texte.split()[0][1:].split("@")[0].lower())
    if not cmd:
        return
    if cmd == "aide":
        t = txt_aide()
    elif cmd == "regles":
        t = regles.telegram()
    elif cmd == "etat":
        t = txt_etat()
    elif cmd == "passage":
        t = txt_passage()
    elif cmd == "analyse":
        t = txt_analyse(texte)
    elif cmd == "wallet":
        t = txt_wallet()
    elif cmd == "entrainement":
        t = entrainement.telegram(bot.lire(bot.JOURNAL, []))
    else:
        t = bot.bilan(bot.lire(bot.JOURNAL, []), time.time() - 7 * 86400)
    for i, morceau in enumerate(t if isinstance(t, list) else [t]):   # /regles peut faire plusieurs messages
        repondre(chat["id"], morceau, msg.get("message_id") if i == 0 else None)

def main():
    if not TOKEN:
        sys.exit("TELEGRAM_TOKEN manquant")
    try:
        appel("setMyCommands", commands=json.dumps([{"command": c, "description": d} for c, d in COMMANDES], ensure_ascii=False))
    except Exception as e:
        print("setMyCommands :", e, flush=True)
    debut, offset = time.time(), None
    print("A l'ecoute des commandes Telegram", flush=True)
    while True:
        try:
            p = {"timeout": 50, "allowed_updates": json.dumps(["message"])}
            if offset:
                p["offset"] = offset
            for u in appel("getUpdates", delai=70, **p).get("result", []):
                offset = u["update_id"] + 1
                if u.get("message"):
                    try:
                        traiter(u["message"], debut)
                    except Exception as e:
                        print("commande :", type(e).__name__, e, flush=True)
        except Exception as e:
            print("getUpdates :", type(e).__name__, str(e)[:200], flush=True)
            time.sleep(10)

if __name__ == "__main__":
    if "--test" in sys.argv:
        print(txt_aide(), "\n\n", "\n\n".join(regles.telegram()), "\n\n", txt_etat(), sep="")
    else:
        main()
