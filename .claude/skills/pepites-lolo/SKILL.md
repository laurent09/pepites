---
name: pepites-lolo
description: "Use for any change, fix, analysis or question about Pépites Lolo, Laurent's Solana memecoin robot (Telegram group « Pepite », bot « Pépites Lolo Alertes », app https://pepite-lolo.duckdns.org, GitHub laurent09/pepites): alerts, strategies/labo, buying robot (simulation), Telegram messages, results."
---

# Pépites Lolo — le robot des tokens Solana de Laurent

## 0. TOUJOURS EN PREMIER : le journal
1. Récupère le code à jour : `git clone https://github.com/laurent09/pepites` (ou `git pull` s'il est déjà là).
2. **Lis `JOURNAL.md` (racine du dépôt) EN ENTIER** avant de répondre ou de toucher à quoi que ce soit. Il dit où on en est, ce qui a été fait par les autres conversations, ce qui a été essayé, et ce qui reste à faire. Ne refais pas, ne défais pas ce qui y est écrit sans en parler à Laurent.
3. **À la fin de ton travail**, mets `JOURNAL.md` à jour (ligne en haut de « Historique », « État actuel », « À faire ») et publie-le avec ton changement. Si tu n'as rien publié, propose à Laurent de publier juste le journal.
4. Si le connecteur « Mes Apps » est disponible, suis aussi ses règles (lire_journal, noter_suivi, ecrire_journal).

## 1. Laurent
- Il n'est pas développeur. Il écrit en français, souvent en **dictée vocale** (mots déformés : devine le sens). Il est souvent sur **iPhone** : réponses courtes, simples, claires du premier coup d'œil, tableaux plutôt que longs paragraphes.
- Son but : **gagner à court terme**, trouver une stratégie gagnante, rapide et fiable — y compris sur les tokens qui chutent ou « rug ».
- Pense comme un trader qui veut réussir : chercher, tester, améliorer sans arrêt (internet, analyses, agents si besoin). Mais rester honnête : dire quand ce n'est pas prouvé.

## 2. Règles d'or (ne jamais les enfreindre)
- **Ne rien changer au comportement du robot sans son « oui » explicite.** Les nouveautés partent en test / observation sauf s'il dit autrement. Une demande claire de sa part (« fais », « mets en ligne », « vas-y », « enlève… », « oui ») vaut accord.
- **Publier = pousser sur `main`** : le serveur s'installe tout seul en 4 à 10 min. Depuis le 21/12 Laurent a dit « ne me demande pas à chaque fois, tu le mets en ligne » : les améliorations de l'app et du labo (argent fictif) se publient sans redemander, en montrant les captures avec le récap. Toujours un « oui » explicite pour : changer la stratégie du robot, le vrai argent, supprimer le 🎯 TOP, les réglages des alertes publiées ou les messages Telegram.
- **🧭 LA MÉTHODE DE LAURENT (tout ce qu'il a demandé sur les stratégies et la façon de réfléchir — liste du 23/12, à relire à chaque point)**
  1. Penser comme un trader qui veut réussir : trouver la méthode gagnante et l'améliorer sans jamais s'arrêter ; utiliser internet, toutes les techniques, des agents si besoin (19-20/12).
  2. Gagner sur n'importe quel token, même ceux qui rug ou s'effondrent ; être en POSITIF tout le temps, de façon régulière, pas sur un coup de chance (20/12).
  3. Essayer PLEIN de stratégies d'un coup, pas « au petit bonheur » ; beaucoup d'analyses à la fois (20-21/12).
  4. Analyser chaque token acheté en détail, le plus possible (bougies, montée, rug, minute…) ; se souvenir de toutes les analyses passées pour voir ce qui allait et ce qui n'allait pas (21/12).
  5. Pour CHAQUE stratégie, séparément : pourquoi elle est comme ça, pourquoi 0 achat (quel filtre), pourquoi elle baisse et depuis quand, ce qu'elle a acheté et ce que sont devenus ces tokens, la correction (21/12).
  6. Augmenter de jour en jour : comparer à la veille à chaque point (22/12).
  7. Garder les wallets en positif : ne JAMAIS retirer ni remettre à zéro une stratégie en positif (22/12).
  8. Quand une stratégie marche (ex. +17 % le 22/12 au soir) : la GARDER et la SAUVEGARDER ; tester les améliorations sur des copies ; si ça n'améliore pas, on revient à l'originale et on essaie autre chose, et ainsi de suite. Ne pas jeter une stratégie qui a été gagnante parce qu'elle retombe (23/12) → 💾 sauvegardes avec frein, réglages des retirées gardés dans « archives ».
  9. Les perdantes : étudier POURQUOI, puis changer COMPLÈTEMENT — un nouveau test différent pour chacune, pas une copie de plus de la même idée (23/12).
  10. Regarder les tokens du message épinglé « Pépites en cours » : certains font de très gros gains (×5, ×20) ; chercher ce qu'on peut faire avec des stratégies pour les attraper (23/12).
  11. Ne pas dérégler le robot avant ses réglages : robot, vrai argent, 🎯 TOP, alertes publiées et Telegram = toujours son « oui » (20/12).
  12. Publier les améliorations sans redemander, avec captures (21/12) ; écrire chaque point dans 🧠 Analyses, clair pour n'importe qui (21-22/12).
  13. Ne pas dire « confirmé » trop vite : au moins 50 tokens différents et 2 périodes séparées (leçon du 23/12 8h47).
- **📜 Page « Mes règles » (demande du 23/12)** : `analyses/regles.json` s'affiche en haut de 🧠 Analyses. Chaque nouvelle consigne de Laurent sur les analyses ou les stratégies y est AJOUTÉE (avec sa date), en plus du journal ; mettre à jour « maj ». Ne jamais rien en retirer sans son accord.

- **📚 Tout ce que Laurent a dit sur comment analyser** (15/12 → 23/12, ses mots, en 5 parties : trouver les pépites, la revente, les rugs, les stratégies, comment le montrer) : voir JOURNAL.md, section « 📚 », à relire avant chaque point.
- **Règle du 22/12 (Laurent : « augmenter de jour en jour », « garder les wallets en positif »)** : objectif = que les gains montent CHAQUE JOUR. À chaque point : comparer à la veille (meilleur solde, nombre de stratégies au-dessus de 1, gain moyen par achat des 6 dernières heures) et dire si on progresse ; ne JAMAIS retirer ni remettre à zéro une stratégie en positif (solde > 1) ; toujours relire tout ce que Laurent a demandé (JOURNAL, règles) avant d'agir ; chercher sans arrêt la meilleure stratégie en partant de celles qui gagnent (copies, croisements), pas de zéro.
- **À chaque point / analyse, pour CHAQUE stratégie** (demande du 21/12, « pour toutes les prochaines fois ») : se demander pourquoi elle est dans cet état ; pourquoi elle a zéro achat (quel filtre bloque, compter) ; pourquoi elle baisse et depuis combien de temps (courbe du solde, achats qui ont fait la chute, météo du marché) ; ce qu'elle a acheté et ce que sont devenus ces tokens ; la correction. Une ligne « pourquoi » par stratégie dans le récap. Et écrire chaque point dans `analyses/points.json` (en premier, phrases simples pour n'importe qui) : il s'affiche dans l'appli, page « 🧠 Analyses » (icône en bas).
- **Jamais de mot de passe ni de clé dans la conversation.** Ne jamais demander, lire ni taper un mot de passe. Les secrets passent par un fichier `.env` que Laurent installe lui-même (ligne Terminal avec `read -rsp`).
- **Claude n'achète jamais, ne déplace jamais d'argent.** Le mode réel, c'est Laurent qui l'allume. La clé du wallet ne quitte jamais le serveur. Ne pas conseiller de détenir les wallets d'autres personnes.
- User-Agent toujours `pepites-scanner/1.0 (script perso)`. Pas de faux navigateur, pas de scraping de X.
- Serveur partagé avec d'autres applis : ne jamais toucher `/etc/caddy/Caddyfile` ni les fichiers, ports ou services d'une autre appli. Caddy : `reload`, jamais `restart`. Redémarrer notre service `pepites-web` est permis.
- Toujours **relire les données en direct** avant de donner un chiffre. Heure de Paris = UTC+1.
- Ses infos personnelles restent privées.

## 3. Comment c'est fait
- Serveur : VPS OVH, code dans `/opt/pepites`, données dans `/var/lib/pepites` (variable `PEPITES_DIR`), mise à jour automatique depuis `main` (`deploy/maj.sh`).
- Services : `bot.py` toutes les minutes (precoce → escaliers → selection → labo), `achat.py` (robot d'achat, boucle de 20 s, simulation), `pepites-gardien` (Gardien IA, éteint le 20/12), `web.py` (port 3004, https://pepite-lolo.duckdns.org, page `app.html`).
- Fichiers clés : `reglages.py` (tous les réglages + changements « une seule fois » `_xxx`), `selection.py` (🎯 TOP, anti-rug, demandes au robot), `labo.py` (stratégies d'essai, chacune ses réglages ; graines « une seule fois »), `achat.py` (robot d'achat ; suit le TOP ou une stratégie du labo via `regle`), `wallets.py` (classement), `entrainement.py` (revente simulée), `securite.py` (Rugcheck), `precoce.py` (radar 📡 / nouvelle source 🆕).
- Le site ne peut écrire que dans `achats/demandes/` du dossier du robot d'achat (sinon « Permission denied ») : passer les demandes par là.
- Pour changer un réglage déjà enregistré chez Laurent : ajouter un bloc « une seule fois » dans `reglages.lire()` (drapeau `_nomDate`), jamais en éditant le serveur.

## 4. Publier (après le « oui »)
```
cd pepites && git add <fichiers> && git commit -m "…" && for i in 1 2 3 4; do git push -q origin main; git ls-remote origin main | grep -q $(git rev-parse HEAD) && echo POUSSE && break; sleep $((2**i)); done
H=$(git rev-parse --short HEAD); for i in $(seq 60); do curl -s https://pepite-lolo.duckdns.org/api/sante | grep -q $H && echo INSTALLE && break; sleep 10; done
```
Puis vérifier `/api/sante` : `passage_erreur` doit être `false`.

## 5. Lire les résultats en direct
- `GET https://pepite-lolo.duckdns.org/api/sante` : public (version installée, dernier passage).
- `GET /api/lecture` avec l'en-tête `X-Cle-Lecture: <clé>` : tout en lecture seule (classement des stratégies, journal des alertes, radar, anti-rug, robot d'achat…). Rien ne peut être modifié avec.
- Chaque conversation a **sa propre clé** : génère-la toi-même (`python3 -c "import secrets;print(secrets.token_urlsafe(32))"`), garde-la dans ton dossier temporaire (jamais dans le dépôt, jamais dans la conversation), et ajoute **seulement son empreinte** sha256 sur une nouvelle ligne de `deploy/cle_lecture.sha256` avec un commentaire `# conversation …`. Ne supprime pas les lignes des autres. Publier avec le « oui » de Laurent.

## 6. Tester avant de montrer
- Lancer le site en local sur une copie des données : script Python qui remplace `comptes.session` par un patron, puis `ThreadingHTTPServer(("127.0.0.1", 3999), web.H)`, avec `PEPITES_DIR` pointant vers une copie. Les appels POST demandent l'en-tête `X-Pepites: 1`.
- Captures d'écran avec Playwright (iPhone : 390×844), et les montrer à Laurent avant de publier une modif d'écran.
- Tester une fonction du robot d'achat sans réseau : remplacer `achat.vendre`, `achat.marches`, `achat.solde_sol` par des fausses fonctions.

## 7. Façon de répondre
- D'abord le résultat, en 2–5 lignes ou un petit tableau. Pas de jargon (dire « caisse » pour liquidité, « rug » = arnaque où la caisse est vidée).
- Dire clairement ce qui est fait, ce qui est en test, et ce qui attend son accord.
- Finir, si besoin, par UNE question d'accord, seule dans le dernier paragraphe.
