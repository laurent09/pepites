#!/usr/bin/env python3
"""🧪 Labo de stratégies : chaque stratégie a SES propres réglages (sources, note, anti-rug, sécurité, revente, mise).
Elle part d'une copie des réglages de la 🎯 Stratégie ×1,6, puis le patron change ce qu'il veut.
Tout est fictif : aucune ne touche à la ×1,6, aux 3 tests existants, ni au bot (qui ne copie que la ×1,6).
Réglages : labo_conf.json (écrit par le tableau de bord). Achats : labo.json (écrit par le robot, via selection.passage)."""
import json, os, re, secrets, time
from datetime import datetime
from zoneinfo import ZoneInfo
import reglages, entrainement

CONF = os.path.join(reglages.DIR, "labo_conf.json")
FICHIER = os.path.join(reglages.DIR, "labo.json")
MAX_STRATS = 60   # 50 → 60 le 24/12 : Laurent veut « plein » de stratégies
PARIS = ZoneInfo("Europe/Paris")
PREFIXE = "🧪 Labo · "

# (clé, libellé, explication, type b=oui/non n=nombre, unité, pas, min, max, thème, réglage ×1,6 correspondant)
# (clé, libellé, ce que ça fait, type b=oui/non n=nombre, unité, pas, min, max, thème, réglage ×1,6 correspondant,
#  effet si Oui / si on monte, effet si Non / si on baisse)
CHAMPS = [
    ("src_alerte", "Acheter les vraies alertes", "Les tokens annoncés dans le groupe Telegram : déjà repérés comme prometteurs par le robot.",
     "b", "", 0, 0, 0, "🔎 Quels tokens", None, "Elle achète les tokens les plus vérifiés.", "Elle ignore les alertes et ne prend que les autres sources."),
    ("src_radar", "Acheter les tokens du 📡 radar", "Le radar repère chaque minute les tokens qui sortent tout juste de pump.fun, AVANT toute alerte.",
     "b", "", 0, 0, 0, "🔎 Quels tokens", None, "Elle entre plus tôt : gains possibles plus gros, mais plus de tokens qui s'effondrent.", "Moins d'achats, plus prudent."),
    ("src_nouv", "Acheter ceux de la 🆕 nouvelle source", "Une 2e source de tokens tout neufs, ajoutée récemment pour en trouver plus.",
     "b", "", 0, 0, 0, "🔎 Quels tokens", None, "Plus de tokens à choisir, encore peu testés.", "Elle ne prend pas ces tokens."),
    ("src_precoce", "Acheter les ⏩ entrées plus tôt", "Des tokens qui commencent à bouger, repérés juste avant qu'ils deviennent une vraie alerte.",
     "b", "", 0, 0, 0, "🔎 Quels tokens", None, "Elle achète avant l'alerte, donc à un prix plus bas, mais sans la confirmation de l'alerte.", "Elle attend que le token soit vraiment alerté."),
    ("src_escalier", "Acheter les 🪜 escaliers repérés", "Le guetteur d'escaliers surveille pendant quelques heures tous les tokens vus par le robot et repère ceux qui commencent à monter régulièrement, marche après marche (souvent poussés par un robot).",
     "b", "", 0, 0, 0, "🔎 Quels tokens", None, "Elle achète au début de l'escalier. La note et « vu il y a moins de » ne comptent pas pour eux.", "Elle ne prend pas ces tokens."),
    ("src_epingle", "Surveiller les 📌 tokens du message épinglé", "Les vraies alertes encore vivantes du message épinglé « Pépites en cours » (Telegram). Leur prix est relevé chaque minute ; elle achète dès que l'un d'eux REPART fort (voir les 2 réglages « 📌 » juste en dessous). Ajouté le 23/12 : SOLC, SOLG (×21), Cheese (×6,8), Qavvi (×5,4) ont explosé des heures après l'alerte.",
     "b", "", 0, 0, 0, "🔎 Quels tokens", None, "Elle guette les tokens épinglés qui repartent.", "Elle ne regarde pas le message épinglé."),
    ("ep_elan", "📌 Épinglés : remontée d'au moins", "De combien le prix doit être remonté depuis son plus bas des dernières minutes (et faire un nouveau plus haut) pour qu'elle achète.",
     "n", "%", 5, 3, 500, "🔎 Quels tokens", None, "Elle attend une remontée plus forte (plus sûr, mais plus tard).", "Elle achète dès la moindre remontée (plus tôt, mais plus de faux départs)."),
    ("ep_min", "📌 Épinglés : en moins de", "La fenêtre de temps pour mesurer la remontée.",
     "n", "min", 1, 2, 60, "🔎 Quels tokens", None, "Accepte des remontées plus lentes.", "Seulement les remontées très rapides."),
    ("esc_propre", "🪜 Seulement les escaliers « propres »", "Un escalier « propre » : déjà +30 % sur 30 min, des marches très régulières (moins de 5 % d'écart), presque pas de mèches (moins de 2 %), au moins 3 000 $ de volume par 5 min, token de moins d'1 h. Sur 218 escaliers étudiés, 87 % de ceux-là ont atteint +50 %.",
     "b", "", 0, 0, 0, "🔎 Quels tokens", None, "Beaucoup moins d'achats, mais bien plus sûrs.", "Elle prend tous les escaliers repérés."),
    ("note_min", "Note minimum", "Chaque token reçoit une note sur 100 (sécurité, âge, activité, réseaux…). Elle n'achète qu'à partir de cette note.",
     "n", "/100", 5, 0, 100, "🔎 Quels tokens", "sel_note_min", "Moins d'achats, des tokens mieux notés.", "Plus d'achats, mais des tokens plus risqués."),
    ("frais_min", "Token vu il y a moins de", "Temps écoulé depuis que le token a été repéré pour la première fois. Au-delà, elle ne l'achète plus.",
     "n", "min", 5, 1, 180, "🔎 Quels tokens", None, "Elle achète aussi des tokens repérés depuis longtemps (souvent déjà montés).", "Seulement des tokens tout frais : moins d'achats, mais elle arrive tôt."),
    ("age_min", "Âge du token : au moins", "Depuis combien de minutes le token est sorti de pump.fun. Elle n'achète pas les tokens plus jeunes. 0 = pas de limite.",
     "n", "min", 1, 0, 1440, "🔎 Quels tokens", None, "Elle attend que le token ait un peu vécu.", "Elle peut acheter des tokens tout juste sortis."),
    ("age_max", "Âge du token : au plus", "Elle n'achète pas les tokens plus vieux que ça. 0 = pas de limite. Étude du 20/12 : les tokens repérés entre 5 et 10 min ont le mieux marché, ceux de plus de 30 min ont perdu.",
     "n", "min", 1, 0, 1440, "🔎 Quels tokens", None, "Elle accepte des tokens plus vieux.", "Seulement des tokens très frais."),
    ("mc_min", "Valeur du token : au moins", "Ce que vaut le token en tout (market cap) au moment où elle le voit. 0 = pas de limite.",
     "n", "$", 1000, 0, 100000000, "🔎 Quels tokens", None, "Elle évite les tout petits tokens.", "Elle accepte les tout petits tokens."),
    ("mc_max", "Valeur du token : au plus", "0 = pas de limite. Étude du 20/12 : entre 15 000 et 35 000 $ = la meilleure zone.",
     "n", "$", 1000, 0, 100000000, "🔎 Quels tokens", None, "Elle accepte des tokens plus gros.", "Seulement de petits tokens."),
    ("liq_min", "Caisse : au moins", "L'argent dans la caisse du token (liquidité) au moment où elle le voit. 0 = pas de limite.",
     "n", "$", 1000, 0, 100000000, "🔎 Quels tokens", None, "Seulement des caisses plus grosses.", "Accepte les petites caisses."),
    ("liq_max", "Caisse : au plus", "0 = pas de limite. Étude du 20/12 : entre 20 000 et 36 000 $ = la meilleure zone.",
     "n", "$", 1000, 0, 100000000, "🔎 Quels tokens", None, "Accepte des caisses plus grosses.", "Seulement des caisses moyennes."),
    ("vol_max", "Volume échangé : au plus", "0 = pas de limite. Point du 21/12 : hors pump.fun, les tokens qui ont déjà un très gros volume dès qu'on les voit (> 50 000 $) étaient presque tous des rugs (copies gonflées).",
     "n", "$", 5000, 0, 100000000, "🔎 Quels tokens", None, "Accepte les tokens déjà très échangés.", "Évite les tokens au volume gonflé (souvent des rugs)."),
    ("vol_mc_max", "Volume / valeur : au plus", "Le volume échangé divisé par la valeur du token, au moment où on le voit. 0 = pas de limite. Point du 21/12 (381 achats réels) : au-dessus de 2, un tiers sont des rugs et −22 % par achat ; en dessous de 1, ≈ +1 %.",
     "n", "×", 0.5, 0, 100, "🔎 Quels tokens", None, "Accepte les tokens au volume gonflé.", "Évite les tokens au volume gonflé (souvent des rugs)."),
    ("m5p_min", "Élan : hausse sur 5 min au moins", "Le prix doit avoir monté d'au moins ce % sur les 5 dernières minutes (chiffre DexScreener). 0 = pas de condition. Piste du 21/12 : les tokens qui montaient juste avant l'achat étaient les meilleurs.",
     "n", "%", 5, 0, 1000, "🔎 Quels tokens", None, "Seulement les tokens qui montent fort à l'instant.", "Accepte aussi les tokens calmes."),
    ("m5p_max", "Rebond : baisse sur 5 min au moins", "Pour acheter APRÈS une chute (pari sur le rebond) : le prix doit avoir baissé d'au moins ce % sur 5 min. 0 = pas de condition.",
     "n", "%", 5, 0, 95, "🔎 Quels tokens", None, "Attend une chute plus forte avant d'acheter.", "Achète sur une petite baisse."),
    ("achats_min", "Acheteurs : au moins", "Part des achats parmi les échanges de la dernière heure. 60 % = plus d'acheteurs que de vendeurs. 0 = pas de condition.",
     "n", "%", 5, 0, 100, "🔎 Quels tokens", None, "Seulement quand les acheteurs dominent nettement.", "Accepte même quand les vendeurs dominent."),
    ("achats_max", "Acheteurs : au plus", "Part des achats sur 1 h au plus. Étude BLASTED (26/12) : les alertes qui gagnent ont souvent moins de 62 % d'acheteurs (pas encore la folie). 0 = pas de limite.",
     "n", "%", 5, 0, 100, "🔎 Quels tokens", None, "Évite les tokens déjà achetés par tout le monde.", "Accepte même les tokens très achetés."),
    ("rythme_min", "Nouveaux détenteurs par heure : au moins", "Engouement : combien de nouveaux détenteurs par heure (mesuré pour les vraies alertes). 0 = pas de condition.",
     "n", "/h", 100, 0, 100000, "🔎 Quels tokens", None, "Seulement les tokens où les gens arrivent en masse.", "Accepte les tokens plus calmes."),
    ("rythme_max", "Nouveaux détenteurs par heure : au plus", "Au-delà, souvent trop tard (la vague est passée). 0 = pas de limite.",
     "n", "/h", 100, 0, 100000, "🔎 Quels tokens", None, "Évite les emballements trop forts.", "Accepte les emballements."),
    ("age_vu_min", "Déjà âgé quand on le repère : au moins", "L'âge du token au moment où le robot l'a vu pour la première fois. Point du 22/12 2h47 (1 042 achats) : repérés à la naissance (moins de 9 min) = −18 % par achat et 1 rug sur 5 ; repérés à 9 min ou plus = +7,8 % par achat, 2 % de rugs. 0 = pas de condition.",
     "n", "min", 1, 0, 100000, "🔎 Quels tokens", None, "Seulement des tokens repérés plus vieux.", "Accepte les tokens repérés dès leur naissance."),
    ("h_debut", "Heures d'achat : à partir de", "Heure de Paris (0-23) à partir de laquelle elle peut acheter. Avec « jusqu'à », pour éviter le soir. Point du 22/12 8h47 (1 350 achats) : entre 18h et 3h ≈ 190 effondrements ; entre 3h et 15h, 1 seul. 0 et 0 = toute la journée.",
     "n", "h", 1, 0, 23, "🔎 Quels tokens", None, "Commence à acheter plus tard dans la journée.", "Commence à acheter plus tôt."),
    ("h_fin", "Heures d'achat : jusqu'à", "Heure de Paris (1-24) à laquelle elle arrête d'acheter (les achats en cours continuent d'être suivis). 0 = pas de limite.",
     "n", "h", 1, 0, 24, "🔎 Quels tokens", None, "Achète plus tard le soir.", "Arrête d'acheter plus tôt."),
    ("tx_usd_min", "Vraies transactions : taille moyenne au moins", "Volume échangé divisé par le nombre de transactions (24 h). Point du 21/12 soir : sous 5 $ par transaction, l'activité est fabriquée par des robots — 98 % de ces tokens finissent en rug (295 tokens), −29 % par achat sur 235 achats du labo. 0 = pas de condition.",
     "n", "$", 1, 0, 10000, "🔎 Quels tokens", None, "Écarte encore plus de tokens à la fausse activité.", "Accepte les tokens aux mini-transactions (souvent des rugs)."),
    ("reseaux", "Avec réseaux sociaux ou site", "Oui = seulement les tokens qui ont un compte (X, Telegram…) ou un site affiché sur DexScreener.",
     "b", "", 0, 0, 0, "🔎 Quels tokens", None, "Écarte les tokens sans rien derrière.", "Accepte tous les tokens."),
    ("securite", "Sécurité Rugcheck", "Rugcheck vérifie le token : le créateur peut-il fabriquer des tokens ou bloquer les portefeuilles ? Un seul portefeuille détient-il trop ?",
     "b", "", 0, 0, 0, "🛡 Protection", None, "Évite les pièges grossiers (conseillé).", "Achète même les tokens refusés : utile pour voir si la sécurité fait rater des gains."),
    ("garde_fou", "Garde-fou si la sécurité est coupée", "Quand la sécurité Rugcheck est sur Non : refuse quand même un token dont la caisse (LP) n'est pas verrouillée — le créateur pourrait la vider d'un coup — ou dont un seul portefeuille (ou le créateur) détient plus de la moitié, ou qui n'a pas été lancé sur pump.fun (copies d'un vrai token, créées ailleurs puis vidées).",
     "b", "", 0, 0, 0, "🛡 Protection", None, "Évite les rugs « caisse vidée » et les arnaques grossières, même sans Rugcheck.", "Sans Rugcheck, elle achète vraiment tout."),
    ("pumpfun_seul", "Garde-fou : seulement les tokens lancés sur pump.fun", "Quand le garde-fou est allumé : Oui = refuse les tokens lancés ailleurs que sur pump.fun. Étude du 20/12 soir : les tokens lancés ailleurs, valeur 15-25 k$, ont été les meilleurs (+11 %/achat).",
     "b", "", 0, 0, 0, "🛡 Protection", None, "Évite les copies créées ailleurs, mais rate les tokens des autres plateformes.", "Accepte les tokens des autres plateformes (leur caisse n'est jamais verrouillée) : le garde-fou vérifie seulement le plus gros portefeuille."),
    ("antirug_actif", "Anti-rug", "Bloque les tokens qui ressemblent aux arnaques passées : trop jeunes, trop peu d'argent dans la caisse, ou trop tenus par les initiés. Les 3 seuils sont juste en dessous.",
     "b", "", 0, 0, 0, "🛡 Protection", "antirug_actif", "Moins de chutes brutales, mais quelques bons tokens ratés.", "Plus d'achats, mais plus de « rugs » (créateurs qui partent avec la caisse)."),
    ("antirug_age_min", "Anti-rug : âge minimum sur PumpSwap", "PumpSwap, c'est là où le token s'échange après pump.fun. Âge minimum qu'il doit avoir là-bas.",
     "n", "min", 1, 0, 1440, "🛡 Protection", "antirug_age_min", "Elle attend que le token se calme : moins de rugs, mais elle arrive plus tard.", "Elle entre plus tôt : plus risqué."),
    ("antirug_liq", "Anti-rug : liquidité minimum", "La liquidité, c'est l'argent dans la caisse du token pour acheter et vendre. Petite caisse = le prix s'écroule vite.",
     "n", "$", 500, 0, 1000000, "🛡 Protection", "antirug_liq", "Seulement des tokens avec une vraie caisse : plus sûr, moins d'achats.", "Accepte les petites caisses : plus d'achats, chutes plus fortes."),
    ("antirug_seuil", "Anti-rug : initiés au maximum", "Part du token tenue par des groupes de portefeuilles liés entre eux (souvent les créateurs et leurs amis).",
     "n", "%", 1, 1, 100, "🛡 Protection", "antirug_seuil", "Elle tolère plus d'initiés : plus d'achats, mais ils peuvent tout revendre d'un coup.", "Plus strict : elle refuse dès qu'il y a un peu d'initiés."),
    ("esc_actif", "Tokens « escalier » 🪜", "Des tokens qui montent lentement et régulièrement, poussés par un robot (des milliers de toutes petites transactions).",
     "b", "", 0, 0, 0, "🛡 Protection", "esc_actif", "Elle les achète même si l'anti-rug liquidité les bloquerait, et les revend tout à ×1,6.", "Elle les traite comme les autres tokens."),
    ("tout_x", "Revendre tout à", "Le multiple du prix d'achat où elle revend tout. ×1,6 = +60 %. 0 = ancienne règle (moitié à ×2, puis le reste quand ça redescend).",
     "n", "×", 0.1, 0, 100, "💰 Revente", "top_x", "Elle vise des gains plus gros, mais plus de tokens retombent avant d'y arriver.", "Elle encaisse plus vite : petits gains, plus souvent."),
    ("moitie_x", "Revendre la moitié à", "Elle vend la MOITIÉ dès ce multiple, pour mettre une partie du gain à l'abri. Le reste suit la revente du dessus. Non = pas de vente de la moitié.",
     "n", "×", 0.05, 0, 10, "💰 Revente", None, "Elle sécurise plus tard (gains plus gros, mais moins souvent).", "Elle sécurise très tôt : protège mieux quand ça s'effondre juste après."),
    ("x1", "Protéger le gain dès", "Dès que le prix a atteint ce multiple, elle revend tout s'il retombe au prix d'achat : un token qui a bien monté ne repasse jamais en perte. 0 = non. Ajouté le 23/12 pour laisser courir les grosses montées sans tout reperdre.",
     "n", "×", 0.05, 0, 10, "💰 Revente", None, "Elle protège plus tard (laisse plus de place aux secousses).", "Elle protège très tôt : moins de pertes, mais revend parfois avant la vraie montée."),
    ("recul", "Laisser courir : revendre le reste s'il recule de", "Après la moitié vendue à ×2, le reste est revendu si le prix recule de ce % depuis son plus haut. 0 = réglage commun (20 %). Ajouté le 24/12 : JUNE est passé de 155 k$ à 1,2 M$, a reculé de 35 %, puis est monté à 2 M$.",
     "n", "%", 5, 0, 90, "💰 Revente", None, "Elle garde plus longtemps les grosses montées (accepte de plus gros reculs).", "Elle revend plus vite après le plus haut."),
    ("stop", "Stop : tout vendre si le prix perd", "Si le prix tombe de ce % sous le prix d'achat, elle vend tout pour limiter la perte.",
     "n", "%", 5, 10, 95, "💰 Revente", "sortie_chute", "Elle supporte plus les secousses, mais les pertes sont plus grosses.", "Elle coupe vite les pertes, mais vend parfois juste avant une remontée."),
    ("duree_max", "Revendre tout au bout de", "Durée maximum de garde : à ce moment-là, elle revend tout, quel que soit le prix. 0 = pas de limite. Les escaliers finissent presque toujours par chuter (la moitié dans les 1 h 45).",
     "n", "min", 5, 0, 1440, "💰 Revente", None, "Elle laisse plus de temps au token pour monter, mais risque d'être encore là quand il chute.", "Elle sort plus tôt, avant la chute, quitte à rater la fin de la montée."),
    ("mise", "Mise fictive par achat", "L'argent fictif misé à chaque achat. Ça change la taille des gains en €, pas le % : compare les stratégies en %.",
     "n", "SOL", 0.01, 0.01, 10, "🎒 Mise", "sel_mise", "Gains et pertes plus gros en €.", "Gains et pertes plus petits en €."),
    ("max", "Tokens gardés en même temps, au maximum", "Combien de tokens elle peut garder en même temps. Quand elle est au maximum, elle attend d'en revendre un.",
     "n", "", 1, 1, 50, "🎒 Mise", "sel_max", "Plus d'achats en même temps, donc plus d'argent en jeu.", "Plus sélective : elle rate les tokens arrivés pendant qu'elle est pleine."),
]

def defauts(c):
    """Les réglages de la 🎯 Stratégie ×1,6 en ce moment (point de départ d'une nouvelle stratégie)."""
    return {"src_alerte": True, "src_radar": True, "src_nouv": True, "src_precoce": True, "note_min": c["sel_note_min"], "frais_min": 15,
            "securite": True, "antirug_actif": bool(c["antirug_actif"]), "antirug_age_min": c["antirug_age_min"], "antirug_liq": c["antirug_liq"],
            "antirug_seuil": c["antirug_seuil"], "esc_actif": bool(c["esc_actif"]), "tout_x": c["top_x"], "moitie_x": 0,
            "stop": c["sortie_chute"], "mise": c["sel_mise"], "max": c["sel_max"], "src_escalier": False, "duree_max": 0, "esc_propre": False, "garde_fou": False, "age_min": 0, "age_max": 0, "mc_min": 0, "mc_max": 0, "liq_min": 0, "liq_max": 0, "pumpfun_seul": True, "vol_max": 0, "vol_mc_max": 0, "m5p_min": 0, "m5p_max": 0, "achats_min": 0, "reseaux": False, "tx_usd_min": 0, "age_vu_min": 0, "h_debut": 0, "h_fin": 0, "x1": 0,
            "achats_max": 0, "rythme_min": 0, "rythme_max": 0, "src_epingle": False, "ep_elan": 15, "ep_min": 5, "recul": 0}

NOUVEAUX = {"src_escalier": False, "duree_max": 0, "esc_propre": False, "garde_fou": False, "age_min": 0, "age_max": 0,
            "mc_min": 0, "mc_max": 0, "liq_min": 0, "liq_max": 0, "pumpfun_seul": True, "vol_max": 0, "vol_mc_max": 0, "m5p_min": 0, "m5p_max": 0, "achats_min": 0, "reseaux": False, "tx_usd_min": 0, "age_vu_min": 0, "h_debut": 0, "h_fin": 0, "x1": 0,
            "achats_max": 0, "rythme_min": 0, "rythme_max": 0, "src_epingle": False, "ep_elan": 15, "ep_min": 5, "recul": 0}   # champs ajoutés après la création de certaines stratégies

def _lire(f, defaut):
    try:
        with open(f) as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else defaut
    except (FileNotFoundError, ValueError):
        return defaut

def _ecrire(f, d):
    with open(f + ".tmp", "w") as fh:
        json.dump(d, fh, ensure_ascii=False)
    os.replace(f + ".tmp", f)

def mise_wallet(R, b, robot=False):
    """💼 Comme un vrai wallet (demande de Laurent du 23/12) : la mise suit le solde. Départ 1 SOL et 0,1 par achat = 10 % du wallet ;
    si le wallet monte à 1,5 SOL, elle mise 0,15 ; s'il descend à 0,8, elle mise 0,08. Les gains se cumulent (intérêts composés).
    La stratégie suivie par le robot garde sa mise fixe (on n'y touche pas sans l'accord de Laurent)."""
    if robot or not b.get("capital") or b["solde"] <= 0:
        return R["mise"]
    return round(max(R["mise"] * b["solde"] / b["capital"], 0.001), 4)

def robot_strat():
    """La stratégie du labo que le robot d'achat suit (None = il suit le 🎯 TOP, comme avant)."""
    conf = _lire(CONF, {})
    return next((x for x in conf.get("strats") or [] if x["id"] == conf.get("robot") and x.get("actif")), None)

def robot_n_strat(n):
    """🤖2 🤖3 La stratégie du labo que le robot n (2 ou 3, simulation seulement) suit (None = il est arrêté)."""
    conf = _lire(CONF, {})
    return next((x for x in conf.get("strats") or [] if x["id"] == conf.get(f"robot{n}") and x.get("actif")), None)

ROBOTS_SIM = (2, 3, 4)   # 🤖4 ajouté le 26/12 (demande de Laurent)

def robot_departs():
    """Depuis quand chaque robot suit sa stratégie (pour comparer les 2 robots)."""
    conf = _lire(CONF, {})
    return {"robot_t": conf.get("robot_t"), **{f"robot{n}_t": conf.get(f"robot{n}_t") for n in ROBOTS_SIM}}

def accueil():
    """Les stratégies épinglées (📌 en haut de la liste et sur l'accueil), par nom de wallet."""
    return _lire(CONF, {}).get("accueil") or []

def strats():
    ss = _lire(CONF, {}).get("strats") or []
    for x in ss:
        x["regl"] = dict(NOUVEAUX, **x.get("regl", {}))
    return ss

def valider(regl, base):
    """Ne garde que les champs connus, dans les bornes. Renvoie (réglages, erreurs)."""
    out, err = dict(base), []
    for k, lib, _, typ, u, _, mn, mx, _, _, _, _ in CHAMPS:
        if k not in regl:
            continue
        if typ == "b":
            out[k] = bool(regl[k])
            continue
        try:
            v = float(regl[k])
        except (TypeError, ValueError):
            err.append(f"{lib} : nombre attendu")
            continue
        if k in ("tout_x", "moitie_x", "x1") and v and v < 1.05:
            err.append(f"{lib} : 0 (non) ou au moins 1,05")
            continue
        if v < mn or v > mx:
            err.append(f"{lib} : entre {mn:g} et {mx:g}")
            continue
        out[k] = round(v, 4)
    if not any(out.get(s) for s in ("src_alerte", "src_radar", "src_nouv", "src_precoce", "src_escalier", "src_epingle")):
        err.append("Il faut au moins une source de tokens.")
    if out.get("moitie_x") and out.get("tout_x") and out["moitie_x"] >= out["tout_x"]:
        err.append("La moitié doit partir AVANT la revente du reste (moitié < tout).")
    return out, err

def nom_propre(nom):
    nom = re.sub(r"\s+", " ", str(nom or "")).strip()[:40]
    return nom

def action(a, donnees, c):
    """Créer, modifier, mettre en pause ou supprimer une stratégie. Renvoie (strats, erreur)."""
    conf = _lire(CONF, {})
    ss = conf.setdefault("strats", [])
    s = next((x for x in ss if x["id"] == donnees.get("id")), None)
    if a == "creer":
        if len(ss) >= MAX_STRATS:
            return ss, f"{MAX_STRATS} stratégies au maximum : supprime-en une d'abord."
        nom = nom_propre(donnees.get("nom")) or f"Test {len(ss) + 1}"
        if any(x["nom"].lower() == nom.lower() for x in ss):
            return ss, "Ce nom existe déjà."
        base = dict(next((x for x in ss if x["id"] == donnees.get("copie")), {}).get("regl") or defauts(c))
        regl, err = valider(donnees.get("regl") or {}, base)
        if err:
            return ss, " ".join(err)
        ss.append({"id": "L" + secrets.token_hex(4), "nom": nom, "cree": time.time(), "actif": True, "regl": regl})
    elif a == "robot" and not donnees.get("id"):
        conf["robot"], conf["robot_t"] = "", time.time()
    elif a == "robot_n" and not donnees.get("id"):   # 🤖2 🤖3 robot 2 ou 3 arrêté
        n = int(donnees.get("n") or 0)
        if n not in ROBOTS_SIM:
            return ss, "Robot inconnu."
        conf[f"robot{n}"], conf[f"robot{n}_t"] = "", time.time()
    elif a == "epingler":   # 📌 n'importe quelle stratégie (labo ou non) : en haut de la liste et sur l'accueil
        nom, ep = str(donnees.get("nom") or "")[:80], conf.setdefault("accueil", [])
        if not nom:
            return ss, "Il faut un nom."
        if nom in ep:
            ep.remove(nom)
        else:
            ep.append(nom)
    elif not s:
        return ss, "Stratégie introuvable."
    elif a == "modifier":
        if "nom" in donnees:
            nom = nom_propre(donnees["nom"])
            if not nom:
                return ss, "Il faut un nom."
            if any(x["nom"].lower() == nom.lower() and x is not s for x in ss):
                return ss, "Ce nom existe déjà."
            ep = conf.get("accueil") or []
            if PREFIXE + s["nom"] in ep:
                ep[ep.index(PREFIXE + s["nom"])] = PREFIXE + nom
            s["nom"] = nom
        if "actif" in donnees:
            s["actif"] = bool(donnees["actif"])
        if "regl" in donnees:
            regl, err = valider(donnees["regl"] or {}, s["regl"])
            if err:
                return ss, " ".join(err)
            s["regl"] = regl
            s["modifie"] = time.time()
    elif a == "robot":   # 🤖 le robot d'achat suit cette stratégie (id vide = le 🎯 TOP, comme avant)
        conf["robot"] = s["id"] if s and donnees.get("oui", True) else ""
        conf["robot_t"] = time.time()
    elif a == "robot_n":   # 🤖2 🤖3 le robot 2 ou 3 (simulation seulement) suit cette stratégie, à partir de maintenant
        n = int(donnees.get("n") or 0)
        if n not in ROBOTS_SIM:
            return ss, "Robot inconnu."
        if conf.get(f"robot{n}") and conf.get(f"robot{n}") != s["id"]:
            conf[f"robot{n}_ancien"] = conf[f"robot{n}"]   # ses tokens en cours restent revendus par l'ancienne stratégie
        conf[f"robot{n}"], conf[f"robot{n}_t"] = s["id"], time.time()
    elif a == "zero":   # 🔄 la stratégie repart de zéro : le robot efface ses achats fictifs à son prochain passage (ses réglages restent)
        s["zero"] = time.time()
    elif a == "supprimer":
        if conf.get("robot") == s["id"]:
            conf["robot"] = ""
        for n in ROBOTS_SIM:
            if conf.get(f"robot{n}") == s["id"]:
                conf[f"robot{n}"] = ""
        ss.remove(s)
        ar = conf.setdefault("archives", [])   # 💾 on garde ses réglages pour pouvoir la remettre
        ar.append({"nom": s["nom"], "regl": s["regl"], "cree": s.get("cree"), "supprime": time.time()})
        del ar[:-300]
        d = _lire(FICHIER, {})
        (d.get("pos") or {}).pop(s["id"], None)
        _ecrire(FICHIER, d)
    else:
        return ss, "Action inconnue."
    _ecrire(CONF, conf)
    return ss, None

# ---------- moteur (appelé par selection.passage à chaque passage du robot) ----------
def source(t):
    if t.get("src_ep"):
        return "epingle"
    if t.get("src_esc"):
        return "escalier"
    if t.get("tag"):
        return "alerte"
    return {"radar": "radar", "nouv": "nouv"}.get(t.get("src_test"), "precoce")

NOM_SOURCE = {"epingle": "message épinglé 📌", "escalier": "escalier 🪜", "alerte": "vraie alerte", "radar": "radar 📡", "nouv": "nouvelle source 🆕", "precoce": "entrée plus tôt ⏩"}

def regle(R, c, esc):
    """La règle de revente d'une stratégie, pour entrainement.avancer."""
    obj = c["esc_x"] if esc else (R["tout_x"] or None)
    g = {"stop": 1 - R["stop"] / 100, "recul": (R.get("recul") or c["top_recul"]) / 100}
    if obj:
        g["tout"] = obj
    if R.get("moitie_x") and (not obj or R["moitie_x"] < obj):
        g["moitie"] = R["moitie_x"]
    if R.get("duree_max"):
        g["temps"], g["temps_x"] = R["duree_max"] * 60, 99   # tout revendu au bout de la durée, quel que soit le prix
    if R.get("x1"):
        g["x1"] = R["x1"]   # 🔒 dès ×x1, revendu s'il retombe au prix d'achat
    return g

def graine_1912(c):
    """Une seule fois (demande du 19/12) : stratégie d'essai « Moitié à ×1,3 » = ×1,6 qui vend la moitié dès ×1,3."""
    conf = _lire(CONF, {})
    if conf.get("_m13_1912"):
        return
    action("creer", {"nom": "Moitié à ×1,3", "regl": {"moitie_x": 1.3, "tout_x": c.get("top_x") or 1.6}}, c)
    conf = _lire(CONF, {})
    conf["_m13_1912"] = True
    _ecrire(CONF, conf)

def graine_esc(c):
    """Une seule fois (demande du 19/12) : stratégie d'essai « 🪜 Escaliers »."""
    conf = _lire(CONF, {})
    if conf.get("_esc_1912"):
        return
    base = {"src_alerte": False, "src_radar": False, "src_nouv": False, "src_precoce": False, "src_escalier": True, "note_min": 0,
            "securite": True, "antirug_actif": False, "esc_actif": False, "moitie_x": 0, "stop": 20, "mise": 0.1, "max": 5}
    action("creer", {"nom": "🪜 Escaliers ×1,5", "regl": dict(base, tout_x=1.5, duree_max=60)}, c)   # ≈ 65 % gagnants, +12 % par achat (test du 19/12)
    action("creer", {"nom": "🪜 Escaliers ×1,3", "regl": dict(base, tout_x=1.3, duree_max=45)}, c)   # ≈ 70 % gagnants, +5 % par achat
    conf = _lire(CONF, {})
    conf["_esc_1912"] = True
    _ecrire(CONF, conf)

def graine_esc2(c):
    """Une seule fois (demande du 19/12) : « 🪜 Escaliers propres » et « 🪜 Escaliers sans sécurité »."""
    conf = _lire(CONF, {})
    if conf.get("_esc2_1912"):
        return
    base = {"src_alerte": False, "src_radar": False, "src_nouv": False, "src_precoce": False, "src_escalier": True, "note_min": 0,
            "antirug_actif": False, "esc_actif": False, "moitie_x": 0, "stop": 20, "mise": 0.1, "max": 5, "tout_x": 1.5, "duree_max": 60}
    action("creer", {"nom": "🪜 Escaliers propres", "regl": dict(base, securite=True, esc_propre=True)}, c)
    action("creer", {"nom": "🪜 Escaliers sans sécurité", "regl": dict(base, securite=False, garde_fou=True)}, c)
    conf = _lire(CONF, {})
    conf["_esc2_1912"] = True
    _ecrire(CONF, conf)

def correction_rug_2012():
    """Une seule fois (20/12) : les faux gains géants (UGOS, PUMPTRACK, INSTAR…) venaient d'un prix absurde
    affiché quand la caisse du token était vidée (rug). On les remet à ce qu'ils valaient vraiment : rien."""
    conf = _lire(CONF, {})
    if conf.get("_rug2012"):
        return
    d = _lire(FICHIER, {})
    for pos in (d.get("pos") or {}).values():
        for p in pos:
            for st in (p.get("j", {}).get("strat") or {}).values():
                for v in st.get("ventes") or []:
                    if str(v[0]).startswith("objectif") and v[1] >= 20:
                        st["recu"] = max(st.get("recu", 0) - v[3] * st.get("mise", 0), 0)
                        v[0], v[1], v[3] = "rug", 0, 0
    _ecrire(FICHIER, d)
    conf = _lire(CONF, {})
    conf["_rug2012"] = True
    _ecrire(CONF, conf)

FAUX_2012 = {"9whbyjSzANiCqZrRC7ADoYKqUX1V7jCGSYnPY1CnjU7", "5nQxqELrdc1ro1QuNaxzv59jQYyDUhihbXMY5faLa2iM",
             "AEn3b7mora3hscSBKQNUbbSL7EdnmNB1CeXu5xAxepJs"}   # faux INSTAR, UGOS, faux PUMPTRACK (copies vidées)

def retrait_faux_2012():
    """Une seule fois (demande du 20/12) : on retire ces 3 faux tokens des listes du labo, ils faussent les résultats."""
    conf = _lire(CONF, {})
    if conf.get("_faux2012"):
        return
    d = _lire(FICHIER, {})
    d["pos"] = {k: [p for p in v if p.get("addr") not in FAUX_2012] for k, v in (d.get("pos") or {}).items()}
    _ecrire(FICHIER, d)
    conf = _lire(CONF, {})
    conf["_faux2012"] = True
    _ecrire(CONF, conf)

def graine_eclair_2012(c):
    """Une seule fois (demande du 20/12) : « ⚡ Éclair 5 min » = radar + nouvelle source, revendu très vite.
    Étude sur 1 297 tokens : revendre au bout de 5 min (ou ×1,5, ou −20 %) ≈ +3 à +5 % par achat sur ces 2 sources."""
    conf = _lire(CONF, {})
    if conf.get("_eclair2012"):
        return
    _, err = action("creer", {"nom": "⚡ Éclair 5 min", "regl": {
        "src_alerte": False, "src_radar": True, "src_nouv": True, "src_precoce": False, "src_escalier": False, "note_min": 0,
        "frais_min": 3, "securite": False, "garde_fou": True, "antirug_actif": False, "esc_actif": False,
        "tout_x": 1.5, "moitie_x": 0, "stop": 20, "duree_max": 5, "mise": 0.1, "max": 5}}, c)
    if err and "existe déjà" not in err:
        print(f"labo éclair : {err}")
        return
    conf = _lire(CONF, {})
    conf["_eclair2012"] = True
    _ecrire(CONF, conf)

def graine_eclair2_2012(c):
    """Une seule fois (demande du 20/12) : « ⚡ Éclair 5-10 min » = comme Éclair, mais seulement les tokens âgés de 3 à 10 min
    (étude 20/12 : repérés vers 5-10 min ≈ +7 % radar, +22 % nouvelle source, 75 % gagnants)."""
    conf = _lire(CONF, {})
    if conf.get("_eclair2_2012"):
        return
    _, err = action("creer", {"nom": "⚡ Éclair 5-10 min", "regl": {
        "src_alerte": False, "src_radar": True, "src_nouv": True, "src_precoce": False, "src_escalier": False, "note_min": 0,
        "frais_min": 3, "age_min": 3, "age_max": 10, "securite": False, "garde_fou": True, "antirug_actif": False, "esc_actif": False,
        "tout_x": 1.5, "moitie_x": 0, "stop": 20, "duree_max": 5, "mise": 0.1, "max": 5}}, c)
    if err and "existe déjà" not in err:
        print(f"labo éclair 5-10 : {err}")
        return
    conf = _lire(CONF, {})
    conf["_eclair2_2012"] = True
    _ecrire(CONF, conf)

PERDANTS_2012 = ("Moitié à ×1,3", "🪜 Escaliers ×1,3", "🪜 Escaliers ×1,5", "🪜 Escaliers sans sécurité")

def retrait_perdants_2012(c):
    """Une seule fois (demande du 20/12) : on enlève les stratégies qui perdent beaucoup (−20 % ou pire), pour ne pas mélanger."""
    conf = _lire(CONF, {})
    if conf.get("_perd2012"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in PERDANTS_2012:
            action("supprimer", {"id": s["id"]}, c)
    conf = _lire(CONF, {})
    conf["_perd2012"] = True
    _ecrire(CONF, conf)

LOT_2012 = [   # (nom, sources, revente) — demande du 20/12 : en essayer plein pour trouver la bonne
    ("🆕 Nouvelle source 3-10 min", {"src_radar": False}, {"tout_x": 1.5, "stop": 20, "duree_max": 5}),
    ("🆕 Nouvelle source · laisse courir", {"src_radar": False}, {"tout_x": 2, "stop": 20, "duree_max": 15}),
    ("⚡ 3-10 min · stop serré", {}, {"tout_x": 100, "stop": 10, "duree_max": 5}),
    ("⚡ 3-10 min · 3 min", {}, {"tout_x": 1.5, "stop": 20, "duree_max": 3}),
    ("⚡ 3-10 min · 10 min", {}, {"tout_x": 1.5, "stop": 20, "duree_max": 10}),
    ("⚡ 3-10 min · petits gains", {}, {"tout_x": 1.2, "stop": 20, "duree_max": 5}),
    ("⚡ 3-10 min · avec Rugcheck", {"securite": True}, {"tout_x": 1.5, "stop": 20, "duree_max": 5}),
]

def graine_lot_2012(c):
    """Une seule fois (demande du 20/12) : 7 variantes de l'Éclair 5-10 min (tokens âgés de 3 à 10 min)."""
    conf = _lire(CONF, {})
    if conf.get("_lot2012"):
        return
    base = {"src_alerte": False, "src_radar": True, "src_nouv": True, "src_precoce": False, "src_escalier": False, "note_min": 0,
            "frais_min": 3, "age_min": 3, "age_max": 10, "securite": False, "garde_fou": True, "antirug_actif": False, "esc_actif": False,
            "moitie_x": 0, "mise": 0.1, "max": 5}
    for nom, src, rev in LOT_2012:
        _, err = action("creer", {"nom": nom, "regl": dict(base, **src, **rev)}, c)
        if err and "existe déjà" not in err:
            print(f"labo lot : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_lot2012"] = True
    _ecrire(CONF, conf)

LOT_ZONE_2012 = [   # étude des fiches du 20/12 soir : valeur 15-35 k$ et caisse 20-36 k$ ≈ +14 à +19 %/achat, 85 % gagnants, sur les 2 moitiés
    ("💎 Zone 15-35k", {"tout_x": 1.5, "stop": 20, "duree_max": 5}),
    ("💎 Zone 15-35k · laisse courir", {"tout_x": 2, "stop": 20, "duree_max": 15}),
    ("💎 Zone 15-35k · stop serré", {"tout_x": 100, "stop": 10, "duree_max": 5}),
]

def graine_zone_2012(c):
    """Une seule fois (point du 20/12) : 3 stratégies « zone » (petite valeur, caisse moyenne)."""
    conf = _lire(CONF, {})
    if conf.get("_zone2012"):
        return
    base = {"src_alerte": False, "src_radar": True, "src_nouv": True, "src_precoce": False, "src_escalier": False, "note_min": 0,
            "frais_min": 3, "mc_min": 15000, "mc_max": 35000, "liq_min": 20000, "liq_max": 36000, "securite": False, "garde_fou": True,
            "antirug_actif": False, "esc_actif": False, "moitie_x": 0, "mise": 0.1, "max": 5}
    for nom, rev in LOT_ZONE_2012:
        _, err = action("creer", {"nom": nom, "regl": dict(base, **rev)}, c)
        if err and "existe déjà" not in err:
            print(f"labo zone : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_zone2012"] = True
    _ecrire(CONF, conf)

LOT_HORS_PUMP_2012 = [   # point du 20/12 soir : tokens lancés ailleurs que sur pump.fun, valeur 15-25 k$ ≈ +11 %/achat, 83 % gagnants (707 tokens, 2 moitiés)
    ("🌐 Hors pump.fun 15-25k", {"tout_x": 1.5, "stop": 20, "duree_max": 5}),
    ("🌐 Hors pump.fun 15-25k · stop serré", {"tout_x": 100, "stop": 10, "duree_max": 5}),
    ("🌐 Hors pump.fun 15-25k · ×2 15 min", {"tout_x": 2, "stop": 20, "duree_max": 15}),
    ("🌐 Hors pump.fun 15-25k · sans garde-fou", {"tout_x": 1.5, "stop": 20, "duree_max": 5, "garde_fou": False}),
]
PERDANTS_2012B = ("⚡ 3-10 min · stop serré", "⚡ 3-10 min · 10 min", "⚡ 3-10 min · avec Rugcheck", "⚡ Éclair 5-10 min", "⚡ Éclair 5 min")

def point_2012b(c):
    """Une seule fois (point automatique du 20/12 soir) : stratégies « hors pump.fun », zones ouvertes aux autres plateformes,
    retrait des stratégies très perdantes (plus de 20 achats, −5 à −21 %/achat en vrai)."""
    conf = _lire(CONF, {})
    if conf.get("_point2012b"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in PERDANTS_2012B and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
        elif s["nom"].startswith("💎 Zone"):
            action("modifier", {"id": s["id"], "regl": {"pumpfun_seul": False}}, c)
    base = {"src_alerte": False, "src_radar": True, "src_nouv": True, "src_precoce": False, "src_escalier": False, "note_min": 0,
            "frais_min": 3, "mc_min": 15000, "mc_max": 25000, "securite": False, "garde_fou": True, "pumpfun_seul": False,
            "antirug_actif": False, "esc_actif": False, "moitie_x": 0, "mise": 0.1, "max": 5}
    for nom, rev in LOT_HORS_PUMP_2012:
        _, err = action("creer", {"nom": nom, "regl": dict(base, **rev)}, c)
        if err and "existe déjà" not in err:
            print(f"labo point : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_point2012b"] = True
    _ecrire(CONF, conf)

LOT_2112 = [   # point du 21/12 1h47 : hors pump.fun, volume < 50 k$ au moment où on le voit = +11 %/achat en vrai (38 achats), > 50 k$ = −24 % (rugs)
    ("🌐 Hors pump.fun · petit volume", {"tout_x": 1.5, "stop": 20, "duree_max": 5}),
    ("🌐 Hors pump.fun · petit volume ×1,3", {"tout_x": 1.3, "stop": 20, "duree_max": 5}),
]
RETIRES_2112 = ("🌐 Hors pump.fun 15-25k · ×2 15 min", "🌐 Hors pump.fun 15-25k · stop serré", "🌐 Hors pump.fun 15-25k · sans garde-fou")

def point_2112(c):
    """Une seule fois (point du 21/12 1h47) : 💎 Zone remises comme avant (pump.fun seulement) et à zéro — ouvertes aux autres
    plateformes, elles se sont fait vider (rugs) ; 3 🌐 perdantes retirées ; 2 stratégies « petit volume »."""
    conf = _lire(CONF, {})
    if conf.get("_point2112"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2112 and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
        elif s["nom"].startswith("💎 Zone"):
            action("modifier", {"id": s["id"], "regl": {"pumpfun_seul": True}}, c)
            action("zero", {"id": s["id"]}, c)
    base = {"src_alerte": False, "src_radar": True, "src_nouv": True, "src_precoce": False, "src_escalier": False, "note_min": 0,
            "frais_min": 3, "mc_min": 15000, "mc_max": 25000, "vol_max": 50000, "securite": False, "garde_fou": True, "pumpfun_seul": False,
            "antirug_actif": False, "esc_actif": False, "moitie_x": 0, "mise": 0.1, "max": 5}
    for nom, rev in LOT_2112:
        _, err = action("creer", {"nom": nom, "regl": dict(base, **rev)}, c)
        if err and "existe déjà" not in err:
            print(f"labo point : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_point2112"] = True
    _ecrire(CONF, conf)

LOT_2112B = [   # point du 21/12 7h48 : volume / valeur < 1 au moment où on le voit (381 achats réels : ≥ 2 = −22 %/achat, 1 rug sur 3)
    ("🧮 3-10 min · volume sain", {"age_min": 3, "age_max": 10, "tout_x": 1.5, "stop": 20, "duree_max": 3}),
    ("🧮 3-10 min · volume sain · 5 min", {"age_min": 3, "age_max": 10, "tout_x": 1.5, "stop": 20, "duree_max": 5}),
    ("🧮 Hors pump.fun · volume sain", {"pumpfun_seul": False, "mc_min": 15000, "mc_max": 25000, "tout_x": 1.5, "stop": 20, "duree_max": 5}),
    ("🧮 Tous âges · volume sain", {"tout_x": 1.5, "stop": 20, "duree_max": 5}),
]
RETIRES_2112B = ("🌐 Hors pump.fun 15-25k", "🌐 Hors pump.fun · petit volume", "🌐 Hors pump.fun · petit volume ×1,3", "⚡ 3-10 min · petits gains")

def point_2112b(c):
    """Une seule fois (point du 21/12 7h48) : 4 perdantes retirées (> 50 achats chacune), 4 stratégies « volume sain » (volume / valeur ≤ 1)."""
    conf = _lire(CONF, {})
    if conf.get("_point2112b"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2112B and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    base = {"src_alerte": False, "src_radar": True, "src_nouv": True, "src_precoce": False, "src_escalier": False, "note_min": 0,
            "frais_min": 3, "vol_mc_max": 1, "securite": False, "garde_fou": True, "antirug_actif": False, "esc_actif": False,
            "moitie_x": 0, "mise": 0.1, "max": 5}
    for nom, rev in LOT_2112B:
        _, err = action("creer", {"nom": nom, "regl": dict(base, **rev)}, c)
        if err and "existe déjà" not in err:
            print(f"labo point : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_point2112b"] = True
    _ecrire(CONF, conf)

LOT_2112C = [   # point du 21/12 14h : la revente ne sauve pas un mauvais choix ; seule règle proche de 0 sur les vrais achats : ×3 / −10 % / 1 h
    ("🧮 Tous âges · volume sain · ×3 1 h", {}, {"tout_x": 3, "stop": 10, "duree_max": 60}),
    ("🧮 3-10 min · volume sain · ×3 1 h", {"age_min": 3, "age_max": 10}, {"tout_x": 3, "stop": 10, "duree_max": 60}),
]

def point_2112c(c):
    """Une seule fois (point du 21/12 14h) : ⚡ 3-10 min · 3 min retirée (108 achats, −20 %), 2 stratégies « ×3 / −10 % / 1 h »."""
    conf = _lire(CONF, {})
    if conf.get("_point2112c"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] == "⚡ 3-10 min · 3 min" and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    base = {"src_alerte": False, "src_radar": True, "src_nouv": True, "src_precoce": False, "src_escalier": False, "note_min": 0,
            "frais_min": 3, "vol_mc_max": 1, "securite": False, "garde_fou": True, "antirug_actif": False, "esc_actif": False,
            "moitie_x": 0, "mise": 0.1, "max": 5}
    for nom, filtre, rev in LOT_2112C:
        _, err = action("creer", {"nom": nom, "regl": dict(base, **filtre, **rev)}, c)
        if err and "existe déjà" not in err:
            print(f"labo point : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_point2112c"] = True
    _ecrire(CONF, conf)

R15 = {"tout_x": 1.5, "stop": 20, "duree_max": 5}
R3H = {"tout_x": 3, "stop": 10, "duree_max": 60}
LOT_2112D = [   # demande de Laurent du 21/12 : beaucoup de stratégies d'un coup, une idée de sélection par stratégie
    ("⚡ Élan +10 % 5 min", {"m5p_min": 10, "frais_min": 30}, R15),
    ("⚡ Élan +25 % 5 min", {"m5p_min": 25, "frais_min": 30}, R15),
    ("⚡ Élan +10 % · ×3 1 h", {"m5p_min": 10, "frais_min": 30}, R3H),
    ("⚡ Élan +10 % · volume sain", {"m5p_min": 10, "vol_mc_max": 1, "frais_min": 30}, R15),
    ("🛒 Acheteurs ≥ 60 %", {"achats_min": 60}, R15),
    ("🛒 Acheteurs ≥ 70 %", {"achats_min": 70}, R15),
    ("🛒 Acheteurs ≥ 60 % · élan +10 %", {"achats_min": 60, "m5p_min": 10, "frais_min": 30}, R15),
    ("🌐 Avec réseaux sociaux", {"reseaux": True}, R15),
    ("🌐 Réseaux · acheteurs ≥ 60 %", {"reseaux": True, "achats_min": 60}, R15),
    ("⭐ Note ≥ 50", {"note_min": 50}, R15),
    ("⭐ Note ≥ 70", {"note_min": 70}, R15),
    ("💰 Valeur 30-60 k$", {"mc_min": 30000, "mc_max": 60000}, R15),
    ("💰 Valeur > 60 k$", {"mc_min": 60000}, R15),
    ("💧 Caisse ≥ 30 k$", {"liq_min": 30000}, R15),
    ("⏳ Âge 10-30 min", {"age_min": 10, "age_max": 30, "frais_min": 30}, R15),
    ("⏳ Âge 30 min - 2 h", {"age_min": 30, "age_max": 120, "frais_min": 120}, R15),
    ("🔔 Vraies alertes · ×1,5 5 min", {"src_alerte": True, "src_radar": False, "src_nouv": False}, R15),
    ("⏩ Entrées plus tôt · ×1,5 5 min", {"src_precoce": True, "src_radar": False, "src_nouv": False}, R15),
    ("🪜 Escaliers · ×1,3 30 min", {"src_escalier": True, "src_radar": False, "src_nouv": False}, {"tout_x": 1.3, "stop": 20, "duree_max": 30}),
    ("🎯 Combo acheteurs + élan + volume sain · ×3 1 h", {"achats_min": 60, "m5p_min": 10, "vol_mc_max": 1, "frais_min": 30}, R3H),
    ("🛡 Rugcheck · volume sain", {"securite": True, "vol_mc_max": 1}, R15),
    ("📉 Rebond après −15 % en 5 min", {"m5p_max": 15, "frais_min": 30}, {"tout_x": 1.3, "stop": 20, "duree_max": 15}),
    ("📉 Rebond après −30 % en 5 min", {"m5p_max": 30, "frais_min": 30}, {"tout_x": 1.3, "stop": 20, "duree_max": 15}),
    ("🐢 ×1,3 sans stop 15 min", {}, {"tout_x": 1.3, "stop": 95, "duree_max": 15}),
]

def lot_2112d(c):
    """Une seule fois (demande de Laurent du 21/12 après-midi) : 24 stratégies de test d'un coup, une piste de sélection chacune."""
    conf = _lire(CONF, {})
    if conf.get("_lot2112d"):
        return
    base = {"src_alerte": False, "src_radar": True, "src_nouv": True, "src_precoce": False, "src_escalier": False, "note_min": 0,
            "frais_min": 3, "securite": False, "garde_fou": True, "antirug_actif": False, "esc_actif": False, "esc_propre": False,
            "moitie_x": 0, "mise": 0.1, "max": 5}
    for nom, filtre, rev in LOT_2112D:
        _, err = action("creer", {"nom": nom, "regl": dict(base, **filtre, **rev)}, c)
        if err and "existe déjà" not in err:
            print(f"labo lot : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_lot2112d"] = True
    _ecrire(CONF, conf)

ELARGIS_2112 = ("🛒 Acheteurs ≥ 60 %", "🛒 Acheteurs ≥ 70 %", "🌐 Avec réseaux sociaux", "🌐 Réseaux · acheteurs ≥ 60 %", "💰 Valeur > 60 k$",
                "💧 Caisse ≥ 30 k$", "🔔 Vraies alertes · ×1,5 5 min", "⏩ Entrées plus tôt · ×1,5 5 min", "🛡 Rugcheck · volume sain",
                "💎 Zone 15-35k", "💎 Zone 15-35k · laisse courir", "💎 Zone 15-35k · stop serré")

def elargir_2112(c):
    """Une seule fois (21/12 soir) : ces stratégies n'achetaient rien car elles ne prenaient que les tokens repérés il y a moins de 3 min.
    On leur laisse 30 min : le token peut remplir leur condition (acheteurs, taille, réseaux…) un peu plus tard."""
    conf = _lire(CONF, {})
    if conf.get("_elargi2112"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in ELARGIS_2112:
            action("modifier", {"id": s["id"], "regl": {"frais_min": 30}}, c)
    conf = _lire(CONF, {})
    conf["_elargi2112"] = True
    _ecrire(CONF, conf)

RETIRES_2112E = ("💎 Zone 15-35k", "💎 Zone 15-35k · laisse courir", "💎 Zone 15-35k · stop serré", "🪜 Escaliers propres",
                 "🧮 Tous âges · volume sain", "🧮 3-10 min · volume sain", "🧮 3-10 min · volume sain · 5 min", "💰 Valeur 30-60 k$",
                 "🆕 Nouvelle source · laisse courir", "🐢 ×1,3 sans stop 15 min", "⭐ Note ≥ 50")
COPIES_2112E = (   # (stratégie d'origine, nom de la copie « 🧾 vraies transactions »), 40 caractères au plus
    ("🛡 Rugcheck · volume sain", "🧾 Rugcheck · volume sain"),
    ("⏳ Âge 30 min - 2 h", "🧾 Âge 30 min - 2 h"),
    ("🧮 Tous âges · volume sain · ×3 1 h", "🧾 Tous âges · volume sain · ×3 1 h"),
    ("🧮 3-10 min · volume sain · ×3 1 h", "🧾 3-10 min · volume sain · ×3 1 h"),
    ("⏳ Âge 10-30 min", "🧾 Âge 10-30 min"),
    ("🛒 Acheteurs ≥ 70 %", "🧾 Acheteurs ≥ 70 %"),
    ("🎯 Combo acheteurs + élan + volume sain ·", "🧾 Combo acheteurs + élan · ×3 1 h"),
    ("💰 Valeur > 60 k$", "🧾 Valeur > 60 k$"),
    ("⚡ Élan +10 % · volume sain", "🧾 Élan +10 % · volume sain"),
    ("⚡ Élan +25 % 5 min", "🧾 Élan +25 % 5 min"),
    ("⚡ Élan +10 % 5 min", "🧾 Élan +10 % 5 min"),
    ("⚡ Élan +10 % · ×3 1 h", "🧾 Élan +10 % · ×3 1 h"),
    ("⭐ Note ≥ 70", "🧾 Note ≥ 70"),
)

def point_2112e(c):
    """Une seule fois (point du 21/12 20h47) : 5 rugs ont fait presque toutes les pertes du soir. Signe commun : des milliers de
    transactions de moins de 5 $ (activité fabriquée). On retire 7 perdantes (≥ 20 achats) et 4 qui n'achètent rien depuis plus d'un jour,
    et on crée une copie « 🧾 vraies transactions » (≥ 5 $ en moyenne) des 13 meilleures pistes, à côté de l'original pour comparer."""
    conf = _lire(CONF, {})
    if conf.get("_point2112e"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2112E and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    conf = _lire(CONF, {})
    par_nom = {s["nom"]: s for s in conf.get("strats") or []}
    for nom, copie in COPIES_2112E:
        s = par_nom.get(nom)
        if not s:
            continue
        _, err = action("creer", {"nom": copie, "regl": dict(s["regl"], tx_usd_min=5)}, c)
        if err and "existe déjà" not in err:
            print(f"labo point : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_point2112e"] = True
    _ecrire(CONF, conf)

RETIRES_2212A = ("⚡ Élan +10 % 5 min", "⚡ Élan +10 % · volume sain", "⭐ Note ≥ 70", "🧮 Tous âges · volume sain · ×3 1 h",
                 "⚡ Élan +10 % · ×3 1 h", "🧮 3-10 min · volume sain · ×3 1 h", "💰 Valeur > 60 k$", "🧾 Tous âges · volume sain · ×3 1 h",
                 "🧾 Élan +10 % · ×3 1 h", "📉 Rebond après −15 % en 5 min", "🪜 Escaliers · ×1,3 30 min", "⚡ Élan +25 % 5 min",
                 "⏳ Âge 10-30 min", "🧾 Note ≥ 70", "🧾 Élan +10 % 5 min", "🧮 Hors pump.fun · volume sain", "🆕 Nouvelle source 3-10 min")
LOT_2212A = [   # point du 22/12 2h47 : seuls les tokens repérés déjà âgés (≥ 9 min) gagnent (+7,8 %/achat, 2 % de rugs)
    ("🕰 Repéré âgé · ×1,5 5 min", {}, {"tout_x": 1.5, "stop": 20, "duree_max": 5}),
    ("🕰 Repéré âgé · vraies tx", {"tx_usd_min": 5}, {"tout_x": 1.5, "stop": 20, "duree_max": 5}),
    ("🕰 Repéré âgé · ×1,3 15 min", {}, {"tout_x": 1.3, "stop": 20, "duree_max": 15}),
    ("🕰 Repéré âgé · ×2 15 min", {}, {"tout_x": 2, "stop": 20, "duree_max": 15}),
    ("🕰 Repéré âgé · caisse ≥ 15 k$", {"liq_min": 15000}, {"tout_x": 1.5, "stop": 20, "duree_max": 5}),
]

def point_2212a(c):
    """Une seule fois (point du 22/12 2h47) : nuit à −13 %/achat sur 1 042 achats, presque tout vient des tokens repérés à leur naissance
    (sortie de pump.fun). 17 perdantes retirées (≥ 20 achats, solde < 0,7), 5 stratégies « 🕰 repéré déjà âgé » (≥ 9 min)."""
    conf = _lire(CONF, {})
    if conf.get("_point2212a"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2212A and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    base = {"src_alerte": False, "src_radar": True, "src_nouv": True, "src_precoce": False, "src_escalier": False, "note_min": 0,
            "frais_min": 3, "securite": False, "garde_fou": True, "antirug_actif": False, "esc_actif": False, "esc_propre": False,
            "moitie_x": 0, "mise": 0.1, "max": 5, "age_vu_min": 9}
    for nom, filtre, rev in LOT_2212A:
        _, err = action("creer", {"nom": nom, "regl": dict(base, **filtre, **rev)}, c)
        if err and "existe déjà" not in err:
            print(f"labo point : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_point2212a"] = True
    _ecrire(CONF, conf)

COPIES_2212B = (   # (stratégie d'origine, copie « 🌙 pas le soir » : achats seulement de 3h à 18h, heure de Paris)
    ("🛒 Acheteurs ≥ 60 % · élan +10 %", "🌙 Acheteurs ≥ 60 % · élan · journée"),
    ("🛒 Acheteurs ≥ 70 %", "🌙 Acheteurs ≥ 70 % · journée"),
    ("🕰 Repéré âgé · ×2 15 min", "🌙 Repéré âgé · ×2 15 min · journée"),
    ("🧾 Élan +10 % · volume sain", "🌙 Élan +10 % · vraies tx · journée"),
    ("🧾 Âge 10-30 min", "🌙 Âge 10-30 min · vraies tx · journée"),
    ("🛡 Rugcheck · volume sain", "🌙 Rugcheck · volume sain · journée"),
)

def point_2212b(c):
    """Une seule fois (point du 22/12 8h47) : les effondrements arrivent entre 18h et 3h (≈ 190 sur 1 350 achats), presque jamais
    entre 3h et 15h (1). Copies « 🌙 journée » (achats de 3h à 18h) de 6 pistes ; ⏳ Âge 30 min - 2 h retirée (35 achats, 0,72)."""
    conf = _lire(CONF, {})
    if conf.get("_point2212b"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] == "⏳ Âge 30 min - 2 h" and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    conf = _lire(CONF, {})
    par_nom = {s["nom"]: s for s in conf.get("strats") or []}
    for nom, copie in COPIES_2212B:
        s = par_nom.get(nom)
        if not s:
            continue
        _, err = action("creer", {"nom": copie, "regl": dict(s["regl"], h_debut=3, h_fin=18)}, c)
        if err and "existe déjà" not in err:
            print(f"labo point : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_point2212b"] = True
    _ecrire(CONF, conf)

RETIRES_2212C = ("📉 Rebond après −30 % en 5 min", "🧾 3-10 min · volume sain · ×3 1 h", "🎯 Combo acheteurs + élan + volume sain ·",
                 "🛒 Acheteurs ≥ 60 %", "🧾 Combo acheteurs + élan · ×3 1 h")
LOT_2212C = [   # point du 22/12 14h47 : on croise les 2 pistes qui tiennent (🕰 repéré âgé, 🛒 acheteurs + élan) avec 🧾 et 🌙
    ("🕰 Repéré âgé · vraies tx · journée", "", {"age_vu_min": 9, "tx_usd_min": 5, "h_debut": 3, "h_fin": 18}),
    ("🕰 Repéré âgé · vraies tx · ×2 15 min", "", {"age_vu_min": 9, "tx_usd_min": 5, "tout_x": 2, "duree_max": 15}),
    ("🕰 Repéré âgé · acheteurs ≥ 60 %", "", {"age_vu_min": 9, "achats_min": 60}),
    ("🛒 Acheteurs ≥ 60 % · élan · vraies tx", "🛒 Acheteurs ≥ 60 % · élan +10 %", {"tx_usd_min": 5}),
]

def point_2212c(c):
    """Une seule fois (point du 22/12 14h47) : 5 perdantes retirées, 4 croisements des pistes qui tiennent."""
    conf = _lire(CONF, {})
    if conf.get("_point2212c"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2212C and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    conf = _lire(CONF, {})
    par_nom = {s["nom"]: s for s in conf.get("strats") or []}
    base = {"src_alerte": False, "src_radar": True, "src_nouv": True, "src_precoce": False, "src_escalier": False, "note_min": 0,
            "frais_min": 3, "securite": False, "garde_fou": True, "antirug_actif": False, "esc_actif": False, "esc_propre": False,
            "moitie_x": 0, "mise": 0.1, "max": 5, "tout_x": 1.5, "stop": 20, "duree_max": 5}
    for nom, origine, regl in LOT_2212C:
        dep = dict(par_nom[origine]["regl"]) if origine and origine in par_nom else dict(base)
        _, err = action("creer", {"nom": nom, "regl": dict(dep, **regl)}, c)
        if err and "existe déjà" not in err:
            print(f"labo point : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_point2212c"] = True
    _ecrire(CONF, conf)

RETIRES_2212D = ("🧾 Élan +25 % 5 min", "🧾 Élan +10 % · volume sain", "🛡 Rugcheck · volume sain", "🧾 Rugcheck · volume sain",
                 "🛒 Acheteurs ≥ 60 % · élan +10 %", "🛒 Acheteurs ≥ 60 % · élan · vraies tx", "🌙 Élan +10 % · vraies tx · journée",
                 "🌙 Rugcheck · volume sain · journée", "🧾 Âge 10-30 min", "🧾 Âge 30 min - 2 h", "🔔 Vraies alertes · ×1,5 5 min",
                 "💧 Caisse ≥ 30 k$", "🧾 Valeur > 60 k$")
LOT_2212D = [   # point du 22/12 20h47 : 1 904 achats — repéré ≥ 9 min + vraies tx = +8,1 %/achat, 0 rug ; on construit autour
    ("🕰 Vraies tx · repéré ≥ 15 min", {"age_vu_min": 15}),
    ("🕰 Vraies tx · acheteurs ≥ 70 %", {"achats_min": 70}),
    ("🕰 Vraies tx · ×1,3 15 min", {"tout_x": 1.3, "duree_max": 15}),
    ("🕰 Vraies tx · stop −10 %", {"stop": 10}),
    ("🕰 Vraies tx · ×1,5 10 min", {"duree_max": 10}),
    ("🕰 Vraies tx · 10 à la fois", {"max": 10}),
    ("🕰 Vraies tx · transactions ≥ 15 $", {"tx_usd_min": 15}),
]

def point_2212d(c):
    """Une seule fois (point du 22/12 20h47) : 13 perdantes retirées (≥ 20 achats, solde < 1), 7 variantes de 🕰 Repéré âgé · vraies tx."""
    conf = _lire(CONF, {})
    if conf.get("_point2212d"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2212D and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    conf = _lire(CONF, {})
    ref = next((s for s in conf.get("strats") or [] if s["nom"] == "🕰 Repéré âgé · vraies tx"), None)
    if ref:
        for nom, regl in LOT_2212D:
            _, err = action("creer", {"nom": nom, "regl": dict(ref["regl"], **regl)}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
    conf = _lire(CONF, {})
    conf["_point2212d"] = True
    _ecrire(CONF, conf)

RETIRES_2312A = ("🕰 Repéré âgé · ×2 15 min", "🌐 Avec réseaux sociaux")
LOT_2312A = [   # point du 23/12 2h47 : les 🕰 évitent les rugs mais 74 % de leurs tokens ne bougent pas (revendus ×1,02, frais = perte)
    ("🕰 Vraies tx · élan +10 %", {"m5p_min": 10, "frais_min": 30}),
    ("🕰 Vraies tx · élan +5 %", {"m5p_min": 5, "frais_min": 30}),
    ("🕰 Vraies tx · ×1,2 5 min", {"tout_x": 1.2}),
]

def point_2312a(c):
    """Une seule fois (point du 23/12 2h47) : 2 perdantes retirées (≥ 27 achats, solde < 0,92), 3 variantes 🕰 qui visent les tokens qui bougent."""
    conf = _lire(CONF, {})
    if conf.get("_point2312a"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2312A and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    conf = _lire(CONF, {})
    ref = next((s for s in conf.get("strats") or [] if s["nom"] == "🕰 Repéré âgé · vraies tx"), None)
    if ref:
        for nom, regl in LOT_2312A:
            _, err = action("creer", {"nom": nom, "regl": dict(ref["regl"], **regl)}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
    conf = _lire(CONF, {})
    conf["_point2312a"] = True
    _ecrire(CONF, conf)

RETIRES_2312B = ("🕰 Repéré âgé · ×1,5 5 min", "🕰 Repéré âgé · ×1,3 15 min", "🕰 Repéré âgé · vraies tx · ×2 15 min",
                 "🕰 Repéré âgé · vraies tx", "🌙 Repéré âgé · ×2 15 min · journée", "🌙 Âge 10-30 min · vraies tx · journée",
                 "🌙 Acheteurs ≥ 60 % · élan · journée")
LOT_2312B = [   # point du 23/12 8h47 : 🕰 cassé hors échantillon (−18 %/achat depuis 21h) ; seules les « acheteurs ≥ 70 % » tiennent 2 jours
    ("🛒 Acheteurs ≥ 80 %", {"achats_min": 80}),
    ("🛒 Acheteurs ≥ 70 % · valeur ≥ 100 k$", {"mc_min": 100000}),
    ("🛒 Acheteurs ≥ 70 % · ×1,3 5 min", {"tout_x": 1.3}),
    ("🛒 Acheteurs ≥ 70 % · stop −10 %", {"stop": 10}),
    ("🛒 Acheteurs ≥ 70 % · repéré ≥ 1 h", {"age_vu_min": 60}),
]

def point_2312b(c):
    """Une seule fois (point du 23/12 8h47) : 7 perdantes retirées (≥ 22 achats, solde < 0,87), 5 variantes de 🛒 Acheteurs ≥ 70 %."""
    conf = _lire(CONF, {})
    if conf.get("_point2312b"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2312B and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    conf = _lire(CONF, {})
    ref = next((s for s in conf.get("strats") or [] if s["nom"] == "🛒 Acheteurs ≥ 70 %"), None)
    if ref:
        for nom, regl in LOT_2312B:
            _, err = action("creer", {"nom": nom, "regl": dict(ref["regl"], **regl)}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
    conf = _lire(CONF, {})
    conf["_point2312b"] = True
    _ecrire(CONF, conf)

RETIRES_2312C = ("🕰 Vraies tx · ×1,3 15 min", "🕰 Vraies tx · 10 à la fois", "🕰 Vraies tx · transactions ≥ 15 $",
                 "🕰 Vraies tx · stop −10 %", "🕰 Vraies tx · ×1,5 10 min")
MERES_2312C = [("🕰 Repéré âgé · ×1,5 5 min", {"liq_min": 0}), ("🕰 Repéré âgé · vraies tx", {"liq_min": 0, "tx_usd_min": 5})]
SAUVES_2312C = ["🧾 Acheteurs ≥ 70 %", "🛒 Acheteurs ≥ 70 %", "🕰 Repéré âgé · caisse ≥ 15 k$", "🕰 Repéré âgé · vraies tx", "🕰 Repéré âgé · ×1,5 5 min"]
ALERTES_2312C = [   # le message épinglé : 35 % des vraies alertes touchent ×2, 9 % ×5 (SOLC, SOLG ×21) ; revendre à ×1,5-×2 les rate
    ("🚀 Alertes · laisse courir", {"tout_x": 0, "stop": 20}),
    ("🚀 Alertes · moitié ×1,5 · laisse courir", {"moitie_x": 1.5, "tout_x": 0, "stop": 20}),
    ("🚀 Alertes · laisse courir · 🔒 ×1,3", {"tout_x": 0, "stop": 20, "x1": 1.3}),
    ("🚀 Alertes · laisse courir · stop −30 %", {"tout_x": 0, "stop": 30}),
    ("🚀 Alertes < 100 k$ · laisse courir", {"tout_x": 0, "stop": 20, "mc_max": 100000}),
]
DIFF_2312C = [   # remplacent les 🕰 Vraies tx perdantes : grosses transactions / gros tokens, positifs par token sur les 2 périodes
    ("💎 Grosses transactions ≥ 100 $", {"tx_usd_min": 100}),
    ("💎 Grosses transactions ≥ 200 $", {"tx_usd_min": 200}),
    ("💎 Valeur ≥ 100 k$ · tx ≥ 50 $", {"mc_min": 100000, "tx_usd_min": 50}),
    ("💎 Valeur ≥ 100 k$ · ×1,3 15 min", {"mc_min": 100000, "tout_x": 1.3, "duree_max": 15}),
    ("💎 Grosses tx ≥ 100 $ · laisse courir 🔒", {"tx_usd_min": 100, "tout_x": 0, "duree_max": 0, "x1": 1.3}),
    ("🚀 Acheteurs ≥ 70 % · laisse courir 🔒", {"achats_min": 70, "tout_x": 0, "duree_max": 0, "x1": 1.3}),
]

def point_2312c(c):
    """Une seule fois (demande de Laurent du 23/12 : garder les gagnantes, tester autre chose pour les perdantes, les gros gains du message épinglé)."""
    conf = _lire(CONF, {})
    if conf.get("_point2312c"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2312C and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    par_nom = lambda: {s["nom"]: s for s in _lire(CONF, {}).get("strats") or []}
    n = par_nom()
    ref_c, ref_a = n.get("🕰 Repéré âgé · caisse ≥ 15 k$"), n.get("🛒 Acheteurs ≥ 70 %")
    lots = []
    if ref_c:
        lots += [(nom, dict(ref_c["regl"], **r), None) for nom, r in MERES_2312C]
    if ref_a:
        base_al = dict(ref_a["regl"], src_alerte=True, src_radar=False, src_nouv=False, src_precoce=False, achats_min=0, frais_min=180,
                       garde_fou=False, securite=False, antirug_actif=False, duree_max=0)
        lots += [(nom, dict(base_al, **r), None) for nom, r in ALERTES_2312C]
        lots += [(nom, dict(ref_a["regl"], achats_min=0, **r) if "achats_min" not in r else dict(ref_a["regl"], **r), None) for nom, r in DIFF_2312C]
    for nom, regl, _ in lots:
        _, err = action("creer", {"nom": nom, "regl": regl}, c)
        if err and "existe déjà" not in err:
            print(f"labo point : {nom} : {err}")
            return
    n = par_nom()
    for mere in SAUVES_2312C:
        if mere in n:
            nom = nom_propre("💾 " + mere)
            _, err = action("creer", {"nom": nom, "regl": n[mere]["regl"]}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
            conf = _lire(CONF, {})
            for s in conf["strats"]:
                if s["nom"] == nom:
                    s["frein"] = {"mere": n[mere]["id"]}
            _ecrire(CONF, conf)
    conf = _lire(CONF, {})
    conf["_point2312c"] = True
    _ecrire(CONF, conf)

def epingles(journal, now, c):
    """📌 Les tokens du message épinglé « Pépites en cours » : vraies alertes publiées, encore suivies, sans rug ni chute."""
    return [j for j in journal or [] if j.get("publie") and j.get("p0") and now - j["t0"] <= c["sortie_jours"] * 86400
            and not any(x.get("genre") in ("rug", "chute") for x in j.get("sorties") or [])]

def guetter_epingles(journal, now, c, d, marches):
    """📌 Relève le prix de chaque token épinglé (historique de 30 min) et renvoie ceux qui sont encore vivants."""
    js = list({j["addr"]: j for j in reversed(epingles(journal, now, c))}.values())   # un token alerté 2 fois (TOT puis LANCE) = une seule ligne
    H = d.setdefault("ep_hist", {})
    for a in list(H):
        if a not in {j["addr"] for j in js}:
            H.pop(a)
    if not js:
        return []
    try:
        res = marches({j["addr"] for j in js})
    except Exception:
        res = None
    out = []
    for j in js:
        px, liq = (res or {}).get(j["addr"]) or (0.0, 0)
        if not px:
            continue
        H[j["addr"]] = [x for x in H.get(j["addr"], []) if now - x[0] <= 1800] + [[round(now), px]]
        if px / j["p0"] <= 1 - c["sortie_chute"] / 100 or (j.get("liq0") and liq < j["liq0"] * (1 - c["sortie_rug"] / 100)):
            continue
        out.append({"addr": j["addr"], "symbol": j["symbol"], "price": px, "liq": liq, "note": j.get("note") or 0, "url": j.get("url"),
                    "tag": j.get("tag"), "src_ep": True, "mc": (j.get("mc0") or 0) * px / j["p0"], "hist": H[j["addr"]]})
    return out

RETIRES_2312G = ("🚀 Alertes · laisse courir", "🚀 Alertes · laisse courir · stop −30 %", "🚀 Alertes · laisse courir · 🔒 ×1,3",
                 "🚀 Alertes · moitié ×1,5 · laisse courir", "🕰 Vraies tx · repéré ≥ 15 min", "🕰 Repéré âgé · vraies tx · journée",
                 "🕰 Vraies tx · ×1,2 5 min", "📌 Épinglés +15 %/5 min · ×2", "📌 Épinglés +15 %/5 min · 15 min/court")
LOT_2312G = [   # point du 23/12 20h47 : 💎 grosses transactions en tête (≥ 100 $ : 1,154) → copies qui changent UNE chose
    ("💎 Tx ≥ 100 $ · ×1,3 5 min", "💎 Grosses transactions ≥ 100 $", {"tout_x": 1.3}),
    ("💎 Tx ≥ 100 $ · acheteurs ≥ 60 %", "💎 Grosses transactions ≥ 100 $", {"achats_min": 60}),
    ("💎 Tx ≥ 100 $ · stop −10 %", "💎 Grosses transactions ≥ 100 $", {"stop": 10}),
    ("💎 Tx ≥ 100 $ · ×1,5 10 min", "💎 Grosses transactions ≥ 100 $", {"duree_max": 10}),
    ("💎 Tx ≥ 150 $", "💎 Grosses transactions ≥ 100 $", {"tx_usd_min": 150}),
    ("📌 Épinglés +10 %/3 min · ×1,3 10 min", "📌 Épinglés +10 %/3 min · laisse courir", {"tout_x": 1.3, "duree_max": 10, "x1": 0}),
]
SAUVES_2312G = ("💎 Grosses transactions ≥ 100 $", "💎 Grosses transactions ≥ 200 $", "📌 Épinglés +10 %/3 min · laisse courir")

def point_2312g(c):
    """Une seule fois (point du 23/12 20h47) : retire 9 perdantes jamais gagnantes (≥ 18 achats), copies du 💎 ≥ 100 $, 3 sauvegardes 💾."""
    conf = _lire(CONF, {})
    if conf.get("_point2312g"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2312G and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    par_nom = lambda: {s["nom"]: s for s in _lire(CONF, {}).get("strats") or []}
    n = par_nom()
    for nom, ref, regl in LOT_2312G:
        if ref in n:
            _, err = action("creer", {"nom": nom, "regl": dict(n[ref]["regl"], **regl)}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
    n = par_nom()
    for mere in SAUVES_2312G:
        if mere in n:
            nom = nom_propre("💾 " + mere)
            _, err = action("creer", {"nom": nom, "regl": n[mere]["regl"]}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
            conf = _lire(CONF, {})
            for s in conf["strats"]:
                if s["nom"] == nom:
                    s["frein"] = {"mere": n[mere]["id"]}
            _ecrire(CONF, conf)
    conf = _lire(CONF, {})
    conf["_point2312g"] = True
    _ecrire(CONF, conf)

RETIRES_2412A = ("📌 Épinglés +40 %/15 min · laisse courir", "🚀 Alertes · 30 min ou laisse courir", "🚀 Alertes < 100 k$ · laisse courir",
                 "📌 Épinglés +10 %/3 min · ×1,3 10 min", "🚀 Acheteurs ≥ 70 % · laisse courir 🔒", "🕰 Vraies tx · élan +5 %",
                 "📌 Épinglés +15 %/5 min · laisse courir", "🌙 Acheteurs ≥ 70 % · journée")
LOT_2412A = [   # point du 24/12 2h47 : $/transaction ≥ 100 → +5,3 %/token sur 54 tokens, 0 rug, positif sur 2 périodes ; tous les rugs à < 30 $/tx
    ("🛒 Acheteurs ≥ 70 % · tx ≥ 50 $", "🛒 Acheteurs ≥ 70 %", {"tx_usd_min": 50}),
    ("🧾 Acheteurs ≥ 70 % · tx ≥ 50 $", "🧾 Acheteurs ≥ 70 %", {"tx_usd_min": 50}),
    ("💎 Tx ≥ 100 $ · 30 min ou laisse courir", "💎 Grosses transactions ≥ 100 $", {"tout_x": 0, "duree_max": 30, "x1": 1.3}),
    ("💎 Tx ≥ 75 $", "💎 Grosses transactions ≥ 100 $", {"tx_usd_min": 75}),
    ("💎 Tx ≥ 100 $ · sans garde-fou", "💎 Grosses transactions ≥ 100 $", {"garde_fou": False}),
    ("💎 Valeur ≥ 100 k$ · tx ≥ 50 $ · 10 min", "💎 Valeur ≥ 100 k$ · tx ≥ 50 $", {"duree_max": 10}),
]
SAUVES_2412A = ("💎 Transactions ≥ 50 $", "💎 Valeur ≥ 100 k$ · tx ≥ 50 $")

def point_2412a(c):
    """Une seule fois (point du 24/12 2h47) : 8 perdantes jamais gagnantes retirées, filtre « vraies grosses transactions » sur 🛒/🧾 et copies 💎."""
    conf = _lire(CONF, {})
    if conf.get("_point2412a"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2412A and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    par_nom = lambda: {s["nom"]: s for s in _lire(CONF, {}).get("strats") or []}
    n = par_nom()
    for nom, ref, regl in LOT_2412A:
        if ref in n:
            _, err = action("creer", {"nom": nom, "regl": dict(n[ref]["regl"], **regl)}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
    n = par_nom()
    for mere in SAUVES_2412A:
        if mere in n:
            nom = nom_propre("💾 " + mere)
            _, err = action("creer", {"nom": nom, "regl": n[mere]["regl"]}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
            conf = _lire(CONF, {})
            for s in conf["strats"]:
                if s["nom"] == nom:
                    s["frein"] = {"mere": n[mere]["id"]}
            _ecrire(CONF, conf)
    conf = _lire(CONF, {})
    conf["_point2412a"] = True
    _ecrire(CONF, conf)

RETIRES_2412B = ("💎 Tx ≥ 100 $ · sans garde-fou", "🕰 Vraies tx · élan +10 %", "🕰 Repéré âgé · acheteurs ≥ 60 %")
LOT_2412B = [   # point du 24/12 8h47 : « laisse courir 🔒 » sur les grosses transactions passe en tête (1,385 : LEAR +244 %, JUNE +260 %)
    ("💎 Tx ≥ 50 $ · laisse courir 🔒", "💎 Grosses tx ≥ 100 $ · laisse courir 🔒", {"tx_usd_min": 50}),
    ("💎 Tx ≥ 100 $ · 60 min ou laisse courir", "💎 Tx ≥ 100 $ · 30 min ou laisse courir", {"duree_max": 60}),
]
SAUVES_2412B = ("💎 Grosses tx ≥ 100 $ · laisse courir 🔒",)

def point_2412b(c):
    """Une seule fois (point du 24/12 8h47) : sans garde-fou = 20 rugs → retirée ; copies et 💾 du 💎 « laisse courir 🔒 »."""
    conf = _lire(CONF, {})
    if conf.get("_point2412b"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in RETIRES_2412B and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    par_nom = lambda: {s["nom"]: s for s in _lire(CONF, {}).get("strats") or []}
    n = par_nom()
    for nom, ref, regl in LOT_2412B:
        if ref in n:
            _, err = action("creer", {"nom": nom, "regl": dict(n[ref]["regl"], **regl)}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
    n = par_nom()
    for mere in SAUVES_2412B:
        if mere in n:
            nom = nom_propre("💾 " + mere)
            _, err = action("creer", {"nom": nom, "regl": n[mere]["regl"]}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
            conf = _lire(CONF, {})
            for s in conf["strats"]:
                if s["nom"] == nom:
                    s["frein"] = {"mere": n[mere]["id"]}
            _ecrire(CONF, conf)
    conf = _lire(CONF, {})
    conf["_point2412b"] = True
    _ecrire(CONF, conf)

def point_2412c(c):
    """Une seule fois : Laurent a dit oui le 24/12 (« mets le robot sur 💎 Transactions ≥ 50 $ ») → le robot suit cette stratégie,
    et il repart en SIMULATION (jamais en vrai argent ici : seulement si achat_reel est déjà décoché)."""
    conf = _lire(CONF, {})
    if conf.get("_point2412c"):
        return
    s = next((x for x in conf.get("strats") or [] if x["nom"] == "💎 Transactions ≥ 50 $"), None)
    if not s:
        return
    conf["robot"] = s["id"]
    conf["_point2412c"] = True
    _ecrire(CONF, conf)
    import reglages
    cfg = reglages.lire()
    if not cfg.get("achat_reel") and not cfg.get("achat_actif"):
        cfg["achat_actif"] = True
        reglages.enregistrer(cfg)

def point_2412d(c):
    """Une seule fois (analyse de JUNE demandée par Laurent le 24/12) : « laisse courir » avec un recul plus large."""
    conf = _lire(CONF, {})
    if conf.get("_point2412d"):
        return
    n = {s["nom"]: s for s in conf.get("strats") or []}
    ref = n.get("💎 Grosses tx ≥ 100 $ · laisse courir 🔒")
    if ref:
        for nom, r in (("💎 Tx ≥ 100 $ · laisse courir · recul 40 %", {"recul": 40}),):
            _, err = action("creer", {"nom": nom, "regl": dict(ref["regl"], **r)}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
    conf = _lire(CONF, {})
    conf["_point2412d"] = True
    _ecrire(CONF, conf)

LOT_2412E = [   # demande de Laurent du 24/12 : « pouvoir rentrer dès les 10 premières minutes ». 3 254 tokens repérés à ≤ 10 min :
    # $/tx ≥ 200 → 79 % font ×3, gain estimé +30 % sur les 2 moitiés ; $/tx < 20 → 85 % morts. Garde-fou LÉGER (pas de portefeuille > 50 %),
    # car le garde-fou complet refuse les tokens encore sur pump.fun ; sans aucun garde-fou = 20 pièges sur 75 (24/12 8h47).
    ("⏱ 10 min · tx ≥ 200 $", {"tx_usd_min": 200}),
    ("⏱ 10 min · tx ≥ 200 $ · laisse courir 🔒", {"tx_usd_min": 200, "tout_x": 0, "x1": 1.3, "duree_max": 30, "recul": 40}),
    ("⏱ 10 min · tx ≥ 150 $", {"tx_usd_min": 150}),
    ("⏱ 10 min · valeur ≥ 40 k$ · tx ≥ 50 $", {"tx_usd_min": 50, "mc_min": 40000}),
    ("⏱ 10 min · tx ≥ 200 $ · garde-fou total", {"tx_usd_min": 200, "pumpfun_seul": True}),
]

def point_2412e(c):
    """Une seule fois (24/12) : 5 stratégies ⏱ qui entrent dans les 10 premières minutes du token."""
    conf = _lire(CONF, {})
    if conf.get("_point2412e"):
        return
    base = dict(defauts(c), src_alerte=False, src_radar=True, src_nouv=True, src_precoce=False, src_escalier=False, src_epingle=False,
                frais_min=3, age_min=0, age_max=10, securite=False, antirug_actif=False, garde_fou=True, pumpfun_seul=False,
                note_min=0, tout_x=1.5, moitie_x=0, stop=20, duree_max=5, mise=0.1, max=5)
    for nom, r in LOT_2412E:
        _, err = action("creer", {"nom": nom, "regl": dict(base, **r)}, c)
        if err and "existe déjà" not in err:
            print(f"labo point : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_point2412e"] = True
    _ecrire(CONF, conf)

LOT_2412G = [   # point du 24/12 20h47 : par token, $/tx ≥ 100 = +1,8 % le soir (17-24h, 50 tokens) et +0,6 % la nuit, mais −14 % en journée (8-17h, 26 tokens) ;
    # les ⏱ (tokens de moins de 10 min) ont pris 6 pièges sur 28 (DONOR, 圣诞快乐…) → essais : pas en journée, pas trop jeune, 📌 + grosses transactions.
    ("💎 Tx ≥ 100 $ · soir et nuit", "💎 Grosses transactions ≥ 100 $", {"h_debut": 17, "h_fin": 8}),
    ("💎 Tx ≥ 100 $ · token ≥ 30 min", "💎 Grosses transactions ≥ 100 $", {"age_min": 30}),
    ("📌 +10 %/3 min · tx ≥ 100 $ · courir", "📌 Épinglés +10 %/3 min · laisse courir", {"tx_usd_min": 100}),
]

def point_2412g(c):
    """Une seule fois (point du 24/12 20h47) : ⏱ tx ≥ 150 $ et ⏱ valeur ≥ 40 k$ retirées (28 et 24 achats, jamais gagnantes, pièges des tokens
    de moins de 10 min) ; 3 essais différents à partir des 💎 et du meilleur 📌."""
    conf = _lire(CONF, {})
    if conf.get("_point2412g"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] in ("⏱ 10 min · tx ≥ 150 $", "⏱ 10 min · valeur ≥ 40 k$ · tx ≥ 50 $") and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    conf = _lire(CONF, {})
    noms = {s["nom"]: s for s in conf.get("strats") or []}
    for nom, mere, chg in LOT_2412G:
        if nom not in noms and mere in noms:
            action("creer", {"nom": nom, "regl": dict(noms[mere]["regl"], **chg)}, c)
    conf = _lire(CONF, {})
    conf["_point2412g"] = True
    _ecrire(CONF, conf)

RETIRES_2412H = ("📌 Épinglés +15 %/5 min · ×1,5", "📌 Épinglés +25 %/10 min · laisse courir", "⏱ 10 min · tx ≥ 200 $")
LOT_2412H = [   # point du 25/12 2h47 : nuit gagnante pour les 💎 « laisse courir » (SI +224 %, SANTAPEPE +68 %) → croisements des 2 meilleures
    ("💎 Tx ≥ 200 $ · 30 min ou laisse courir", "💎 Tx ≥ 100 $ · 30 min ou laisse courir", {"tx_usd_min": 200}),
    ("⏱ 10 min · garde-fou total · courir", "⏱ 10 min · tx ≥ 200 $ · garde-fou total", {"tout_x": 0, "x1": 1.3, "duree_max": 30}),
]

def point_2412h(c):
    """Une seule fois (point du 25/12 2h47) : 3 perdantes retirées (≥ 20 achats, plus haut < 1,05 : jamais gagnantes),
    2 croisements des gagnantes, 💾 de « 💎 Tx ≥ 100 $ · 30 min ou laisse courir » (1,312, meilleure du labo)."""
    conf = _lire(CONF, {})
    if conf.get("_point2412h"):
        return
    for st in list(conf.get("strats") or []):
        if st["nom"] in RETIRES_2412H and conf.get("robot") != st["id"]:
            action("supprimer", {"id": st["id"]}, c)
    conf = _lire(CONF, {})
    n = {st["nom"]: st for st in conf.get("strats") or []}
    for nom, mere, chg in LOT_2412H:
        if nom not in n and mere in n:
            action("creer", {"nom": nom, "regl": dict(n[mere]["regl"], **chg)}, c)
    mere = "💎 Tx ≥ 100 $ · 30 min ou laisse courir"
    if mere in n:
        nom = nom_propre("💾 " + mere)
        _, err = action("creer", {"nom": nom, "regl": n[mere]["regl"]}, c)
        conf = _lire(CONF, {})
        for st in conf["strats"]:
            if st["nom"] == nom:
                st["frein"] = {"mere": n[mere]["id"]}
        _ecrire(CONF, conf)
    conf = _lire(CONF, {})
    conf["_point2412h"] = True
    _ecrire(CONF, conf)

RETIRES_2512A = ("📌 +10 %/3 min · tx ≥ 100 $ · courir", "⏱ 10 min · tx ≥ 200 $ · laisse courir 🔒")
LOT_2512A = [   # point du 25/12 8h47 : les 2 meilleures sont les 💎 « laisse courir » (1,352 et 1,341) → une seule chose changée sur chacune
    ("💎 Tx ≥ 100 $ · 30 min · recul 30 %", "💎 Tx ≥ 100 $ · 30 min ou laisse courir", {"recul": 30}),
    ("💎 Tx ≥ 200 $ · laisse courir 🔒", "💎 Grosses tx ≥ 100 $ · laisse courir 🔒", {"tx_usd_min": 200}),
]

def point_2512a(c):
    """Une seule fois (point du 25/12 8h47) : 2 perdantes retirées (plus haut < 1,05, ≥ 20 achats), 2 copies des meilleures."""
    conf = _lire(CONF, {})
    if conf.get("_point2512a"):
        return
    for st in list(conf.get("strats") or []):
        if st["nom"] in RETIRES_2512A and conf.get("robot") != st["id"]:
            action("supprimer", {"id": st["id"]}, c)
    conf = _lire(CONF, {})
    n = {st["nom"]: st for st in conf.get("strats") or []}
    for nom, mere, chg in LOT_2512A:
        if nom not in n and mere in n:
            action("creer", {"nom": nom, "regl": dict(n[mere]["regl"], **chg)}, c)
    conf = _lire(CONF, {})
    conf["_point2512a"] = True
    _ecrire(CONF, conf)

def point_2512b(c):
    """Une seule fois : date de départ du robot 1 sur sa stratégie actuelle (24/12 9h40, oui de Laurent)."""
    conf = _lire(CONF, {})
    if conf.get("_point2512b"):
        return
    if conf.get("robot") and not conf.get("robot_t"):
        conf["robot_t"] = datetime(2026, 12, 24, 9, 40, tzinfo=PARIS).timestamp()
    conf["_point2512b"] = True
    _ecrire(CONF, conf)

def point_2512c(c):
    """Une seule fois : Laurent a dit oui le 25/12 → robot 2 sur « 💎 Tx ≥ 100 $ · 30 min ou laisse courir »,
    robot 3 sur « 💎 Grosses tx ≥ 100 $ · laisse courir 🔒 », tous deux en simulation, à partir de maintenant (remise à zéro)."""
    conf = _lire(CONF, {})
    if conf.get("_point2512c"):
        return
    n = {x["nom"]: x for x in conf.get("strats") or []}
    for k, nom in ((2, "💎 Tx ≥ 100 $ · 30 min ou laisse courir"), (3, "💎 Grosses tx ≥ 100 $ · laisse courir 🔒")):
        if nom in n:
            conf[f"robot{k}"], conf[f"robot{k}_t"] = n[nom]["id"], time.time()
            try:
                with open(os.path.join(reglages.DIR, "achats", "demandes", f"remise{k}_demande"), "w") as fh:
                    fh.write(f"{time.time()} point_2512c")
            except OSError as e:
                print(f"labo point : robot {k} : {e}")
    conf["_point2512c"] = True
    _ecrire(CONF, conf)

TESTS_COULEURS = [   # demande de Laurent du 25/12 : « fais-moi des tests que je vois si ça marche » (bandes de couleur Telegram)
    "🟡🟡🟡 <b>TÔT</b> — nouveau token qui démarre\n💎 <b>EXEMPLE</b>\n<i>🧪 Message de test des couleurs, pas une vraie alerte.</i>",
    "🟢🟢🟢 <b>LANCÉ</b> — token jeune qui décolle déjà\n💎 <b>EXEMPLE</b>\n<i>🧪 Test des couleurs.</i>",
    "🔵🔵🔵 <b>RÉVEIL</b> — vieux token qui repart d'un coup\n💎 <b>EXEMPLE</b>\n<i>🧪 Test des couleurs.</i>",
    "🟩🟩 <b>×2 ATTEINT — EXEMPLE</b>\nIl vaut ×2 le prix de l'alerte. 🎉\n<i>🧪 Test des couleurs.</i>",
    "🟧🟧 <b>ÇA RETOMBE — EXEMPLE</b>\n<i>🧪 Test des couleurs.</i>",
    "🟥🟥 <b>RUG — EXEMPLE</b>\n<i>🧪 Test des couleurs.</i>",
    "🛒 🤖 <b>ROBOT · simulation</b> · <b>ACHAT</b>\n💎 <b>EXEMPLE</b>\n<i>🧪 Test des couleurs.</i>",
    "🟩 🤖 <b>ROBOT · simulation</b> · <b>VENTE</b>\n💎 <b>EXEMPLE</b> — tout à ×1,5\n<i>🧪 Test des couleurs.</i>",
    "🟥 🤖 <b>ROBOT · simulation</b> · <b>VENTE</b>\n💎 <b>EXEMPLE</b> — tout à ×0,8 (stop)\n<i>🧪 Test des couleurs.</i>",
    "⏭ 🤖 <b>ROBOT · simulation</b> · <b>EXEMPLE</b> pas acheté : trop tard.\n<i>🧪 Test des couleurs.</i>",
    "⚠️ Vente de EXEMPLE ratée.\n<i>🧪 Test des couleurs.</i>",
    "🔬 <b>ANALYSE — EXEMPLE</b>\n<i>🧪 Test des couleurs. Fin des tests.</i>",
]

def point_2512d(c):
    """Une seule fois : messages de test des bandes de couleur dans le groupe Telegram (Laurent l'a demandé le 25/12)."""
    conf = _lire(CONF, {})
    if conf.get("_point2512d"):
        return
    conf["_point2512d"] = True   # marqué AVANT l'envoi : jamais deux fois, même si un envoi échoue
    _ecrire(CONF, conf)
    try:
        import bot
        if not (bot.TOKEN and bot.CHAT):
            return
        for m in TESTS_COULEURS:
            try:
                bot.send(m)
            except Exception as e:
                print(f"test couleurs : {type(e).__name__}")
            time.sleep(1.2)
    except Exception as e:
        print(f"test couleurs : {type(e).__name__}")

def point_2512e(c):
    """Une seule fois : 2e série de tests, avec le vrai fond de couleur (choix D de Laurent, 25/12)."""
    conf = _lire(CONF, {})
    if conf.get("_point2512e"):
        return
    conf["_point2512e"] = True
    _ecrire(CONF, conf)
    try:
        import bot
        if bot.TOKEN and bot.CHAT:
            for m in TESTS_COULEURS:
                try:
                    bot.send(m.replace("Test des couleurs", "Test du fond de couleur").replace("Message de test des couleurs", "Test du fond de couleur"))
                except Exception as e:
                    print(f"test fond : {type(e).__name__}")
                time.sleep(1.5)
    except Exception as e:
        print(f"test fond : {type(e).__name__}")

TESTS_CARTES = [
    "🟡🟡🟡 <b>TÔT</b> — nouveau token qui démarre\n💎 <b>EXEMPLE</b>   ⭐ <b>88/100</b>\n<i>🧪 Test des images de couleur, pas une vraie alerte.</i>",
    "🟩🟩 <b>×2 ATTEINT — EXEMPLE</b>\nIl vaut ×2 le prix de l'alerte. 🎉\n<i>🧪 Test.</i>",
    "🟥🟥 <b>RUG — EXEMPLE</b>\n<i>🧪 Test.</i>",
    "🛒 🤖 <b>ROBOT · simulation</b> · <b>ACHAT</b>\n💎 <b>EXEMPLE</b>\n🧪 <i>Stratégie « 💎 Transactions ≥ 50 $ » : tout à ×1,5.</i>\n<i>🧪 Test.</i>",
    "🟩 🤖 <b>ROBOT · simulation</b> · <b>VENTE</b>\n💎 <b>EXEMPLE</b> — tout à <b>×1,5</b> (objectif)\n✅ <b>Terminé : +0,05 SOL</b>\n<i>🧪 Test.</i>",
    "⏭ 🤖 <b>ROBOT · simulation</b> · <b>EXEMPLE</b> pas acheté : trop tard.\n<i>🧪 Test. Fin des tests.</i>",
]

def point_2512f(c):
    """Une seule fois : 3e série de tests (images douces avec le titre en gros, demande de Laurent du 25/12)."""
    conf = _lire(CONF, {})
    if conf.get("_point2512f"):
        return
    conf["_point2512f"] = True
    _ecrire(CONF, conf)
    try:
        import bot
        if bot.TOKEN and bot.CHAT:
            for m in TESTS_CARTES:
                try:
                    bot.send(m)
                except Exception as e:
                    print(f"test cartes : {type(e).__name__}")
                time.sleep(1.5)
    except Exception as e:
        print(f"test cartes : {type(e).__name__}")

RETIRES_2612A = ("🛒 Acheteurs ≥ 70 % · stop −10 %", "🚀 Acheteurs 70 % · vraies tx · 10 min")
LOT_2612A = (("💎 ≥ 100 $ · 30 min ou courir · stop 10 %", "💎 Tx ≥ 100 $ · 30 min ou laisse courir", {"stop": 10}),
             ("💎 ≥ 100 $ · 30 min ou courir · ≥ 100 k$", "💎 Tx ≥ 100 $ · 30 min ou laisse courir", {"mc_min": 100000}))

def point_2612a(c):
    """Une seule fois (point du 26/12 2h47) : 2 perdantes jamais gagnantes retirées (≥ 88 achats, plus haut ≤ 1,00),
    2 copies de la meilleure (2,186) : stop −10 % (contre les pièges vus par les robots), valeur ≥ 100 k$."""
    conf = _lire(CONF, {})
    if conf.get("_point2612a"):
        return
    garde = {conf.get("robot"), conf.get("robot2"), conf.get("robot3")}
    for st in list(conf.get("strats") or []):
        if st["nom"] in RETIRES_2612A and st["id"] not in garde:
            action("supprimer", {"id": st["id"]}, c)
    conf = _lire(CONF, {})
    n = {st["nom"]: st for st in conf.get("strats") or []}
    for nom, mere, chg in LOT_2612A:
        if nom not in n and mere in n:
            action("creer", {"nom": nom, "regl": dict(n[mere]["regl"], **chg)}, c)
    conf = _lire(CONF, {})
    conf["_point2612a"] = True
    _ecrire(CONF, conf)

RETIRES_2612B = ("🛒 Acheteurs ≥ 70 % · ×1,3 5 min",)
LOT_2612B = (("💎 ≥ 100 $ · 30 min/courir · caisse 20 k$", "💎 Tx ≥ 100 $ · 30 min ou laisse courir", {"liq_min": 20000}),
             ("💎 ≥ 100 $ · courir 🔒 · caisse 20 k$", "💎 Grosses tx ≥ 100 $ · laisse courir 🔒", {"liq_min": 20000}))

# 🎲 Demande de Laurent (26/12 17h) : 2 stratégies qui prennent plus de risques, sans toucher aux autres.
# Même mise (0,1 SOL fictif) que les autres pour comparer honnêtement : le risque vient d'un stop plus large et d'une
# garde plus longue (pour attraper les gros ×5 à ×20 du message épinglé), avec la protection confirmée « caisse ≥ 15 k$ ».
# 🎲 Précision de Laurent (26/12 17h30) : « risqué » = acheter des tokens RISQUÉS (tout petits, petite caisse),
# pas élargir le stop. Les 2 🎲 d'il y a 1 h (0 et 1 achat) sont remplacées. Même mise que les autres.
# Sur nos données, les tokens à caisse < 15 k$ perdent −20 % par token avec nos sorties habituelles : ici on essaie
# des sorties faites pour eux (sortir très vite avant le rug, ou prendre la moitié à ×2 et laisser courir le reste).
# 🚀 Demande de Laurent (26/12 20h) : « crée une stratégie qui attrape les tokens comme BLASTED » (alerte 🟡 à 18h27,
# 6 min d'âge, +3 896 détenteurs/h, 57 % d'acheteurs ; ×8,5 au plus haut). Sur 290 alertes publiées : toutes = −18 % par token ;
# détenteurs/h entre 2 500 et 5 000 ET acheteurs < 62 % = +5 à +8 % par token, positif sur les 2 périodes (39-45 tokens : à confirmer).
# 2 perdantes jamais gagnantes retirées pour faire de la place (🕰 Repéré âgé · vraies tx, 76 achats, et sa 💾, jamais ≥ 1).
RETIRES_2612F = ("🕰 Repéré âgé · vraies tx", "💾 🕰 Repéré âgé · vraies tx")
BLAST = {"src_alerte": True, "src_radar": False, "src_nouv": False, "src_precoce": False, "src_escalier": False, "src_epingle": False,
         "note_min": 0, "frais_min": 15, "securite": False, "antirug_actif": False, "garde_fou": False, "pumpfun_seul": False,
         "rythme_min": 2500, "rythme_max": 5000, "achats_max": 62, "stop": 30, "mise": 0.1, "max": 5, "x1": 0, "liq_min": 0, "tx_usd_min": 0}
LOT_2612F = (("🚀 Comme BLASTED · moitié ×2 · courir", dict(BLAST, tout_x=0, moitie_x=0, recul=20, duree_max=60)),
             ("🚀 Comme BLASTED · tout à ×2 · 2 h", dict(BLAST, tout_x=2, moitie_x=0, duree_max=120)))

# Point du 26/12 20h47.
# 1) Les 2 🎲 n'achetaient rien : elles gardaient « transactions ≥ 50/100 $ » de leur mère, or les petits tokens ont des
#    transactions de ~20 $ (MAGICCAT, GOT, OSEIBO : 11 k$ de caisse, ×1,5 à ×7 ensuite). On enlève ce filtre (et le
#    « moitié ×2 » en double de la 2ᵉ, la revente « laisse courir » le fait déjà).
# 2) 2 perdantes jamais gagnantes (≥ 84 achats, jamais au-dessus de 1,05) retirées avec leurs 💾 (jamais gagnantes non plus).
# 3) 2 tests nouveaux sur les petits tokens qui ont marché ce soir (ZANT, MAGICCAT…), avec le garde-fou.
MODIF_2612I = (("🎲 Petits tokens · ×1,3 en 3 min", {"tx_usd_min": 0, "achats_min": 60}),
               ("🎲 Petits tokens · moitié ×2 · courir", {"tx_usd_min": 0, "moitie_x": 0}))
RETIRES_2612I = ("🕰 Repéré âgé · caisse ≥ 15 k$", "💾 🕰 Repéré âgé · caisse ≥ 15 k$", "🧾 Acheteurs ≥ 70 %", "💾 🧾 Acheteurs ≥ 70 %")
LOT_2612I = (("⚡ Petits tokens · ×1,5 en 5 min", "💎 Transactions ≥ 50 $",
              {"tx_usd_min": 0, "liq_max": 15000, "mc_max": 45000, "tout_x": 1.5, "stop": 20, "duree_max": 5}),
             ("💎 ≥ 100 $ · courir · caisse < 15 k$", "💎 Tx ≥ 100 $ · 30 min ou laisse courir", {"liq_max": 15000}))

def point_2612j(c):
    """Une seule fois — demandes de Laurent du 26/12 22h30 :
    « crée un quatrième robot » (après ma proposition 💎 Tx ≥ 200 $ · laisse courir 🔒, robot 1 laissé comme il est)
    et « remets à zéro le robot 3 exactement quand on a changé sa stratégie » (20h34)."""
    conf = _lire(CONF, {})
    if conf.get("_point2612j"):
        return
    s = next((x for x in conf.get("strats") or [] if x["nom"] == "💎 Tx ≥ 200 $ · laisse courir 🔒"), None)
    if s and not conf.get("robot4"):
        conf["robot4"], conf["robot4_t"] = s["id"], time.time()
    if conf.get("robot3_t"):
        try:
            with open(os.path.join(reglages.DIR, "achats", "demandes", "remise3_demande"), "w") as fh:
                fh.write(f"{conf['robot3_t']} point_2612j")
        except OSError:
            return   # on réessaie au prochain passage
        conf.pop("robot3_ancien", None)   # plus de tokens de l'ancienne stratégie à revendre
    conf["_point2612j"] = True
    _ecrire(CONF, conf)

def point_2612i(c):
    """Une seule fois (point du 26/12 20h47) : voir ci-dessus. Aucune stratégie gagnante ne change."""
    conf = _lire(CONF, {})
    if conf.get("_point2612i"):
        return
    garde = {conf.get("robot"), conf.get("robot2"), conf.get("robot3")}
    n = {st["nom"]: st for st in conf.get("strats") or []}
    for nom, chg in MODIF_2612I:
        if nom in n and n[nom]["id"] not in garde:
            action("modifier", {"id": n[nom]["id"], "regl": dict(n[nom]["regl"], **chg)}, c)
    conf = _lire(CONF, {})
    for st in list(conf.get("strats") or []):
        if st["nom"] in RETIRES_2612I and st["id"] not in garde:
            action("supprimer", {"id": st["id"]}, c)
    conf = _lire(CONF, {})
    n = {st["nom"]: st for st in conf.get("strats") or []}
    for nom, mere, chg in LOT_2612I:
        if nom not in n and mere in n:
            action("creer", {"nom": nom, "regl": dict(n[mere]["regl"], **chg)}, c)
    conf = _lire(CONF, {})
    conf["_point2612i"] = True
    _ecrire(CONF, conf)

def point_2612g(c):
    """Une seule fois — « oui » de Laurent (26/12 20h30) : « mets la nouvelle stratégie sur le robot 3 qui est en déficit ».
    Le robot 3 (simulation) suit désormais 🚀 Comme BLASTED · moitié ×2 · courir. Pas de remise à zéro (non demandée)."""
    conf = _lire(CONF, {})
    if conf.get("_point2612g"):
        return
    s = next((x for x in conf.get("strats") or [] if x["nom"] == "🚀 Comme BLASTED · moitié ×2 · courir"), None)
    if not s:
        return   # pas encore créée : on réessaie au prochain passage
    if conf.get("robot3") and conf.get("robot3") != s["id"]:
        conf["robot3_ancien"] = conf["robot3"]   # CAC (acheté par l'ancienne) reste revendu par l'ancienne stratégie
    conf["robot3"], conf["robot3_t"] = s["id"], time.time()
    conf["_point2612g"] = True
    _ecrire(CONF, conf)

def point_2612f(c):
    """Une seule fois : 2 stratégies 🚀 « Comme BLASTED » sur les vraies alertes. Aucune autre stratégie ne change."""
    conf = _lire(CONF, {})
    if conf.get("_point2612f"):
        return
    garde = {conf.get("robot"), conf.get("robot2"), conf.get("robot3")}
    for st in list(conf.get("strats") or []):
        if st["nom"] in RETIRES_2612F and st["id"] not in garde:
            action("supprimer", {"id": st["id"]}, c)
    conf = _lire(CONF, {})
    n = {st["nom"]: st for st in conf.get("strats") or []}
    base = n.get("💎 Transactions ≥ 50 $")
    for nom, regl in LOT_2612F:
        if nom not in n and base:
            action("creer", {"nom": nom, "regl": dict(base["regl"], **regl)}, c)
    conf = _lire(CONF, {})
    conf["_point2612f"] = True
    _ecrire(CONF, conf)

RETIRES_2612E = ("🎲 Risqué · ≥ 100 $ · stop 40 % · 60 min", "🎲 Risqué · ≥ 50 $ · courir · stop 35 %")
LOT_2612E = (("🎲 Petits tokens · ×1,3 en 3 min", "💎 Transactions ≥ 50 $",
              {"liq_max": 15000, "mc_max": 45000, "achats_min": 75, "tout_x": 1.3, "stop": 15, "duree_max": 3,
               "garde_fou": False, "x1": 0}),
             ("🎲 Petits tokens · moitié ×2 · courir", "💎 Transactions ≥ 50 $",
              {"liq_max": 15000, "tx_usd_min": 100, "tout_x": 0, "moitie_x": 2, "stop": 30, "recul": 30,
               "duree_max": 20, "garde_fou": False, "x1": 0}))

def point_2612e(c):
    """Une seule fois : remplace les 2 🎲 « stop large » par 2 🎲 « tokens risqués ». Aucune autre stratégie ne change."""
    conf = _lire(CONF, {})
    if conf.get("_point2612e"):
        return
    garde = {conf.get("robot"), conf.get("robot2"), conf.get("robot3")}
    for st in list(conf.get("strats") or []):
        if st["nom"] in RETIRES_2612E and st["id"] not in garde:
            action("supprimer", {"id": st["id"]}, c)
    conf = _lire(CONF, {})
    n = {st["nom"]: st for st in conf.get("strats") or []}
    for nom, mere, chg in LOT_2612E:
        if nom not in n and mere in n:
            action("creer", {"nom": nom, "regl": dict(n[mere]["regl"], **chg)}, c)
    conf = _lire(CONF, {})
    conf["_point2612e"] = True
    _ecrire(CONF, conf)

LOT_2612D = (("🎲 Risqué · ≥ 100 $ · stop 40 % · 60 min", "💎 Tx ≥ 100 $ · 30 min ou laisse courir",
              {"stop": 40, "duree_max": 60, "x1": 0, "liq_min": 15000}),
             ("🎲 Risqué · ≥ 50 $ · courir · stop 35 %", "💎 Transactions ≥ 50 $",
              {"stop": 35, "tout_x": 0, "moitie_x": 0, "duree_max": 0, "x1": 0, "recul": 35, "liq_min": 15000}))

def point_2612d(c):
    """Une seule fois : crée les 2 stratégies 🎲 (copies modifiées, les mères ne changent pas). Rien n'est retiré."""
    conf = _lire(CONF, {})
    if conf.get("_point2612d"):
        return
    n = {st["nom"]: st for st in conf.get("strats") or []}
    for nom, mere, chg in LOT_2612D:
        if nom not in n and mere in n:
            action("creer", {"nom": nom, "regl": dict(n[mere]["regl"], **chg)}, c)
    conf = _lire(CONF, {})
    conf["_point2612d"] = True
    _ecrire(CONF, conf)

RETIRES_2612C = ("🌙 Acheteurs ≥ 60 % · élan · journée", "💾 🌙 Acheteurs ≥ 60 % · élan · journée",
                 "🕰 Repéré âgé · ×1,5 5 min", "💾 🕰 Repéré âgé · ×1,5 5 min")
LOT_2612C = (("💎 ≥ 100 $ · 30 min/courir · caisse 15 k$", "💎 Tx ≥ 100 $ · 30 min ou laisse courir", {"liq_min": 15000}),
             ("💎 ≥ 100 $ · courir 🔒 · caisse 15 k$", "💎 Grosses tx ≥ 100 $ · laisse courir 🔒", {"liq_min": 15000}),
             ("💎 Transactions ≥ 50 $ · caisse 15 k$", "💎 Transactions ≥ 50 $", {"liq_min": 15000}),
             ("💎 ≥ 200 $ · courir 🔒 · caisse 15 k$", "💎 Tx ≥ 200 $ · laisse courir 🔒", {"liq_min": 15000}))

def point_2612c(c):
    """Une seule fois (point du 26/12 14h47) : sur 272 tokens achetés par le labo, caisse < 15 k$ → −19,8 % par token
    (130 tokens, négatif sur les 2 périodes) : copies « caisse ≥ 15 k$ » des 4 meilleures. 2 perdantes jamais gagnantes
    (plus de 100 achats, jamais au-dessus de 0,97) retirées avec leurs 💾 (elles aussi jamais gagnantes)."""
    conf = _lire(CONF, {})
    if conf.get("_point2612c"):
        return
    garde = {conf.get("robot"), conf.get("robot2"), conf.get("robot3")}
    for st in list(conf.get("strats") or []):
        if st["nom"] in RETIRES_2612C and st["id"] not in garde:
            action("supprimer", {"id": st["id"]}, c)
    conf = _lire(CONF, {})
    n = {st["nom"]: st for st in conf.get("strats") or []}
    for nom, mere, chg in LOT_2612C:
        if nom not in n and mere in n:
            action("creer", {"nom": nom, "regl": dict(n[mere]["regl"], **chg)}, c)
    conf = _lire(CONF, {})
    conf["_point2612c"] = True
    _ecrire(CONF, conf)

def point_2612b(c):
    """Une seule fois (point du 26/12 8h47) : ZEAL (caisse 17 k$) a ruiné toutes les 💎 laisse courir. Sur leurs achats passés,
    caisse ≥ 20 k$ donne +33 %/achat contre +14 % en dessous → 2 copies « caisse ≥ 20 k$ ». 1 perdante jamais gagnante retirée."""
    conf = _lire(CONF, {})
    if conf.get("_point2612b"):
        return
    garde = {conf.get("robot"), conf.get("robot2"), conf.get("robot3")}
    for st in list(conf.get("strats") or []):
        if st["nom"] in RETIRES_2612B and st["id"] not in garde:
            action("supprimer", {"id": st["id"]}, c)
    conf = _lire(CONF, {})
    n = {st["nom"]: st for st in conf.get("strats") or []}
    for nom, mere, chg in LOT_2612B:
        if nom not in n and mere in n:
            action("creer", {"nom": nom, "regl": dict(n[mere]["regl"], **chg)}, c)
    conf = _lire(CONF, {})
    conf["_point2612b"] = True
    _ecrire(CONF, conf)

def point_2512g(c):
    """Une seule fois (point du 25/12 14h47) : 💎 30 min ou laisse courir à 1,548 (KEKMAS +140 %) → réglage voisin : tx ≥ 150 $."""
    conf = _lire(CONF, {})
    if conf.get("_point2512g"):
        return
    n = {x["nom"]: x for x in conf.get("strats") or []}
    mere, nom = "💎 Tx ≥ 100 $ · 30 min ou laisse courir", "💎 Tx ≥ 150 $ · 30 min ou laisse courir"
    if mere in n and nom not in n:
        action("creer", {"nom": nom, "regl": dict(n[mere]["regl"], tx_usd_min=150)}, c)
    conf = _lire(CONF, {})
    conf["_point2512g"] = True
    _ecrire(CONF, conf)

def point_2412f(c):
    """Une seule fois (point du 24/12 14h47) : ⚡ 3-10 min retirée (145 achats, 0,03, jamais gagnante ; le robot ne la suit plus).
    Avec la mise qui suit le wallet, elle s'était remise à acheter avec des miettes."""
    conf = _lire(CONF, {})
    if conf.get("_point2412f"):
        return
    for s in list(conf.get("strats") or []):
        if s["nom"] == "⚡ 3-10 min · petits gains" and conf.get("robot") != s["id"]:
            action("supprimer", {"id": s["id"]}, c)
    conf = _lire(CONF, {})
    conf["_point2412f"] = True
    _ecrire(CONF, conf)

def point_2312f(c):
    """Une seule fois (23/12 16h) : remet « 🌙 Acheteurs ≥ 60 % · élan · journée » (plus haut 1,123, retirée par erreur le 23/12 8h47) + sa 💾."""
    conf = _lire(CONF, {})
    if conf.get("_point2312f"):
        return
    n = {s["nom"]: s for s in conf.get("strats") or []}
    ref, nuit = n.get("🛒 Acheteurs ≥ 70 %"), n.get("🌙 Acheteurs ≥ 70 % · journée")
    if ref and nuit:
        nom = "🌙 Acheteurs ≥ 60 % · élan · journée"
        regl = dict(ref["regl"], achats_min=60, m5p_min=10, frais_min=30, h_debut=nuit["regl"]["h_debut"], h_fin=nuit["regl"]["h_fin"])
        _, err = action("creer", {"nom": nom, "regl": regl}, c)
        if not err or "existe déjà" in err:
            conf = _lire(CONF, {})
            mere = next((s for s in conf["strats"] if s["nom"] == nom), None)
            if mere and not any(s["nom"] == "💾 " + nom for s in conf["strats"]):
                _, err = action("creer", {"nom": "💾 " + nom, "regl": dict(regl)}, c)
                conf = _lire(CONF, {})
                for s in conf["strats"]:
                    if s["nom"] == "💾 " + nom:
                        s["frein"] = {"mere": mere["id"]}
    conf["_point2312f"] = True
    _ecrire(CONF, conf)

LOT_2312E = [   # point du 23/12 14h47 : « laisse courir » sans limite garde aussi les rugs (VAR, CSM −97 %) → sortir si rien ne se passe, laisser courir sinon
    ("🚀 Acheteurs 70 % · vraies tx · 10 min", "🛒 Acheteurs ≥ 70 %", {"tx_usd_min": 5, "tout_x": 0, "duree_max": 10, "x1": 1.3, "stop": 20}),
    ("🚀 Alertes · 30 min ou laisse courir", "🚀 Alertes · laisse courir", {"duree_max": 30, "x1": 1.3}),
    ("📌 Épinglés +15 %/5 min · 15 min/court", "📌 Épinglés +15 %/5 min · laisse courir", {"duree_max": 15}),
    ("💎 Transactions ≥ 50 $", "💎 Grosses transactions ≥ 100 $", {"tx_usd_min": 50}),
]

def point_2312e(c):
    """Une seule fois (point du 23/12 14h47) : 4 variantes « sortir à temps si rien ne monte, laisser courir sinon » et 💎 ≥ 50 $."""
    conf = _lire(CONF, {})
    if conf.get("_point2312e"):
        return
    n = {s["nom"]: s for s in conf.get("strats") or []}
    for nom, ref, regl in LOT_2312E:
        if ref in n:
            _, err = action("creer", {"nom": nom, "regl": dict(n[ref]["regl"], **regl)}, c)
            if err and "existe déjà" not in err:
                print(f"labo point : {nom} : {err}")
                return
    conf = _lire(CONF, {})
    conf["_point2312e"] = True
    _ecrire(CONF, conf)

LOT_2312D = [   # demande de Laurent du 23/12 : « des stratégies qui surveillent de très près les tokens épinglés qui explosent »
    ("📌 Épinglés +15 %/5 min · laisse courir", {"ep_elan": 15, "ep_min": 5, "tout_x": 0, "stop": 15, "x1": 1.3}),
    ("📌 Épinglés +10 %/3 min · laisse courir", {"ep_elan": 10, "ep_min": 3, "tout_x": 0, "stop": 15, "x1": 1.3}),
    ("📌 Épinglés +25 %/10 min · laisse courir", {"ep_elan": 25, "ep_min": 10, "tout_x": 0, "stop": 15, "x1": 1.3}),
    ("📌 Épinglés +40 %/15 min · laisse courir", {"ep_elan": 40, "ep_min": 15, "tout_x": 0, "stop": 20, "x1": 1.3}),
    ("📌 Épinglés +15 %/5 min · ×1,5", {"ep_elan": 15, "ep_min": 5, "tout_x": 1.5, "stop": 15, "duree_max": 30}),
    ("📌 Épinglés +15 %/5 min · ×2", {"ep_elan": 15, "ep_min": 5, "tout_x": 2, "stop": 15, "duree_max": 60}),
]

def point_2312d(c):
    """Une seule fois (23/12 midi) : 6 stratégies 📌 qui guettent chaque minute les tokens du message épinglé."""
    conf = _lire(CONF, {})
    if conf.get("_point2312d"):
        return
    ref = next((s for s in conf.get("strats") or [] if s["nom"] == "🛒 Acheteurs ≥ 70 %"), None)
    base = dict(ref["regl"] if ref else defauts(c), src_alerte=False, src_radar=False, src_nouv=False, src_precoce=False, src_escalier=False,
                src_epingle=True, securite=False, antirug_actif=False, garde_fou=False, achats_min=0, duree_max=0, moitie_x=0, mise=0.1, max=5)
    for nom, regl in LOT_2312D:
        _, err = action("creer", {"nom": nom, "regl": dict(base, **regl)}, c)
        if err and "existe déjà" not in err:
            print(f"labo point : {nom} : {err}")
            return
    conf = _lire(CONF, {})
    conf["_point2312d"] = True
    _ecrire(CONF, conf)

def passage(tous, dsel, now, c, vus, marches, journal=None):
    import selection
    try:
        graine_1912(c)
        graine_esc(c)
        graine_esc2(c)
        correction_rug_2012()
        retrait_faux_2012()
        graine_eclair_2012(c)
        retrait_perdants_2012(c)
        graine_eclair2_2012(c)
        graine_lot_2012(c)
        graine_zone_2012(c)
        point_2012b(c)
        point_2112(c)
        point_2112b(c)
        point_2112c(c)
        lot_2112d(c)
        elargir_2112(c)
        point_2112e(c)
        point_2212a(c)
        point_2212b(c)
        point_2212c(c)
        point_2212d(c)
        point_2312a(c)
        point_2312b(c)
        point_2312c(c)
        point_2312d(c)
        point_2312e(c)
        point_2312f(c)
        point_2312g(c)
        point_2412a(c)
        point_2412b(c)
        point_2412c(c)
        point_2412d(c)
        point_2412e(c)
        point_2412f(c)
        point_2412g(c)
        point_2412h(c)
        point_2512a(c)
        point_2512b(c)
        point_2512c(c)
        point_2512d(c)
        point_2512e(c)
        point_2512f(c)
        point_2512g(c)
        point_2612a(c)
        point_2612b(c)
        point_2612c(c)
        point_2612d(c)
        point_2612e(c)
        point_2612f(c)
        point_2612g(c)
        point_2612i(c)
        point_2612j(c)
    except OSError as e:
        print(f"labo graine : {e}")
    ss = strats()
    if not ss:
        return
    d = _lire(FICHIER, {})
    toutes = d.setdefault("pos", {})
    rob, robs = robot_strat(), {n: robot_n_strat(n) for n in ROBOTS_SIM}
    faits = d.setdefault("zero_fait", {})
    for s in ss:   # 🔄 remise à zéro demandée depuis le site
        if s.get("zero") and s["zero"] > faits.get(s["id"], 0):
            toutes[s["id"]] = []
            faits[s["id"]] = s["zero"]
    EP = guetter_epingles(journal, now, c, d, marches) if any(s.get("actif") and s["regl"].get("src_epingle") for s in ss) else []
    for s in ss:
        if not s.get("actif"):
            continue
        R, pos = s["regl"], toutes.setdefault(s["id"], [])
        c2 = dict(c, antirug_age_min=R["antirug_age_min"], antirug_liq=R["antirug_liq"], antirug_seuil=R["antirug_seuil"], esc_actif=R["esc_actif"])
        if R.get("h_debut") or R.get("h_fin"):   # 🌙 heures d'achat (heure de Paris)
            h = datetime.fromtimestamp(now, PARIS).hour
            hd, hf = R.get("h_debut") or 0, R.get("h_fin") or 24
            if not (hd <= h < hf if hd < hf else (h >= hd or h < hf)):
                continue
        fr = s.get("frein")
        if fr and not en_forme(toutes.get(fr.get("mere")) or [], c):
            continue   # 💾 la stratégie mère perd en ce moment : la sauvegarde n'achète pas (elle garde ses gains)
        deja = {p["addr"] for p in pos if now - p["t"] < 3 * 86400 and not R.get("src_epingle")}
        cands = sorted((t for t in tous or [] if (t.get("tag") or t.get("precoce")) and not t.get("attente") and R.get("src_" + source(t))
                        and (t.get("note") or 0) >= R["note_min"] and t.get("price") and t["addr"] not in deja and not t.get("deja")
                        and now - vus.get(t["addr"], now) < R["frais_min"] * 60
                        and (t.get("age_h") or 0) * 60 >= (R.get("age_min") or 0)
                        and (not R.get("age_max") or (t.get("age_h") or 0) * 60 <= R["age_max"])
                        and (t.get("mc") or 0) >= (R.get("mc_min") or 0) and (not R.get("mc_max") or (t.get("mc") or 0) <= R["mc_max"])
                        and (t.get("liq") or 0) >= (R.get("liq_min") or 0) and (not R.get("liq_max") or (t.get("liq") or 0) <= R["liq_max"])
                        and (not R.get("vol_max") or (t.get("vol") or 0) <= R["vol_max"])
                        and (not R.get("vol_mc_max") or (t.get("vol") or 0) <= R["vol_mc_max"] * (t.get("mc") or 0))
                        and (not R.get("m5p_min") or (t.get("m5p") or 0) >= R["m5p_min"])
                        and (not R.get("m5p_max") or (t.get("m5p") or 0) <= -R["m5p_max"])
                        and (not R.get("achats_min") or 100 * (t.get("h1b") or 0) >= R["achats_min"] * max((t.get("h1b") or 0) + (t.get("h1s") or 0), 1))
                        and (not R.get("achats_max") or 100 * (t.get("h1b") or 0) <= R["achats_max"] * max((t.get("h1b") or 0) + (t.get("h1s") or 0), 1))
                        and (not R.get("rythme_min") or (t.get("det_rythme") or 0) >= R["rythme_min"])
                        and (not R.get("rythme_max") or (t.get("det_rythme") or 0) <= R["rythme_max"])
                        and (not R.get("reseaux") or bool(t.get("socials") or t.get("site")))
                        and (not R.get("tx_usd_min") or (t.get("vol") or 0) >= R["tx_usd_min"] * max((t.get("b") or 0) + (t.get("s") or 0), 1))
                        and (not R.get("age_vu_min") or (t.get("age_h") or 0) * 60 - (now - vus.get(t["addr"], now)) / 60 >= R["age_vu_min"])),
                       key=lambda t: -t["note"])
        if R.get("src_epingle"):   # 📌 un token du message épinglé qui repart : +ep_elan % depuis son plus bas des ep_min dernières minutes, et nouveau plus haut
            fen, seuil = (R.get("ep_min") or 5) * 60, 1 + (R.get("ep_elan") or 15) / 100
            recents = {p["addr"] for p in pos if selection.ouverte(p) or now - p["t"] < 3600}
            ep = []
            for t in EP:
                h = [x for x in t["hist"] if now - x[0] <= fen + 30]
                if t["addr"] in recents or len(h) < 2 or h[0][0] > now - fen * 0.6:
                    continue
                if t["price"] >= min(x[1] for x in h) * seuil and t["price"] >= max(x[1] for x in h) * 0.999:
                    ep.append(dict(t, elan=t["price"] / min(x[1] for x in h)))
            cands = sorted(ep, key=lambda t: -t["elan"]) + cands
        if R.get("src_escalier"):   # 🪜 escaliers repérés à l'instant par le guetteur
            import escaliers
            cands = [{"addr": e["addr"], "symbol": e["symbol"], "price": e["p"], "liq": e["liq"], "note": 0, "url": e.get("url"),
                      "src_esc": True, "age_h": e.get("age_h")} for e in escaliers.signaux_frais(now)
                     if e["addr"] not in deja and (e.get("propre") or not R.get("esc_propre"))] + cands
        for t in cands:
            if sum(1 for p in pos if selection.ouverte(p)) >= R["max"]:
                break
            b = selection.bilan({"capital_sol": dsel.get("capital_sol"), "p": pos}, c, "p")
            mise = mise_wallet(R, b, rob and rob["id"] == s["id"])
            if b["capital"] + b["resultat"] - sum(p["mise"] for p in pos if selection.ouverte(p)) < mise:
                break
            if R["securite"] or R["antirug_actif"] or R.get("garde_fou"):
                ok = selection.securite_ok(t, dsel, now, c)
                if ok is None or (R["securite"] and not ok):
                    continue
                if not R["securite"] and R.get("garde_fou"):   # 🛡 sans Rugcheck : on refuse quand même « un seul portefeuille a tout »
                    cs = (dsel.get("sec") or {}).get(t["addr"]) or {}
                    inf = cs.get("infos") or {}
                    pf = R.get("pumpfun_seul", True)   # Non : tokens des autres plateformes acceptés, leur caisse n'est jamais verrouillée (vu le 20/12)
                    if (max(inf.get("max1") or 0, inf.get("createur") or 0) > 50
                            or (pf and (cs.get("lp_libre") or inf.get("lp_verrou") is None or inf["lp_verrou"] < 90 or inf.get("pumpfun") is False))):
                        continue   # un seul portefeuille a presque tout, ou caisse (LP) pas verrouillée : on ne prend pas
            sec_inf = (t.get("securite") or {}).get("infos") or (dsel.get("sec") or {}).get(t["addr"], {}).get("infos")
            esc = selection.escalier(t, c2)
            if R["antirug_actif"] and not esc:
                raisons, _ = selection.antirug_raisons(sec_inf, t.get("liq") or 0, c2, (t.get("age_h") or 0) * 60)
                if raisons:
                    continue
            j = {"publie": True, "symbol": t["symbol"], "tag": t.get("tag") or t.get("tag_test"), "addr": t["addr"],
                 "t0": now, "p0": t["price"], "liq0": t.get("liq") or 0, "regle": regle(R, c, esc)}
            entrainement.avancer(j, t["price"], t.get("liq") or 0, now, c, cles=[selection.METHODE])
            if rob and rob["id"] == s["id"]:   # 🤖 le robot d'achat copie cet achat, avec la même revente
                selection.demande_robot(t, now, regle=j["regle"], strat=s["nom"])
            for n, rn in robs.items():   # 🤖2 🤖3 les robots 2 et 3 aussi (simulation)
                if rn and rn["id"] == s["id"]:
                    selection.demande_robot(t, now, regle=j["regle"], strat=s["nom"], robot_n=n)
            pos.append({"addr": t["addr"], "symbol": t["symbol"], "t": now, "mise": mise, "note": t["note"],
                        "source": NOM_SOURCE[source(t)], "url": t.get("url"), "j": j, "escalier": esc, "sec": sec_inf})
            deja.add(t["addr"])
    # suivi des achats en cours (un seul appel de prix pour toutes les stratégies du labo)
    ouv = [(s, p) for s in ss for p in toutes.get(s["id"]) or [] if selection.ouverte(p)]
    _cf = _lire(CONF, {})
    anc = {n: _cf.get(f"robot{n}_ancien") for n in ROBOTS_SIM}
    anc_t = {n: _cf.get(f"robot{n}_t") for n in ROBOTS_SIM}
    if ouv:
        try:
            res = marches({p["addr"] for _, p in ouv})
        except Exception:
            res = None
        if res is not None:
            for s, p in ouv:
                px, liq = res.get(p["addr"]) or (0.0, 0)
                ev = entrainement.avancer(p["j"], px or 1e-30, liq, now, c, cles=[selection.METHODE])
                nums = ([1] if rob and rob["id"] == s["id"] else []) + [n for n, rn in robs.items() if rn and rn["id"] == s["id"]]
                for n in ROBOTS_SIM:   # 🤖 changement de stratégie : les tokens achetés avant restent revendus par l'ancienne
                    if anc.get(n) == s["id"] and p["t"] < (anc_t.get(n) or 0) and n not in nums:
                        nums.append(n)
                for _, quoi, part, pourquoi in ev or []:
                    if quoi == "vente":   # 🤖 les robots qui suivent cette stratégie vendent pareil, au même moment
                        for n in nums:
                            selection.signal_vente_robot(p, part, pourquoi, now, n)
    ids = {s["id"] for s in ss}
    d["pos"] = {k: [p for p in v if selection.ouverte(p) or now - p["t"] < 30 * 86400] for k, v in toutes.items() if k in ids}
    _ecrire(FICHIER, d)

FREIN_RECUL = 0.05   # 💾 en SOL (≈ 5 % du départ) : la mère a reperdu ça depuis son plus haut → la sauvegarde s'arrête

def en_forme(pos, c):
    """💾 Vrai si la stratégie mère n'a pas reperdu plus de FREIN_RECUL depuis son plus haut (achats terminés)."""
    import selection
    e = m = 0.0
    for p in sorted((p for p in pos if not selection.ouverte(p)), key=lambda p: p["t"]):
        e += selection.resultat(p, c)
        m = max(m, e)
    return e >= m - FREIN_RECUL

# ---------- pour le classement (wallets.py) ----------
def positions(sid):
    return (_lire(FICHIER, {}).get("pos") or {}).get(sid) or []

def textes(s, c):
    R = s["regl"]
    src = [n for k, n in (("src_epingle", "📌 message épinglé"), ("src_alerte", "vraies alertes"), ("src_radar", "📡 radar"), ("src_nouv", "🆕 nouvelle source"), ("src_precoce", "⏩ entrées plus tôt"), ("src_escalier", "🪜 escaliers")) if R.get(k)]
    prot = ", ".join(x for x in ("sécurité Rugcheck" if R["securite"] else "", "anti-rug 🛡" if R["antirug_actif"] else "", ("garde-fou (caisse verrouillée, pas de portefeuille > 50 %, lancé sur pump.fun)" if R.get("pumpfun_seul", True) else "garde-fou léger (pas de portefeuille > 50 %, toutes plateformes)") if R.get("garde_fou") and not R["securite"] else "") if x) or "sans protection"
    achete = (f"Tokens notés ⭐ {R['note_min']:g}/100 ou plus ({', '.join(src)}), {prot}." if src != ["🪜 escaliers"]
              else f"Les tokens qui commencent à monter en escalier 🪜{' « propre »' if R.get('esc_propre') else ''} (repérés par le guetteur), {prot}.")
    if R.get("src_epingle"):
        ep = (f"📌 Les tokens du message épinglé « Pépites en cours » (vraies alertes encore vivantes), surveillés chaque minute : elle achète dès que l'un d'eux "
              f"remonte d'au moins {R.get('ep_elan') or 15:g} % en {R.get('ep_min') or 5:g} min et fait un nouveau plus haut.")
        achete = ep if src == ["📌 message épinglé"] else ep + " Et aussi : " + achete
    x = lambda v: f"×{v:g}".replace(".", ",")
    rev = (f"Moitié à {x(R['moitie_x'])}, " if R.get("moitie_x") else "") + ("pas d'objectif de gain" if R["tout_x"] >= 100 else f"tout à {x(R['tout_x'])}" if R["tout_x"] else f"moitié à ×2, le reste s'il recule de {R.get('recul') or c['top_recul']:g} %") + f". Stop −{R['stop']:g} %." + ((f" Tout revendu au bout de {R['duree_max']:g} min." if R["tout_x"] else f" Revendu au bout de {R['duree_max']:g} min s'il n'a pas encore fait ×2 (sinon il continue de courir).") if R.get("duree_max") else "") + (f" 🔒 Dès {x(R['x1'])}, revendu s'il retombe au prix d'achat." if R.get("x1") else "")
    k = lambda v: f"{v / 1000:g} k$"
    if R.get("mc_min") or R.get("mc_max"):
        achete += f" Valeur entre {k(R.get('mc_min') or 0)} et {k(R['mc_max']) if R.get('mc_max') else '∞'}."
    if R.get("liq_min") or R.get("liq_max"):
        achete += f" Caisse entre {k(R.get('liq_min') or 0)} et {k(R['liq_max']) if R.get('liq_max') else '∞'}."
    if R.get("vol_max"):
        achete += f" Volume échangé au plus {k(R['vol_max'])}."
    if R.get("m5p_min"):
        achete += f" En hausse d'au moins {R['m5p_min']:g} % sur 5 min."
    if R.get("m5p_max"):
        achete += f" En baisse d'au moins {R['m5p_max']:g} % sur 5 min (rebond)."
    if R.get("achats_min"):
        achete += f" Au moins {R['achats_min']:g} % d'acheteurs sur 1 h."
    if R.get("achats_max"):
        achete += f" Au plus {R['achats_max']:g} % d'acheteurs sur 1 h."
    if R.get("rythme_min") or R.get("rythme_max"):
        achete += f" Entre {R.get('rythme_min') or 0:g} et {R['rythme_max']:g} nouveaux détenteurs par heure." if R.get("rythme_max") else f" Au moins {R['rythme_min']:g} nouveaux détenteurs par heure."
    if R.get("reseaux"):
        achete += " Avec réseaux sociaux ou site."
    if R.get("age_vu_min"):
        achete += f" Seulement les tokens qui avaient déjà {R['age_vu_min']:g} min ou plus quand le robot les a repérés."
    if R.get("h_debut") or R.get("h_fin"):
        achete += f" N'achète qu'entre {R.get('h_debut') or 0:g}h et {R.get('h_fin') or 24:g}h (heure de Paris)."
    if R.get("tx_usd_min"):
        achete += f" Transactions d'au moins {R['tx_usd_min']:g} $ en moyenne (pas de fausse activité)."
    if R.get("vol_mc_max"):
        achete += f" Volume au plus {R['vol_mc_max']:g} fois la valeur du token.".replace(".", ",", 1) if R['vol_mc_max'] % 1 else f" Volume au plus {R['vol_mc_max']:g} fois la valeur du token."
    if R.get("age_min") or R.get("age_max"):
        achete += f" Seulement les tokens âgés de {R.get('age_min') or 0:g}" + (f" à {R['age_max']:g} min." if R.get("age_max") else " min ou plus.")
    if s.get("frein"):   # 💾 sauvegarde d'une stratégie gagnante
        mere = next((x["nom"] for x in _lire(CONF, {}).get("strats") or [] if x["id"] == s["frein"].get("mere")), "sa stratégie mère")
        achete = (f"💾 Sauvegarde de « {mere} » : mêmes réglages, mais elle s'arrête d'acheter dès que « {mere} » a reperdu "
                  f"plus de {str(FREIN_RECUL).replace('.', ',')} SOL (≈ 5 %) depuis son plus haut, et reprend quand elle remonte. " + achete)
    if (robot_strat() or {}).get("id") != s.get("id"):
        rev += f" 💼 La mise suit le wallet : {R['mise'] * 100:g} % de son solde à chaque achat (0,1 SOL au départ), comme un vrai wallet : les gains se cumulent."
    return achete, rev
