# 🔬 Analyses des tokens

- `fiche_token.py` : fiche complète de chaque token à partir de ses bougies 1 min (entrée, pic et minute du pic, creux, chute après le pic,
  prix à 1/3/5/10/15/30/60/120/180 min, minutes pour toucher ×1,1…×3 et −10/−20/−50 %, rug et sa minute, forme de la montée
  (pente, régularité, bougies vertes, marches, mèches, escalier, vagues, volatilité), volume (5/15/60 min, accélération, minute du pic de volume,
  volume / caisse), contexte au moment où le robot l'a vu (source, note, valeur, caisse, âge, heure, jour, sécurité Rugcheck…),
  et résultat net de plusieurs règles de revente.
- `rapport_fiches.py` : pour chaque mesure connue au moment de l'achat, 5 groupes et leur résultat, vérifié sur les 2 moitiés de la période.
- `sim.py` : simulation d'une règle de revente sur les bougies (revente à la clôture, rug = perte totale, frais 2,5 % par côté).
- Les données (bougies GeckoTerminal) ne sont pas dans le dépôt : elles sont récupérées à chaque analyse.

## Résultats
### 20/12 soir — 1 640 fiches
- Radar + nouvelle source, revente ×1,5 / −20 % / 5 min : +2,3 %/achat (66 % gagnants).
- **Valeur 15-35 k$ ET caisse 20-36 k$ : +14 %/achat, 85 % gagnants, positif sur les 2 moitiés** (546 tokens) ;
  avec ×2 / −20 % / 15 min : +19 %. → stratégies « 💎 Zone 15-35k » installées.
- Valeur > 60 k$ : −8 %/achat. Caisse < 21 k$ : −4 à −7 %. Alertes : −3,5 %.
- Âge au moment où on le voit : 6-18 min = le mieux (+5 %), plus vieux = perte.
- Limite : « rug » détecté à 52 % (règle trop large : à affiner), prix réel d'achat moins bon que la bougie.

### 20/12 21h — point des 6 h
- Radar + nouvelle source coupés en 2 : pump.fun −6,6 %/achat ; autres plateformes +4,5 % ; **autres plateformes, valeur 15-25 k$ : +11,1 %/achat (A +8,6 / B +13,0), 83 % gagnants, n = 707**. Valeur ≥ 25 k$ : perte.
- Hors pump.fun, Rugcheck montre la caisse jamais verrouillée (pool pump_fun_amm ou meteora ouvert par quelqu'un d'autre) → le garde-fou les refusait tous.
- 314 achats réels des stratégies comparés aux bougies : rugs 13 % (−96 %), stop réel ×0,74, « pas d'objectif » (durée) ×1,13 en moyenne, objectif ×1,57.
- Plancher ×1,2 → ×1,1 : +5,4 %/achat sur bougies, mais négatif avec −7 % de glissement → rejeté.

### 21/12 2h — point des 6 h
- Les bougies ne montrent pas les retraits de caisse : la simulation « hors pump.fun 15-25 k$ » (+11 %) était fausse en vrai (💎 Zone à ~0). Sur la base, gros volume = mieux (+21 %) ; en vrai, gros volume = rug (−24 %). → pour ces tokens, seules les mesures sur achats réels comptent.
- Hors pump.fun en vrai (65 achats) : volume < 50 k$ +11 % (n = 38), ≥ 50 k$ −24 % (n = 27). Petit échantillon : à confirmer.

### 21/12 8h — point des 6 h (381 achats réels, frais compris)
- Tout : −5,6 %/achat. Volume/valeur ≥ 2 : −21,8 % (A −25,8 / B −17,7, n = 102). < 2 : +0,3 %. < 1 : +1,2 % (n = 215).
- Rugs : volume/valeur ≥ 2 → 30-38 % ; < 2 → 7-9 %. Échange moyen 100-200 $ → 45 %. Hors pump.fun 19 % vs pump.fun 9 %.
- Hors pump.fun + volume/valeur < 2 : +3,4 % (A +5,9 / B +0,8, n = 137).

### 24/12 8h47 — confirmé : grosses transactions + garde-fou
- Avec garde-fou, par token : ≥ 100 $/tx 61 tokens +5,2 % (2 rugs), 50-100 $ −0,8 %, < 50 $ −14 %. Sans garde-fou ≥ 100 $ : 75 achats, 20 rugs.

### 24/12 2h47 — grosses transactions : règle la plus solide
- 269 tokens achetés par le labo, par token : $/tx < 20 : −13,2 % (12 rugs) ; 20-50 : −14,2 % (10) ; 50-100 : −1,6 % (0) ; ≥ 100 : **+5,3 % (54 tokens, 0 rug, +6,2 % / +3,7 %)**.

### 23/12 20h47 — 💎 grosses transactions en tête
- 15h-21h : 584 achats, 70 tokens, −9,5 %/achat. 💎 tx ≥ 100 $ 1,154 / ≥ 200 $ 1,099 / ≥ 50 $ 1,065 (revente ×1,5 5 min) ; même filtre en « laisse courir » 0,707.
- 📌 : gros gains la 1re heure, puis rachats sur remontées de 10-15 % → stops (−20 %). 🚀 Alertes 0,47-0,82.

### 23/12 14h47 — 📌 et « N min ou laisse courir »
- 9h-15h : 108 achats, 14 tokens, −5,0 %/achat, −5,6 %/token. Pièges VAR, CSM ($/tx = 1) : −97 % chez 🚀 laisse courir, −5 % chez l'original revendu à 5 min.
- $/tx ≥ 100 : 40 tokens depuis 11h mais mc ≈ 16 k$ (pré-migration), refusés par le garde-fou → 💎 0 achat.

### 23/12 8h47 — 🕰 invalidé hors échantillon
- 3h-9h : 139 achats, 17 tokens, −23,1 %/achat ; RESONODE, Clint, UNKNOWNINU, GDOG, JOE, BEAN (mc 40-67k, repérés 12-18 min) : stops pour 14-17 stratégies chacun.
- Coupure 22/12 21h : vu ≥ 9 & ≥ 5 $/tx +6,8 % (n 360, 46 tok) → −18,9 % (n 224, 17 tok) ; mc ≥ 100k −2,5 % → −2,2 % ; acheteurs ≥ 70 % +0,2 % → −1,6 %.
- Leçon : effectif en tokens distincts trop faible + achats corrélés entre stratégies. Exiger ≥ 50 tokens distincts et 2 périodes séparées.

### 23/12 2h47 — point des 6 h : les 🕰 achètent des tokens endormis
- 21h-3h : 182 achats, 29 tokens, −9,8 %/achat, 2 rugs (repérés < 3 min).
- 🕰 (262 achats, ≈ 35 tokens) : −4,1 % ; sorties : pas monté 74 % (−3,6 %, ×1,02), objectif 8 % (+50 %), stop 18 % (−29 %), rug 0.
- Dans 🕰 : rien de solide par âge, valeur, $/tx ; volume/valeur ≥ 1,5 +4,6 % (A +13 / B −3,8, n = 84) à suivre.

### 22/12 20h47 — point des 6 h : 🕰 confirmé
- 15h-21h : 391 achats, 63 tokens, −14,1 %/achat ; rugs à partir de 16h37, tous repérés à < 6 min.
- 1 904 achats (20/12-22/12), tiers dans le temps : tout −11,5 % ; repéré < 9 min −17,4 % (rugs 20 %) ; ≥ 9 min +3,3 % (+6,6/+3,6/−0,3, rugs 1 %) ; ≥ 9 min & ≥ 5 $/tx +8,1 % (+15,6/+7,7/+1,1, rugs 0 %, n = 346, 45 tokens) ; stratégies 🕰 +4,1 % (0 rug, 124 achats).
- Soir 16-24h : < 9 min −21,4 %, ≥ 9 min +6,8 %. 🌙 (3h-18h) ne protège pas : rugs dès 16h37.

### 22/12 14h47 — point des 6 h
- 9h-15h : 172 achats, 25 tokens, −1,4 %/achat, 5 rugs (2 à 1 $/tx). Gagnants souvent plus vieux (1,5-5 h) ou plus gros (59-347 k$).
- 🕰 (age_vu_min 9) : 5 versions entre 1,003 et 1,107 ; 🛒 Acheteurs ≥ 60 % · élan 1,183 (30 achats, 19 gagnants).

### 22/12 8h47 — point des 6 h : l'heure
- 3h-9h : 146 achats, 23 tokens, 0 rug, +2,7 %/achat.
- 🕰 hors échantillon (depuis 3h) : repéré < 9 min +9,2 % (71) ; ≥ 9 min −1,2 % (69) ; 0 rug → non confirmée (l'effet d'hier venait des rugs du soir).
- 1 350 achats par tranche de 3 h (Paris) : rugs 20/12 21h-3h = 60 ; 21/12 15h-18h = 20 ; 18h-21h = 72 ; 21h-24h = 52 ; 3h-15h = 1. Résultat 18h-3h ≈ −13 à −21 %/achat ; 3h-9h ≈ +4 à +14 %.

### 22/12 2h47 — point des 6 h : l'âge au moment où on repère le token
- 1 042 achats du labo (208 tokens) : −13,4 %/achat, 17 % de rugs.
- Âge au premier repérage : < 3 min −19 % ; 3-9 min −18 % ; 9-30 min +9 % ; 30 min-3 h +8 % ; > 3 h +5 %. ≥ 9 min : +7,8 % (A +11,7 / B +3,8, n = 204, 33 tokens, rugs 2 %).
- Caisse ≥ 15 k$ : −2,9 % (rugs 5 %) ; < 10,5 k$ : −24 %. Valeur ≥ 60 k$ : −2 %.
- 🧾 (≥ 5 $/tx) contre originaux depuis 21h : −3,29 SOL / 33 rugs contre −4,67 / 65. Rugs de la nuit à 30-40 $/tx (GOGE, Kabochan, RUBY, LOOM) : le filtre ne les voit pas.
- ×3 / 1 h : pire revente sur ces tokens.

### 21/12 20h47 — point des 6 h : la fausse activité
- Pertes du soir = surtout 5 rugs à ×0,04 achetés par 10-16 stratégies chacun (Anthropic ×2, NISEAI, Santa Claus, SANTAMUS, CATCORE).
- Signature : valeur ≈ 30 k$, caisse ≈ 10 k$, milliers de transactions de ≈ 1 $ (volume 24 h / nb de transactions).
- 2 915 tokens vus : taille moyenne < 2 $ → 98 % rug ; 2-5 $ → 99 % ; 5-10 $ → 69 % ; 10-30 $ → 50 % ; 30-100 $ → 29 % ; > 100 $ → 13 %.
- 611 achats du labo : < 5 $ = −28,8 %/achat (235 achats, 75 rugs) ; 5-30 $ = +9,9 % ; 30-100 $ = −11,6 % ; > 100 $ = +1,1 %.
- Sans les < 5 $, 15 stratégies passent en positif (Rugcheck·volume sain +31 %, Âge 30 min-2 h +25 %, Tous âges ×3 1 h +22 %…). → filtre tx_usd_min = 5 testé en copie 🧾.
- Météo : 46 à 69/100 entre 16h et 20h30 ; pas encore assez d'achats pour lier météo et résultat.

### 21/12 14h — point des 6 h (61 tokens réellement achetés, bougies 1 min)
- Frais réels ≈ 6 % aller-retour. Prix réel à la revente ≈ bougie (médiane 0,99).
- Grille objectif × stop × durée (crash d'un coup = sortie au fond, rugs réels comptés) : meilleure +1,2 % (×3, sans stop, 3 min ; A +3,6 / B −1,1) → rien de solide. Le choix des tokens compte plus que la revente.
- Élan avant achat (bougies vertes sur les 5 min d'avant) : 5/5 = le seul groupe positif sur les 2 règles testées (petit échantillon). Grosse base (971 tokens, achat 1 min après) : 5/5 vertes ×1,5/−20/5 +1,3 % (A et B +1,3) ; ×3/−10/60 très positif mais gonflé par les tokens hors pump.fun (rugs invisibles sur les bougies) → pump.fun 5/5 : −8,8 % / +2,3 %.
