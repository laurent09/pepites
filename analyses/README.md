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
