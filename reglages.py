"""Reglages du robot des pepites : valeurs par defaut, lecture et enregistrement.
Les reglages sont dans <PEPITES_DIR>/reglages.json, modifiables depuis le tableau de bord."""
import json, os

DIR = os.environ.get("PEPITES_DIR", "/var/lib/pepites")
FICHIER = os.path.join(DIR, "reglages.json")

# cle: (defaut, minimum, maximum, libelle, groupe)
SCHEMA = {
    "actif":              (True, None, None, "Robot actif (décocher = pause, plus aucune alerte)", "Général"),
    "bilan_heure":        (20, 0, 23, "Heure du bilan quotidien (heure de Paris)", "Général"),
    "maj_message":        (True, None, None, "Annoncer chaque mise à jour du robot dans le groupe Telegram", "Général"),
    "tg_fond_image":      (True, None, None, "Messages Telegram avec un vrai fond de couleur (image au-dessus du texte)", "Général"),
    "cadre_couleur":      (True, None, None, "Messages du robot dans un cadre coloré (pour les distinguer des messages des membres)", "Général"),
    "lecture_claude":     (True, None, None, "Autoriser Claude à lire les alertes (lecture seule, ne peut rien modifier)", "Général"),
    "tot_actif":          (True, None, None, "Alertes « tôt » (moins de 100 k$)", "Tokens tôt"),
    "tot_age_max_h":      (6, 0.5, 48, "Âge maximum (heures)", "Tokens tôt"),
    "tot_mc_min":         (15000, 1000, 1e7, "Market cap minimum ($)", "Tokens tôt"),
    "tot_mc_max":         (100000, 5000, 1e8, "Market cap maximum ($)", "Tokens tôt"),
    "tot_liq_min":        (10000, 0, 1e7, "Liquidité minimum ($)", "Tokens tôt"),
    "tot_tx_min":         (300, 0, 1e6, "Transactions minimum sur 24 h", "Tokens tôt"),
    "tot_ratio_achats":   (1.2, 0.5, 5, "Achats / ventes minimum (1.2 = 20 % d'achats en plus)", "Tokens tôt"),
    "tot_hausse_1h":      (True, None, None, "Exiger un prix en hausse sur 1 h", "Tokens tôt"),
    "tot_x_et_tg":        (True, None, None, "Exiger un compte X + un Telegram ou un site", "Tokens tôt"),
    "lance_actif":        (True, None, None, "Alertes « lancé » (déjà gros)", "Tokens lancés"),
    "lance_age_max_h":    (168, 1, 720, "Âge maximum (heures) — 168 h = 7 jours", "Tokens lancés"),
    "lance_mc_min":       (200000, 10000, 1e9, "Market cap minimum ($)", "Tokens lancés"),
    "lance_mc_max":       (5000000, 100000, 1e10, "Market cap maximum ($)", "Tokens lancés"),
    "lance_liq_min":      (30000, 0, 1e8, "Liquidité minimum ($)", "Tokens lancés"),
    "lance_vol_min":      (130000, 0, 1e10, "Volume 24 h minimum ($)", "Tokens lancés"),
    "lance_tx_min":       (1300, 0, 1e7, "Transactions minimum sur 24 h", "Tokens lancés"),
    "lance_hausse_1h":    (True, None, None, "Exiger un prix en hausse sur 1 h", "Tokens lancés"),
    "reveil_actif":       (True, None, None, "Alertes « réveil » (vieux token qui repart d'un coup)", "Réveil (vieux tokens)"),
    "reveil_age_min_j":   (7, 1, 3650, "Âge minimum (jours)", "Réveil (vieux tokens)"),
    "reveil_mc_min":      (100000, 10000, 1e9, "Market cap minimum ($)", "Réveil (vieux tokens)"),
    "reveil_mc_max":      (5000000, 100000, 1e10, "Market cap maximum ($)", "Réveil (vieux tokens)"),
    "reveil_liq_min":     (30000, 0, 1e8, "Liquidité minimum ($)", "Réveil (vieux tokens)"),
    "reveil_vol1h_min":   (100000, 0, 1e9, "Volume de la dernière heure minimum ($)", "Réveil (vieux tokens)"),
    "reveil_pic":         (8, 2, 100, "Volume de la dernière heure ≥ … fois une heure normale", "Réveil (vieux tokens)"),
    "reveil_hausse_1h":   (20, 0, 10000, "Hausse du prix sur 1 h minimum (%)", "Réveil (vieux tokens)"),
    "veille_actif":       (True, None, None, "Guetteur toutes les minutes : note les vieux tokens qui repartent sur 5 min (observation, ne publie rien)", "Réveil rapide (observation)"),
    "veille_telegram":    (True, None, None, "Publier ses repérages sur Telegram, en violet 🟣 (marqués « test »)", "Réveil rapide (observation)"),
    "veille_hausse_5m":   (10, 0, 10000, "Hausse du prix sur 5 min minimum (%)", "Réveil rapide (observation)"),
    "veille_vol5m_min":   (15000, 0, 10000000, "Volume sur 5 min minimum ($)", "Réveil rapide (observation)"),
    "veille_pic":         (6, 1, 1000, "Volume 5 min = au moins x fois 5 min normales", "Réveil rapide (observation)"),
    "mc_liq_max":         (40, 2, 1000, "Market cap / liquidité maximum (au-delà : trop facile à manipuler)", "Tous"),
    "vol_liq_max":        (50, 2, 10000, "Volume / liquidité maximum (au-delà : faux volume de robots)", "Tous"),
    "sec_actif":          (True, None, None, "Contrôle de sécurité rugcheck", "Sécurité"),
    "sec_secours":        (True, None, None, "Si Rugcheck n'a pas encore analysé un token : attendre, puis faire un contrôle simplifié avec GeckoTerminal", "Sécurité"),
    "sec_attente_min":    (3, 1, 60, "Attente maximum de Rugcheck avant le contrôle simplifié (minutes)", "Sécurité"),
    "sec_top10_max":      (30, 5, 100, "Top 10 détenteurs maximum (%)", "Sécurité"),
    "tot_top10_max":      (45, 5, 100, "🟡 Tôt : top 10 détenteurs maximum (%) — au-dessus de la limite normale, alerte marquée ⚠️ RISQUÉ", "Sécurité"),
    "sec_max1":           (10, 1, 100, "Un seul portefeuille maximum (%)", "Sécurité"),
    "sec_createur_max":   (10, 0, 100, "Part du créateur maximum (%)", "Sécurité"),
    "sec_inities_alerte": (20, 0, 100, "Réseaux d'initiés : avertir au-delà de (%)", "Sécurité"),
    "copie_bloquer":      (True, None, None, "Bloquer les copies (même nom qu'un token plus ancien et plus gros)", "Sécurité"),
    "copie_jours":        (3, 1, 30, "Copie : comparer aux alertes des … derniers jours", "Sécurité"),
    "copie_ratio":        (3, 1, 1000, "Copie : le vrai doit valoir au moins … fois plus", "Sécurité"),
    "sec_bloquer_si_indispo": (False, None, None, "Bloquer si rugcheck ne répond pas", "Sécurité"),
    "det_actif":          (True, None, None, "Exiger une forte hausse du nombre de détenteurs", "Engouement"),
    "det_par_heure_min":  (100, 0, 100000, "Nouveaux détenteurs par heure minimum", "Engouement"),
    "ana_actif":          (True, None, None, "Envoyer l'analyse complète sous chaque alerte", "Analyse complète"),
    "sortie_actif":       (True, None, None, "Prévenir quand il faut penser à sortir (x2, chute, rug)", "Alertes de sortie"),
    "sortie_x":           (2, 1.2, 100, "Premier palier de gain : prévenir à x…", "Alertes de sortie"),
    "sortie_chute":       (50, 10, 95, "Prévenir si le prix chute de … % depuis l'alerte", "Alertes de sortie"),
    "sortie_rug":         (70, 30, 100, "Rug : prévenir si la liquidité baisse de … %", "Alertes de sortie"),
    "sortie_jours":       (3, 1, 14, "Surveiller les tokens publiés pendant … jours", "Alertes de sortie"),
    "precoce_actif":      (True, None, None, "Noter les tokens qui auraient été « lancé » avec des seuils un peu plus bas (observation, rien publié ni acheté)", "Lancé précoce (test entrée plus tôt)"),
    "precoce_age_max_j":  (7, 1, 30, "Âge maximum (jours) : couvre aussi les tokens de 1 à 7 jours, qu'aucune catégorie ne prend", "Lancé précoce (test entrée plus tôt)"),
    "precoce_mc_min":     (100000, 10000, 1e9, "Market cap minimum ($) (vrai robot : réglage « Tokens lancés »)", "Lancé précoce (test entrée plus tôt)"),
    "precoce_vol_min":    (60000, 0, 1e10, "Volume 24 h minimum ($)", "Lancé précoce (test entrée plus tôt)"),
    "precoce_tx_min":     (600, 0, 1e7, "Transactions 24 h minimum", "Lancé précoce (test entrée plus tôt)"),
    "nouv_actif":         (True, None, None, "🆕 Nouvelle source (test) : regarder aussi plus de listes GeckoTerminal. Les tokens trouvés seulement par elle ne sont jamais publiés : le ⏩ wallet test les achète en fictif", "Lancé précoce (test entrée plus tôt)"),
    "nouv_minutes":       (6, 1, 60, "🆕 Nouvelle source : relire les listes toutes les (minutes)", "Lancé précoce (test entrée plus tôt)"),
    "sel_actif":          (True, None, None, "🎯 Wallet fictif Sélection : achète seulement les tokens les mieux notés (⭐), annonce sur Telegram", "🎯 Sélection 50 €"),
    "sel_note_min":       (70, 0, 100, "🎯 Sélection : note minimum pour acheter (sur 100)", "🎯 Sélection 50 €"),
    "sel_capital_eur":    (50, 1, 100000, "🎯 Sélection : capital fictif de départ (€, converti en SOL au premier achat)", "🎯 Sélection 50 €"),
    "sel_mise":           (0.1, 0.001, 100, "🎯 Sélection : mise par token (SOL)", "🎯 Sélection 50 €"),
    "esc_actif":          (True, None, None, "🪜 Tokens « escalier » (montée lente et régulière poussée par un robot) : le TOP les achète même si l'anti-rug liquidité les bloquerait, et revend TOUT à l'objectif ci-dessous", "🎯 Sélection 50 €"),
    "esc_x":              (1.6, 1.05, 100, "🪜 Escalier : revendre tout à ce multiple (×)", "🎯 Sélection 50 €"),
    "esc_tx_min":         (3000, 0, 1e7, "🪜 Escalier : au moins ce nombre de transactions sur 24 h", "🎯 Sélection 50 €"),
    "esc_tx_usd_max":     (3, 0, 1e6, "🪜 Escalier : transactions minuscules, en moyenne moins de ce montant ($)", "🎯 Sélection 50 €"),
    "esc_age_min":        (45, 0, 1e5, "🪜 Escalier : token âgé d'au moins (minutes) — les jeunes avec le même profil se sont effondrés", "🎯 Sélection 50 €"),
    "top_x":              (1.6, 0, 100, "🎯 TOP et robot : revendre TOUT dès ce multiple (×) — 0 = ancienne règle (moitié à ×2, puis le reste au recul)", "🎯 Sélection 50 €"),
    "moitie_x":           (1.3, 1.05, 10, "🧪 Test « moitié tôt » : revendre la moitié dès ce multiple (×), le reste comme le TOP", "🎯 Sélection 50 €"),
    "top_recul":          (20, 5, 90, "🎯 TOP : après ×2, revendre le reste dès que le prix recule de ce % depuis son plus haut (avant : 50 %)", "🎯 Sélection 50 €"),
    "antirug_age_min":    (3, 0, 1440, "🛡 Anti-rug : token dangereux s'il est arrivé sur PumpSwap depuis moins de (minutes) — 11 rugs sur 18 achats le 18/12", "🎯 Sélection 50 €"),
    "antirug_actif":      (True, None, None, "🛡 Anti-rug ACTIF : le TOP (et donc le robot) n'achète pas un token signalé par l'anti-rug (insiders ou liquidité ci-dessous) — décoché = il achète quand même et prévient seulement", "🎯 Sélection 50 €"),
    "antirug_seuil":      (25, 1, 100, "🛡 Anti-rug : token dangereux si les insiders (groupes de wallets liés) détiennent au moins ce %", "🎯 Sélection 50 €"),
    "antirug_liq":        (10500, 0, 1e7, "🛡 Anti-rug : token dangereux si sa liquidité est sous ce montant ($) — un token tout juste arrivé sur PumpSwap qui n'a pas encore monté (≈10 000 $) s'effondre très souvent", "🎯 Sélection 50 €"),
    "gardien_actif":      (True, None, None, "🛡 Gardien IA : quand une stratégie ou le bot vend à perte, Claude cherche pourquoi et propose un réglage sur Telegram (il ne change jamais rien lui-même)", "🛡 Gardien IA"),
    "gardien_seuil":      (20, 5, 90, "🛡 Gardien IA : analyser une vente qui perd plus de (%)", "🛡 Gardien IA"),
    "gardien_max_jour":   (10, 0, 50, "🛡 Gardien IA : nombre maximum d'analyses par jour (≈ 0,20 $ chacune, sur tes 100 $ de crédits)", "🛡 Gardien IA"),
    "sel_max":            (5, 1, 50, "🎯 Sélection : nombre maximum d'achats en cours en même temps", "🎯 Sélection 50 €"),
    "radar_actif":        (True, None, None, "📡 Radar : noter chaque token qui sort de pump.fun (≈1 500 par jour) et les faire examiner par le robot", "📡 Radar (2e robot)"),
    "radar_publier":      (False, None, None, "📡 Radar : publier les vraies alertes des tokens trouvés par le radar (sinon test : seul le ⏩ wallet test les achète)", "📡 Radar (2e robot)"),
    "explo_actif":        (True, None, None, "🔭 Exploration (wallets test seulement) : acheter aussi les jeunes tokens du radar et de la nouvelle source sans réseaux sociaux sur DexScreener", "📡 Radar (2e robot)"),
    "explo_mc_max":       (200000, 50000, 1e7, "🔭 Exploration : market cap maximum ($) — comble le trou entre « tôt » (100 k$) et « lancé » (200 k$)", "📡 Radar (2e robot)"),
    "radar_7":            (False, None, None, "📡 Radar : les 7 méthodes de vente achètent aussi les tokens du radar (achats et ventes groupés sur Telegram)", "📡 Radar (2e robot)"),
    "radar_pumpportal":   (True, None, None, "📡 Radar : recevoir en direct de PumpPortal (gratuit) chaque token qui sort de pump.fun", "📡 Radar (2e robot)"),
    "radar_pages":        (2, 1, 10, "📡 Radar : pages de nouveaux pools lues par minute (20 pools par page)", "📡 Radar (2e robot)"),
    "radar_mc_min":       (10000, 0, 1e9, "📡 Radar : valeur minimum pour rester suivi ($)", "📡 Radar (2e robot)"),
    "radar_liq_min":      (5000, 0, 1e9, "📡 Radar : liquidité minimum pour rester suivi ($)", "📡 Radar (2e robot)"),
    "radar_verif_max":    (600, 30, 3000, "📡 Radar : tokens revérifiés au maximum par minute", "📡 Radar (2e robot)"),
    "radar_max_scan":     (900, 30, 3000, "📡 Radar : tokens vivants examinés au maximum par passage du robot", "📡 Radar (2e robot)"),
    "precoce_wallet":     (False, None, None, "⏩ Wallet test : achète (en fictif) chaque token précoce sûr, et l'annonce sur Telegram", "Lancé précoce (test entrée plus tôt)"),
    "tot_7":              (False, None, None, "⏩ Entrée plus tôt et 🆕 Nouvelle source : les 7 méthodes de vente achètent aussi ces tokens (fictif)", "Lancé précoce (test entrée plus tôt)"),
    "precoce_w_mise":     (0.05, 0.001, 10, "⏩ Wallet test : mise fictive par achat (SOL)", "Lancé précoce (test entrée plus tôt)"),
    "precoce_w_objectif": (2, 1.1, 100, "⏩ Wallet test : tout revendre à ce multiple (×)", "Lancé précoce (test entrée plus tôt)"),
    "precoce_w_stop":     (30, 5, 95, "⏩ Wallet test : tout revendre si ça perd ce pourcentage (%)", "Lancé précoce (test entrée plus tôt)"),
    "precoce_w_temps_h":  (2, 0.25, 48, "⏩ Wallet test : sinon tout revendre au bout de (heures)", "Lancé précoce (test entrée plus tôt)"),
    "esc_actif":          (True, None, None, "Repérer les vieux tokens qui montent en escalier (observation, aucun message)", "Montée en escalier (observation)"),
    "esc_hausse_2h":      (50, 10, 100000, "Hausse minimum sur 2 h (%)", "Montée en escalier (observation)"),
    "esc_x_max":          (3, 1.2, 100, "Au-delà de x… sur 2 h : trop tard", "Montée en escalier (observation)"),
    "esc_vol1h_min":      (30000, 0, 100000000, "Volume minimum sur 1 h ($)", "Montée en escalier (observation)"),
    "escg_actif":         (True, None, None, "🪜 Garder en surveillance quelques heures les tokens vus (radar, nouvelle source, alertes) et repérer le début d'une montée en escalier", "🪜 Guetteur d'escaliers (test)"),
    "escg_montees":       (5, 1, 6, "Au moins ce nombre de montées sur les 6 dernières bougies de 5 min", "🪜 Guetteur d'escaliers (test)"),
    "escg_hausse_min":    (15, 0, 1000, "Hausse minimum sur les 30 dernières minutes (%)", "🪜 Guetteur d'escaliers (test)"),
    "escg_hausse_max":    (3, 1.1, 100, "Au-delà de ×… sur 30 min : trop tard", "🪜 Guetteur d'escaliers (test)"),
    "escg_saut_max":      (25, 1, 1000, "Pas de bougie de 5 min à plus de +… % d'un coup (%)", "🪜 Guetteur d'escaliers (test)"),
    "escg_meche_max":     (100, 0, 100, "Mèches moyennes au maximum (%) : de grandes mèches = des vendeurs qui attendent en haut", "🪜 Guetteur d'escaliers (test)"),
    "escg_regul_max":     (100, 0, 100, "Régularité : écart moyen d'une marche à l'autre au maximum (%)", "🪜 Guetteur d'escaliers (test)"),
    "escg_vol5_min":      (0, 0, 1e9, "Volume minimum par 5 min ($)", "🪜 Guetteur d'escaliers (test)"),
    "escg_age_max_h":     (1000, 0.1, 1000, "Token âgé de … heures au maximum", "🪜 Guetteur d'escaliers (test)"),
    "escg_mc_max":        (1e10, 1000, 1e10, "Valeur du token au maximum ($)", "🪜 Guetteur d'escaliers (test)"),
    "escg_liq_min":       (3000, 0, 1e9, "Liquidité minimum ($)", "🪜 Guetteur d'escaliers (test)"),
    "tendance_actif":     (True, None, None, "Guetteur longue durée, toutes les heures : vieux tokens qui montent depuis plusieurs jours (test)", "Tendance longue (test)"),
    "tendance_telegram":  (True, None, None, "Publier ses repérages sur Telegram, en marron 🟤 (marqués « test »)", "Tendance longue (test)"),
    "tendance_vol_x":     (4, 1.5, 100, "Volume des 3 derniers jours = au moins x fois son volume habituel", "Tendance longue (test)"),
    "tendance_vol_min":   (50000, 0, 100000000, "Volume moyen des 3 derniers jours, minimum ($ par jour)", "Tendance longue (test)"),
    "tendance_hausse_max": (150, 10, 100000, "Hausse maximum depuis le creux (au-delà : trop tard, déjà monté) (%)", "Tendance longue (test)"),
    "tendance_saut_max":  (80, 10, 100000, "Pas de jour à plus de … % sur les 5 derniers jours (sinon l'explosion a déjà eu lieu)", "Tendance longue (test)"),
    "tendance_hausse":    (30, 0, 10000, "Hausse minimum depuis le creux des 10 derniers jours (%)", "Tendance longue (test)"),
    "tableau_actif":      (True, None, None, "Message épinglé « Pépites en cours », mis à jour à chaque passage", "Tableau épinglé"),
    "entr_actif":         (True, None, None, "Bilan quotidien du portefeuille fictif (entraînement, aucun argent réel)", "Entraînement et achat"),
    "tg_resume_actif":    (True, None, None, "Résumé des tests sur Telegram (repérages, wallets test) toutes les … minutes ci-dessous", "Telegram"),
    "sel_telegram":       (True, None, None, "Messages ACHAT et VENTE du 🎯 TOP sur Telegram", "Telegram"),
    "antirug_telegram":   (True, None, None, "Messages 🛡 ANTI-RUG sur Telegram (pas acheté, terminé, « trop jeune » rattrapé)", "Telegram"),
    "achat_refus_telegram": (True, None, None, "Messages ⏭ du robot d'achat quand il n'achète pas (trop tard, limite…)", "Telegram"),
    "tg_tests_detail":    (False, None, None, "Messages de test un par un sur Telegram (sinon : un seul résumé par heure)", "Telegram"),
    "tg_resume_min":      (60, 15, 240, "Résumé des tests sur Telegram toutes les … minutes", "Telegram"),
    "eteint_actuelle":     (True, None, None, "Éteindre le wallet 1️⃣ Actuelle (il n'achète plus, ses anciens achats restent visibles)", "🏆 Tri des wallets"),
    "eteint_x1_13":        (True, None, None, "Éteindre le wallet 2️⃣ Revente ×1 dès ×1,3 (il n'achète plus, ses anciens achats restent visibles)", "🏆 Tri des wallets"),
    "eteint_x1_15":        (False, None, None, "Éteindre le wallet 3️⃣ Revente ×1 dès ×1,5 (il n'achète plus, ses anciens achats restent visibles)", "🏆 Tri des wallets"),
    "eteint_temps1h":      (False, None, None, "Éteindre le wallet 4️⃣ Actuelle + sortie 1 h (il n'achète plus, ses anciens achats restent visibles)", "🏆 Tri des wallets"),
    "eteint_x2_2h":        (False, None, None, "Éteindre le wallet 5️⃣ Tout à ×2 + sortie 2 h (il n'achète plus, ses anciens achats restent visibles)", "🏆 Tri des wallets"),
    "eteint_petits":       (True, None, None, "Éteindre le wallet 6️⃣ Petits gains ×1,3 (il n'achète plus, ses anciens achats restent visibles)", "🏆 Tri des wallets"),
    "eteint_x15_1h":       (True, None, None, "Éteindre le wallet 7️⃣ Tout à ×1,5 + sortie 1 h (il n'achète plus, ses anciens achats restent visibles)", "🏆 Tri des wallets"),
    "methodes_telegram":  (True, None, None, "Messages Telegram des 7 wallets fictifs (achats, ventes, et classement quand ils ont tout revendu)", "Entraînement et achat"),
    "entr_mise":          (5, 0.5, 1000, "Mise fictive par alerte (€)", "Entraînement et achat"),
    "entr_frais_pct":     (2, 0, 50, "Frais simulés par achat ou vente (% : échange + glissement de prix)", "Entraînement et achat"),
    "entr_frais_fixe":    (0.05, 0, 5, "Frais fixes simulés par opération (€, frais du réseau Solana)", "Entraînement et achat"),
    "test_capital":       (1, 0.1, 1000, "Wallets de test (1️⃣–7️⃣ et ⏩) : capital fictif de départ de chacun (SOL)", "Entraînement et achat"),
    "test_mise":          (0.05, 0.001, 100, "Wallets de test 1️⃣–7️⃣ : mise par alerte, comptée en SOL", "Entraînement et achat"),
    "achat_actif":        (True, None, None, "Robot d'achat actif (décoché = plus aucun achat ; les ventes automatiques continuent)", "Robot d'achat (ton wallet)"),
    "achat_reel":         (False, None, None, "Mode RÉEL : achète vraiment avec les SOL du wallet (décoché = simulation, aucun ordre envoyé)", "Robot d'achat (ton wallet)"),
    "depart_t":           (1797647940, 0, 4000000000, "Nouveau départ : l'application compte les gains à partir de ce moment (heure unix)", "Affichage"),
    "achat_capital_fictif": (1, 0.1, 1000, "Capital de départ du wallet fictif, pour voir le solde (SOL)", "Robot d'achat (ton wallet)"),
    "achat_mise_sol":     (0.05, 0.01, 2, "Mise par achat (SOL)", "Robot d'achat (ton wallet)"),
    "achat_top":          (True, None, None, "🎯 Acheter comme le wallet TOP ⭐ (seulement les tokens les mieux notés) — décoché = acheter les alertes des catégories ci-dessous", "Robot d'achat (ton wallet)"),
    "achat_max_ouverts":  (5, 1, 50, "Nombre maximum de tokens gardés en même temps", "Robot d'achat (ton wallet)"),
    "achat_lance":        (True, None, None, "Acheter les alertes « lancé »", "Robot d'achat (ton wallet)"),
    "achat_reveil":       (False, None, None, "Acheter les alertes « réveil »", "Robot d'achat (ton wallet)"),
    "achat_tot":          (False, None, None, "Acheter les alertes « tôt » (moins de 100 k$)", "Robot d'achat (ton wallet)"),
    "achat_max_jour":     (1000, 1, 1000, "Nombre maximum d'achats par jour (1000 = pas de limite)", "Robot d'achat (ton wallet)"),
    "achat_perte_max_jour": (0.5, 0.01, 100, "Arrêt des achats jusqu'au lendemain après cette perte dans la journée (SOL)", "Robot d'achat (ton wallet)"),
    "achat_slippage":     (15, 0.5, 50, "Écart de prix maximum accepté à l'achat et à la vente (%)", "Robot d'achat (ton wallet)"),
    "achat_ecart_max":    (20, 1, 500, "Pas d'achat si le vrai prix a déjà monté de plus de (%) depuis que le token a été choisi (trop tard)", "Robot d'achat (ton wallet)"),
    "achat_impact_max":   (5, 0.1, 50, "Pas d'achat si notre achat ferait bouger le prix de plus de (%)", "Robot d'achat (ton wallet)"),
    "bouton_achat":       (True, None, None, "Bouton « Acheter sur Jupiter » sous chaque alerte (chacun avec son propre wallet)", "Entraînement et achat"),
}

def defauts():
    return {k: v[0] for k, v in SCHEMA.items()}

# Tri du 18/12 (demande du patron) : on garde 🎯 TOP + les 3 meilleures facons de revendre (3, 4, 5) ;
# 1, 2, 6, 7 « pas rentables » (eteints, gardes pour memoire) ; wallets test des autres sources en pause.
TRI_1812 = {"eteint_actuelle": True, "eteint_x1_13": True, "eteint_petits": True, "eteint_x15_1h": True,
            "tot_7": False, "radar_7": False, "precoce_wallet": False}

def lire():
    cfg = defauts()
    try:
        with open(FICHIER) as f:
            brut = json.load(f)
        cfg.update({k: v for k, v in brut.items() if k in SCHEMA})
        if not brut.get("_mc5m"):   # une seule fois : le patron veut plafonner a 5 M$ (16/12)
            for k in ("lance_mc_max", "reveil_mc_max"):
                cfg[k] = min(cfg[k], 5000000)
            try:
                brut.update({k: cfg[k] for k in ("lance_mc_max", "reveil_mc_max")}, _mc5m=True)
                with open(FICHIER + ".tmp", "w") as f:
                    json.dump(brut, f, ensure_ascii=False, indent=1)
                os.replace(FICHIER + ".tmp", FICHIER)
            except OSError:
                pass
        if not brut.get("_lance200k"):   # une seule fois : le patron veut des « lance » plus tot (16/12)
            NOUV = {"lance_mc_min": 200000, "lance_vol_min": 130000, "lance_tx_min": 1300, "lance_age_max_h": 168}
            cfg.update(NOUV)
            try:
                brut.update(NOUV, _mc5m=True, _lance200k=True)
                with open(FICHIER + ".tmp", "w") as f:
                    json.dump(brut, f, ensure_ascii=False, indent=1)
                os.replace(FICHIER + ".tmp", FICHIER)
            except OSError:
                pass
        if not brut.get("_precoce100k"):   # une seule fois : test « entrer plus tot » a 100 k$ (17/12)
            NOUV = {"precoce_mc_min": 100000, "precoce_vol_min": 60000, "precoce_tx_min": 600}
            cfg.update(NOUV)
            try:
                brut.update(NOUV, _mc5m=True, _lance200k=True, _precoce100k=True)
                with open(FICHIER + ".tmp", "w") as f:
                    json.dump(brut, f, ensure_ascii=False, indent=1)
                os.replace(FICHIER + ".tmp", FICHIER)
            except OSError:
                pass
        if not brut.get("_illim1812"):   # une seule fois : plus de limite d'achats par jour (demande du 18/12)
            cfg["achat_max_jour"] = 1000
            try:
                brut.update(achat_max_jour=1000, _illim1812=True)
                with open(FICHIER + ".tmp", "w") as f:
                    json.dump(brut, f, ensure_ascii=False, indent=1)
                os.replace(FICHIER + ".tmp", FICHIER)
            except OSError:
                pass
        if not brut.get("_mise1912"):   # une seule fois : le robot mise comme la strategie, 0,1 SOL (demande du 19/12)
            cfg["achat_mise_sol"] = 0.1
            try:
                brut.update(achat_mise_sol=0.1, _mise1912=True)
                with open(FICHIER + ".tmp", "w") as f:
                    json.dump(brut, f, ensure_ascii=False, indent=1)
                os.replace(FICHIER + ".tmp", FICHIER)
            except OSError:
                pass
        if not brut.get("_tg2012"):   # une seule fois : tri des messages Telegram (demande du 20/12) ; mises a jour et alertes gardees
            NOUV = {"sortie_actif": False, "veille_telegram": False, "tendance_telegram": False, "methodes_telegram": False,
                    "gardien_actif": False, "entr_actif": False, "tg_resume_actif": False, "sel_telegram": False,
                    "antirug_telegram": False, "achat_refus_telegram": False}
            cfg.update(NOUV)
            try:
                brut.update(NOUV, _tg2012=True)
                with open(FICHIER + ".tmp", "w") as f:
                    json.dump(brut, f, ensure_ascii=False, indent=1)
                os.replace(FICHIER + ".tmp", FICHIER)
            except OSError:
                pass
        if not brut.get("_tri1812"):   # une seule fois : tri du 18/12, on garde TOP + les methodes 3, 4, 5
            NOUV = dict(TRI_1812)
            cfg.update(NOUV)
            try:
                brut.update(NOUV, _mc5m=True, _lance200k=True, _precoce100k=True, _tri1812=True)
                with open(FICHIER + ".tmp", "w") as f:
                    json.dump(brut, f, ensure_ascii=False, indent=1)
                os.replace(FICHIER + ".tmp", FICHIER)
            except OSError:
                pass
    except (FileNotFoundError, ValueError):
        pass
    return cfg

def valider(donnees):
    """Renvoie (reglages propres, erreurs). Ne garde que les cles connues, dans les bornes."""
    cfg, erreurs = lire(), []
    for k, v in donnees.items():
        if k not in SCHEMA:
            continue
        defaut, mini, maxi, libelle, groupe = SCHEMA[k]
        libelle = f"{groupe} — {libelle}"
        if isinstance(defaut, bool):
            cfg[k] = bool(v)
            continue
        try:
            n = float(v)
        except (TypeError, ValueError):
            erreurs.append(f"{libelle} : nombre attendu")
            continue
        if n < mini or n > maxi:
            erreurs.append(f"{libelle} : entre {mini:g} et {maxi:g}")
            continue
        cfg[k] = int(n) if isinstance(defaut, int) and n == int(n) else n
    if cfg["tot_mc_min"] >= cfg["tot_mc_max"]:
        erreurs.append("Tokens tôt : le market cap minimum doit être inférieur au maximum")
    if cfg["lance_mc_min"] >= cfg["lance_mc_max"]:
        erreurs.append("Tokens lancés : le market cap minimum doit être inférieur au maximum")
    if cfg["reveil_mc_min"] >= cfg["reveil_mc_max"]:
        erreurs.append("Réveil : le market cap minimum doit être inférieur au maximum")
    return cfg, erreurs

def enregistrer(cfg):
    with open(FICHIER + ".tmp", "w") as f:
        json.dump(dict(cfg, _mc5m=True, _lance200k=True, _precoce100k=True, _tri1812=True, _illim1812=True, _mise1912=True), f, indent=1)
    os.replace(FICHIER + ".tmp", FICHIER)
