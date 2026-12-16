#!/usr/bin/env python3
"""Explication, en francais simple, de la facon dont le robot valide un token.
Le texte est fabrique a partir des reglages ACTUELS : il suit tout changement fait dans le tableau de bord.
Utilise par la commande Telegram /regles et par l'onglet « Comment ça marche » du tableau de bord."""
import html
import reglages

def usd(v):
    v = float(v)
    if v >= 1e6:
        return f"{v / 1e6:g} M$"
    if v >= 1e3:
        return f"{v / 1e3:g} k$"
    return f"{v:g} $"

def h(v):
    return f"{float(v):g} h"

def sections(c=None):
    """Liste de (titre, [lignes]) decrivant le parcours d'un token avec les reglages actuels."""
    c = c or reglages.lire()
    out = []
    if not c["actif"]:
        out.append(("⏸ Robot en pause", ["Le robot ne publie plus rien tant qu'il n'est pas remis en marche dans les réglages."]))

    out.append(("🎨 Code couleur des messages", [
        "🟡🟡🟡 TÔT : nouveau token qui démarre (moins de 6 h, moins de 100 k$)",
        "🟢🟢🟢 LANCÉ : token jeune qui décolle déjà",
        "🔵🔵🔵 RÉVEIL : vieux token qui repart d'un coup",
        "🟣🟣🟣 GUETTEUR (test) : vieux token qui part dans les 5 dernières minutes",
        "🟤🟤🟤 TENDANCE (test) : vieux token qui monte depuis plusieurs jours",
        "Suivi des alertes : 🟩 gain (x2, x5…) · 🟧 ça retombe · 🟥 chute ou rug",
        "🛒 robot d'achat : achat ou vente (🧪 = simulation)",
    ]))

    out.append(("1. Quels tokens sont examinés", [
        "Toutes les 5 minutes, le robot prend les tokens Solana qui viennent de payer DexScreener "
        "(une fiche ou une mise en avant) : en général 30 à 40 tokens.",
        "Payer montre que l'équipe met de l'argent dans son projet.",
    ]))

    if c["tot_actif"]:
        tot = [
            f"créé il y a {h(c['tot_age_max_h'])} maximum",
            f"market cap entre {usd(c['tot_mc_min'])} et {usd(c['tot_mc_max'])}",
            f"liquidité d'au moins {usd(c['tot_liq_min'])}",
            f"au moins {c['tot_tx_min']:g} transactions sur 24 h",
            f"au moins {c['tot_ratio_achats']:g} achat pour 1 vente sur 24 h",
            "plus d'achats que de ventes sur la dernière heure",
        ]
        if c["tot_hausse_1h"]:
            tot.append("prix en hausse sur 1 h")
        tot.append("un compte X + un Telegram ou un site" if c["tot_x_et_tg"] else "au moins un réseau social")
    else:
        tot = ["catégorie désactivée"]
    out.append(("2a. 🟡 Catégorie « tôt » (les petits)", tot))

    if c["lance_actif"]:
        lan = [
            f"créé il y a {h(c['lance_age_max_h'])} maximum",
            f"market cap entre {usd(c['lance_mc_min'])} et {usd(c['lance_mc_max'])}",
            f"liquidité d'au moins {usd(c['lance_liq_min'])}",
            f"volume d'au moins {usd(c['lance_vol_min'])} sur 24 h",
            f"au moins {c['lance_tx_min']:g} transactions sur 24 h",
            "plus d'achats que de ventes, sur 24 h et sur la dernière heure",
        ]
        if c["lance_hausse_1h"]:
            lan.append("prix en hausse sur 1 h")
    else:
        lan = ["catégorie désactivée"]
    out.append(("2b. 🟢 Catégorie « lancé » (ceux qui décollent déjà)", lan))

    if c["reveil_actif"]:
        rev = [
            "Sources : les tokens « en tendance » de la dernière heure (GeckoTerminal), et les vieux tokens de la mode du moment.",
            f"Le token a au moins {c['reveil_age_min_j']:g} jours",
            f"market cap entre {usd(c['reveil_mc_min'])} et {usd(c['reveil_mc_max'])}, liquidité d'au moins {usd(c['reveil_liq_min'])}",
            f"au moins {usd(c['reveil_vol1h_min'])} échangés dans la dernière heure, soit {c['reveil_pic']:g} fois une heure normale ou plus",
            f"prix en hausse d'au moins {c['reveil_hausse_1h']:g} % sur 1 h, et plus d'achats que de ventes sur 1 h",
            "🔥 Mode du moment : quand un mot (ex. « looksmax ») est porté par un token en forte hausse ET par au moins "
            "5 nouveaux tokens créés en 24 h, c'est la mode. L'alerte l'indique. Les copies du jour ne sont pas publiées : "
            "on cherche le vrai token, le plus ancien et le plus échangé.",
        ]
    else:
        rev = ["catégorie désactivée"]
    out.append(("2b bis. 🔵 Catégorie « réveil » (vieux token qui repart d'un coup)", rev))

    if c.get("achat_actif"):
        cats = [n for k, n in (("achat_lance", "lancé"), ("achat_reveil", "réveil"), ("achat_tot", "tôt")) if c.get(k)]
        out.append(("Robot d'achat (wallet du patron)", [
            ("🟢 Mode RÉEL : il achète vraiment avec les SOL de son wallet." if c.get("achat_reel")
             else "🧪 Mode SIMULATION : vrais prix chez Jupiter, mais aucun ordre envoyé."),
            f"Il achète {c['achat_mise_sol']:g} SOL de chaque alerte publiée de catégorie : {', '.join(cats) or 'aucune'}.",
            f"Il ne fait pas plus de {c['achat_max_jour']} achats par jour, et s'arrête jusqu'au lendemain après "
            f"{c['achat_perte_max_jour']:g} SOL de perte dans la journée.",
            f"Il revend tout seul : la moitié à x{c['sortie_x']:g}, encore la moitié à x5, x10…, et tout le reste "
            f"à −{c['sortie_chute']:g} %, au rug, si ça retombe de moitié, ou après {c['sortie_jours']:g} jours.",
            "Son adresse est publique (/wallet) : on peut la copier avec un bot comme Trojan (copy trading).",
        ]))

    if c.get("veille_actif"):
        out.append(("2b ter. 🟣 Guetteur de réveils rapides (test)", [
            "Toutes les minutes, un guetteur regarde les tokens qui bougent sur les 5 dernières minutes.",
            f"Il note un vieux token (au moins {c['reveil_age_min_j']:g} jours) qui monte d'au moins {c['veille_hausse_5m']:g} % en 5 min, "
            f"avec au moins {usd(c['veille_vol5m_min'])} de volume sur 5 min, x{c['veille_pic']:g} une période normale, et plus d'achats que de ventes.",
            "Ses repérages sont publiés en violet, marqués « test » : on mesure combien de minutes on gagne sur le robot, et si ces tokens montent vraiment ensuite.",
        ]))

    if c.get("tendance_actif"):
        out.append(("2b quater. 🟤 Guetteur longue durée « tendance » (test)", [
            "Toutes les heures, il regarde le graphique jour par jour des vieux tokens en vue (ce qu'on voit en « dézoomant »).",
            f"Il note un vieux token dont le volume des 3 derniers jours fait au moins x{c['tendance_vol_x']:g} son habitude "
            f"(et au moins {usd(c['tendance_vol_min'])} par jour), en hausse d'au moins {c['tendance_hausse']:g} % depuis son creux "
            "des 10 derniers jours, avec au moins 2 jours de hausse sur les 3 derniers.",
            "Exemple : AgenC aurait été repéré le 13/12, avant de faire x5.",
            "Test : sécurité non vérifiée, on mesure si ces repérages continuent de monter.",
        ]))

    out.append(("2c. Pour toutes les catégories (anti-manipulation)", [
        f"market cap / liquidité : {c['mc_liq_max']:g} maximum (au-delà, quelques achats suffisent à faire bouger le prix)",
        f"volume / liquidité : {c['vol_liq_max']:g} maximum (au-delà, le volume est probablement faux)",
        "Il suffit d'un seul critère raté pour que le token soit refusé.",
    ]))

    if c["det_actif"]:
        det = [
            f"Le token doit gagner au moins {c['det_par_heure_min']:g} nouveaux détenteurs par heure.",
            "Mesure : le robot compte les portefeuilles qui détiennent le token (via Rugcheck) à chaque passage. "
            "Il compare avec son comptage d'il y a 4 min à 3 h. La première fois qu'il voit un token, il attend le passage suivant "
            "(la moyenne depuis le lancement est faussée par les robots acheteurs des premières minutes).",
            "Pas assez d'engouement : le token n'est PAS publié, mais il est re-mesuré au passage suivant (5 min plus tard). "
            "Il sera publié dès que l'engouement monte.",
            "C'est l'engouement réel (des gens qui achètent), pas seulement du bruit sur X/Twitter.",
        ]
    else:
        det = ["Désactivé : le nombre de nouveaux détenteurs n'est pas exigé."]
    out.append(("2d. Engouement (hausse des détenteurs)", det))

    if c["sec_actif"]:
        sec = [
            "Le token est BLOQUÉ (pas publié) si :",
            "• il est déjà signalé comme arnaque",
            "• le créateur peut fabriquer de nouveaux tokens ou geler les portefeuilles",
            f"• les 10 plus gros portefeuilles ont plus de {c['sec_top10_max']:g} % des tokens",
            f"• un seul portefeuille a plus de {c['sec_max1']:g} %",
            f"• le créateur garde plus de {c['sec_createur_max']:g} %",
            "• Rugcheck signale un danger grave",
            f"Simple avertissement ⚠️ (publié quand même) : risques moins graves de Rugcheck "
            f"(ex. « Copycat token » = un token du même nom existait déjà), initiés à {c['sec_inities_alerte']:g} % ou plus, "
            "créateur entre 5 % et la limite.",
            "Si Rugcheck ne répond pas : " + ("le token est bloqué." if c["sec_bloquer_si_indispo"]
                                              else "le token est publié avec la mention « Rugcheck indisponible »."),
        ]
    else:
        sec = ["⚠️ Contrôle de sécurité désactivé : les tokens sont publiés sans vérification Rugcheck."]
    out.append(("3. Sécurité (Rugcheck)", sec))

    out.append(("4. Publication et suivi", [
        "Chaque token n'est publié qu'une fois (pas de nouvelle alerte avant 3 jours).",
        "Le robot note le prix au moment de l'alerte, puis 1 h, 6 h et 24 h après, et le plus haut atteint.",
        ("Sous chaque alerte, il envoie une ANALYSE COMPLÈTE avec une note sur 10 : vrai token ou copie, vrai site web ou faux, "
         "compte X du projet ou simple tweet, taille du Telegram, sécurité, marché. Elle est aussi sur le tableau de bord. "
         "Commande /analyse suivie d'une adresse pour analyser n'importe quel token."
         if c["ana_actif"] else "Analyse complète sous chaque alerte : désactivée (la commande /analyse marche toujours)."),
        f"Chaque soir après {c['bilan_heure']:g} h, il envoie le bilan.",
        (f"Alertes de sortie (toutes les 5 min, pendant {c['sortie_jours']:g} jours après l'alerte, en réponse à l'alerte) : "
         f"💰 à x{c['sortie_x']:g} (récupère ta mise), puis x5, x10, x50, x100 ; "
         f"📉 si le prix chute de {c['sortie_chute']:g} % ; ⚠️ s'il retombe de moitié après avoir atteint x{c['sortie_x']:g} ; "
         f"🚨 rug si la liquidité baisse de {c['sortie_rug']:g} %. Chaque message n'est envoyé qu'une fois."
         if c["sortie_actif"] else "Alertes de sortie : désactivées."),
        ("📌 Un message épinglé « Pépites en cours » liste les tokens publiés encore vivants, avec leur résultat depuis l'alerte. "
         f"Il est mis à jour à chaque passage. Un token en sort s'il chute de {c['sortie_chute']:g} %, en cas de rug, "
         f"ou après {c['sortie_jours']:g} jours." if c["tableau_actif"] else "Message épinglé « Pépites en cours » : désactivé."),
        "Ces critères écartent les pires tokens, ils ne garantissent pas une hausse. Petite mise, et récupère ta mise à x2.",
    ]))
    return out

def telegram(c=None, maxi=3800):
    """Texte pour Telegram, decoupe en plusieurs messages (limite de Telegram : 4096 caracteres)
    sans jamais couper une section en deux. Renvoie une liste de messages."""
    e = lambda v: html.escape(v, quote=False)
    messages, cur = [], "🔎 <b>COMMENT LE ROBOT CHOISIT UN TOKEN</b>\n<i>(réglages actuels)</i>"
    for titre, l in sections(c):
        bloc = f"\n\n<b>{e(titre)}</b>\n" + "\n".join(
            e(x) if x.startswith("•") or x.endswith(":") else "• " + e(x) for x in l)
        if len(cur) + len(bloc) > maxi:
            messages.append(cur)
            cur = bloc.lstrip("\n")
        else:
            cur += bloc
    messages.append(cur)
    return messages

if __name__ == "__main__":
    print("\n\n----------\n\n".join(telegram()))
