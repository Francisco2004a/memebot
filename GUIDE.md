# 📱 Guide — MemeBot Pro Multi-Marchés (tout depuis le téléphone)

## Ce que fait le bot
Toutes les 15 minutes, GitHub lance le bot gratuitement sur ses serveurs :
1. il récupère les prix (Kraken pour les cryptos, Yahoo pour les actions, DexScreener pour les memecoins) ;
2. il vérifie les stops et les objectifs des positions ouvertes et vend si besoin ;
3. il cherche de nouvelles entrées qui remplissent **tous** les critères ;
4. il applique les coupe-circuits (−3 % sur la journée, −10 % sur le mois) ;
5. il met à jour le tableau de bord (`README.md`), que tu lis dans l'appli GitHub.

Tout se fait en **argent fictif** (1000 $ au départ, réglable). Aucune clé d'exchange, aucun wallet, aucun risque.

## Coût : 0 €
- GitHub Actions est gratuit et illimité pour un dépôt **public**.
- Si tu veux un dépôt **privé** : 2000 minutes gratuites par mois. Dans ce cas, passe le bot à 30 min : dans `.github/workflows/bot.yml`, remplace `*/15` par `*/30`.
- Toutes les sources de données utilisées sont gratuites et sans clé.

## Suivre le bot
- Ouvre le dépôt dans l'appli GitHub : la page d'accueil **est** le tableau de bord (capital, résultat du mois, positions, raison de chaque achat et de chaque vente, statistiques).
- Optionnel : alertes Telegram à chaque trade + un rapport chaque soir (voir plus bas).

## 🖥 Faire tourner le bot sur le VPS (24 h/24, plus rapide)
Sur le VPS Windows, ouvre PowerShell et tape :
```
[Net.ServicePointManager]::SecurityProtocol=3072
iex(irm github.com/francisco2004a/memebot/raw/main/vps/install.ps1)
```
Le script demande un **token GitHub** (pour que le bot sauvegarde ses résultats) et, si tu veux, tes codes
Telegram. Il installe Python et Git, met le bot dans `C:\memebot` et crée une tâche Windows qui le lance
au démarrage du VPS. Sur le VPS, le bot fait un passage complet toutes les 3 min et, entre deux, surveille
ses memecoins et écoute pump.fun presque en continu (toutes les ~5 s). La boucle GitHub s'arrête d'elle-même
tant que le VPS donne signe de vie ; si le VPS tombe, le gardien la relance. Journal : `C:\memebot\vps.log`.

## Le backtest (vérifier les règles sur l'historique)
Le fichier `backtest/RESULTATS.md` rejoue les règles du bot sur ~2,5 ans (cryptos) et ~4 ans (actions), frais inclus : rendement, pire baisse, % de mois en bénéfice, comparaison avec « acheter et garder ».
Il se relance tout seul chaque dimanche et à chaque modification des règles (`config.yaml`). Pour le lancer à la main : onglet Actions → « Backtest » → Run workflow.

## Les commandes (onglet Actions → « Bot » → Run workflow)
| Action | Effet |
|---|---|
| `run` | lance un passage tout de suite |
| `resume` | lève une pause (drawdown) et réactive les stratégies coupées |
| `reset` | remet le portefeuille fictif à zéro |

## Changer les réglages
Ouvre `config.yaml` → icône crayon → modifie → Commit. Le changement est pris en compte au passage suivant.
Exemples : `capital_depart`, `allocation`, critères d'achat et de vente, liste des cryptos et des ETF.

## Telegram (alertes, graphiques, commandes)
**Configuration** : secrets `TELEGRAM_TOKEN` et `TELEGRAM_CHAT_ID` (Settings → Secrets and variables → Actions).

**Ce que tu reçois automatiquement :**
- chaque achat et chaque vente, avec un **graphique** (bougies, moyennes mobiles, entrée, stop, sortie) et la raison ;
- un **rapport chaque soir** vers 21h (courbe du capital 30 jours, résultats mensuels, positions, statistiques) ; le dimanche c'est le rapport de la semaine ;
- un **bilan le 1er de chaque mois** : mois en bénéfice ou en perte, meilleur et pire trade ;
- les alertes de sécurité : pause pour drawdown, stratégie coupée ;
- les résultats du **backtest** (graphiques vs Bitcoin / S&P 500) et de l'**optimisation**.

**Commandes** (tape `/` dans la conversation avec ton bot) :
| Commande | Effet |
|---|---|
| /statut | capital, résultat du jour et du mois |
| /positions | positions ouvertes et leur P&L |
| /graph | graphique du capital |
| /rapport | rapport complet avec graphiques |
| /backtest | derniers résultats du backtest |
| /pause | plus aucun nouvel achat (les stops continuent de protéger) |
| /reprendre | relance après une pause |
| /aide | liste des commandes |

Le bot lit tes commandes à chaque passage : la réponse arrive en quelques minutes, pas instantanément.

## Cryptos : deux stratégies en concurrence
- `tendance_4h` : croisements de moyennes mobiles sur bougies 4h, stops ATR.
- `tsmom` : momentum multi-horizon (7/14/28/56 jours) en daily, taille selon la volatilité.
L'optimisation mensuelle compare les deux et garde celle qui gagne sur la période de validation (`crypto.mode` dans `config.yaml`).

## 🥇 Or : la méthode du GoldBot, en fictif
Le marché « Or » applique la même méthode que le GoldBot MT5 du VPS (15 % du capital) :
- prix de l'or via PAXG/USD sur Kraken (gratuit), frais simulés comme un CFD or ;
- analyse : tendance H4 et H1, ADX, structure M15, RSI, MACD, pivot du jour, volatilité → **score sur 10** ;
- achat sur un **pullback** vers l'EMA21 en M15 suivi d'une bougie de reprise, si le score atteint 7/10, entre 07h et 19h GMT en semaine ;
- stop sous le creux du pullback (1 à 3 ATR), **moitié vendue à +1R** puis stop à l'entrée, stop suiveur 2 ATR, objectif +3R ;
- sortie après 12 h sans progrès, tout fermé le vendredi 20h GMT.

Différences avec le GoldBot du VPS : acheteur uniquement (pas de vente à découvert en fictif), pas d'effet de levier
(la position ne dépasse jamais le capital or), pas de stratégie de cassure asiatique ni de filtre news.
Comparer les deux te dira si la méthode tient la route avant de passer le VPS en réel.
Réglages : section `or:` de `config.yaml`.

## 🚀 Lancements pump.fun (test)
10 % du capital testent l'achat de tokens pump.fun **quelques secondes après leur création** :
écoute du flux PumpPortal toutes les ~10 s, mise fixe de 3 %, stop −30 %, moitié vendue à +40 %
puis trailing 25 %, jamais plus de 20 min en position. Le retard sur les robots est simulé (+5 % au prix
d'entrée, frais 1,25 %) et un token qui n'échange plus est vendu à moitié prix. C'est un test : s'il perd
sur 30 trades, le bot le coupe tout seul (/reprendre pour le relancer). Réglages : section `lancements:`.

## 🧠 Le cerveau (IA)
Toutes les 30 min, le cerveau relit les résultats des 30 derniers jours, sa mémoire des regrets et son
journal. C'est la boucle principale du bot qui le réveille, parce que GitHub saute très souvent les tâches
programmées.

Il **raisonne tout seul, sans IA extérieure** : il compare le coût de chaque filtre, élargit celui qui lui
fait rater de l'argent, resserre celui qui laisse passer des perdants, reprend les trouvailles de
l'évolution, écrit ses pensées et choisit son humeur et ses couleurs selon ses résultats. Il essaie aussi
l'IA gratuite de GitHub Models en bonus — elle est indisponible sur ce compte (le service répond « OK » à
la place d'une réponse), et ça ne l'empêche pas de tourner. En **mode autonome** (`cerveau.autonomie: true`, argent fictif) elle :
- juge ses expériences passées : après 10 trades, une idée qui n'améliore pas le gain moyen par trade est
  **annulée automatiquement**, sinon elle est **gardée** ;
- lance au plus 2 nouvelles expériences sur une liste fermée de réglages, dans des bornes fixées ;
- choisit le thème de l'appli (couleurs, humeur, titre) et écrit ses pensées.
Tout se voit en direct dans l'onglet **🧠 Cerveau** de l'appli (niveau, réseau, pensées, expériences, journal).
Elle ne touche jamais au code, aux limites de perte globales ni au mode réel. Avec `autonomie: false`, elle
propose seulement, via une pull request à valider.

## 📈 Les courbes des positions
Chaque position ouverte garde sa propre courbe de prix (un point par minute pour les memecoins,
toutes les 15 min pour les actions). Dans **Compte → Positions ouvertes**, tu vois pour chaque
token : la courbe depuis l'achat, le prix d'entrée en pointillés, le **stop** en rouge, l'**objectif**
en vert, le point actuel, et un lien vers le graphique complet sur DexScreener.

La courbe est recopiée dans le trade au moment de la vente : les **fiches** de l'onglet Activité
montrent donc la forme de chaque trade passé.

## 📊 Les statistiques (onglet Compte)
- **Gains et pertes en R** — la répartition des résultats rapportés au risque pris, et la moyenne.
- **Pourquoi il sort** — ce que rapporte ou coûte chaque raison de sortie (stop, trailing, take profit…).
- **Par heure d'entrée** — à quelles heures le bot gagne, et à quelles heures il ferait mieux de dormir.
- **Jour par jour** — un carré par jour sur 35 jours, vert s'il a gagné, rouge s'il a perdu.
- **Export CSV** — tous les trades en un fichier, sans serveur.

## 😴 Sommeil et réveil des stratégies
Une stratégie dont l'espérance devient négative sur 30 trades n'est plus **coupée définitivement** :
elle est mise **en sommeil 12 h**, puis se réveille toute seule et reprend à **50 % de la taille**
normale. Elle retrouve sa taille entière quand son espérance redevient positive. Entre-temps, le
cerveau et l'évolution ont changé ses réglages, donc elle ne refait pas exactement la même chose.
Le tableau « Par marché » affiche « 😴 réveil dans 9 h » ou « ✅ ½ taille ».

Les sécurités globales ne bougent pas : perte du jour > 3 % → plus aucun achat jusqu'au lendemain,
baisse du mois > 10 % → arrêt total avec relance manuelle.

## ⚙️ Le tapis roulant, le screener et le journal (onglet Bots)
- **Le tapis roulant** — les 6 postes que traverse un jeton : Scout (il le repère), Filtre (il élimine
  le bruit), Analyste (il vérifie le contrat), Sniper (il passe l'ordre), Garde (il surveille la
  position), Sortie (il encaisse ou coupe). Chaque poste affiche combien de jetons sont passés et
  quel pourcentage franchit l'étape suivante. Fais glisser le tapis vers la gauche.
- **Le screener** — les 8 meilleurs jetons du dernier scan, notés sur 100. La note dit à quel point
  le jeton remplit **tous** les critères à la fois ; elle ne décide rien toute seule, l'achat exige
  que chacun soit vraiment franchi, d'où le motif de refus affiché à droite.
- **Le journal en direct** — le flux brut, comme une console, avec les étiquettes ACHAT, VENTE,
  SOMMEIL, RÉVEIL colorées.

## 🔎 Il a failli acheter, et le comparatif bitcoin
- **Il a failli acheter** (onglet Compte) : les tokens recalés sur **un seul** critère, et de peu —
  « 28 k$ de liquidité au lieu de 30 k$ demandé ». La mémoire des regrets dira 24 h plus tard si
  le bot a eu raison de les laisser filer.
- **Le bot contre le bitcoin** : la courbe du bot face à « j'achète du bitcoin et je ne touche plus
  à rien ». Le bot enregistre le prix du BTC et du SOL à chaque point de sa courbe, la comparaison
  démarre donc à partir de maintenant.

L'appli se recharge toute seule quand une nouvelle version est publiée, mais seulement si tu ne
l'utilises pas à cet instant et que tu es en haut de la page — sinon elle affiche juste « nouveau »
dans le bandeau. Le bouton **↻ actualiser** force le rechargement.

## 🎛 L'ambiance de l'appli (LOOK)
En bas de l'accueil, un sélecteur **LOOK** change tout l'habillage, comme sur un terminal de trading :
- **NEON** — l'ambiance d'origine, néon sur fond violet.
- **OBSIDIAN** — fond noir, grille de points, police à chasse fixe, accents turquoise.
- **PAPER** — version claire, pour lire en plein jour.
- **CERVEAU** — les couleurs que le cerveau a choisies lui-même (c'est l'ambiance par défaut
  tant qu'il en a choisi une).
Ton choix est gardé sur ton téléphone. En haut de chaque page, un bandeau terminal affiche
l'heure UTC et l'état des marchés (or, actions US, crypto et memecoins 24/7).

Dans **Activité**, chaque trade clos devient une **fiche** : date, marché, pourquoi il est entré,
entrée, sortie, variation, frais, temps passé dans le trade, et un anneau qui montre le **multiple
de R** (le gain rapporté au risque pris, sur une échelle de 3). Sur l'accueil, l'**univers observé**
est une sphère qui tourne : un point par token que le bot a jugé — rayon selon la liquidité, angles
selon l'accélération du volume et la variation sur 1 h, couleur selon sa décision.

## 🧪 La mémoire des regrets (apprendre des trades NON pris)
Le bot ne prend que quelques dizaines de positions, mais il voit passer des milliers de tokens. Chaque refus
est désormais enregistré avec **le filtre exact qui a dit non** et les mesures du moment, puis le bot revient
voir le prix du token à **+1 h, +6 h et +24 h** et simule ce que le trade aurait rendu avec ses vraies règles
de sortie (stop, prise de bénéfice partielle, trailing).

Résultat, visible dans l'onglet 🧠 : pour chaque filtre, un **regret en dollars**.
- `−6 $` en rouge : ce filtre est trop sévère, il nous a coûté de l'argent.
- `+21 $` en vert : ce filtre nous a protégés, il mérite de rester (ou d'être resserré).
La ligne « référence » montre ce qu'ont rendu les tokens vraiment achetés, pour comparer.

Le cerveau reçoit ce tableau à chaque analyse et peut desserrer un filtre qui coûte cher ou resserrer celui
qui laisse passer des perdants — toujours sous forme d'expérience qu'il annule si elle ne marche pas.

Honnêteté : on n'observe que 3 prix par token, donc les mèches entre deux relevés sont invisibles, et le total
en dollars suppose qu'on aurait pu prendre **tous** ces tokens (faux : le capital est limité). C'est un ordre
de grandeur pour comparer les filtres entre eux, pas un gain réel. Fichier : `data/regrets.json`.

## 💤 Le capital qui dort (et celui qui ne dort pas)
Sur 929 $, **42 % seulement sont investis**. Vérification faite, marché par marché :

- **Actions, 400 $** — ce capital ne dort pas du tout : il est investi à 100 % dans XLE et XLV
  depuis le 3 décembre, soit −5,12 $ de latent. Zéro trade clos ne veut pas dire zéro activité,
  c'est une stratégie de tendance lente qui n'a simplement pas encore vendu. Le tableau de bord
  affiche désormais ce latent pour que ces 40 % ne soient plus invisibles.
- **Crypto, 150 $** — là c'est vraiment du liquide. Le filtre de régime (bitcoin au-dessus de sa
  moyenne 200 jours) bloque tout achat. Sur les trois dernières semaines ça a coûté environ 5,91 $,
  mais trois semaines ne jugent pas un filtre fait pour éviter les marchés baissiers.

Plutôt que de trancher à l'intuition, le bot **compte**. Il note chaque jour si le filtre bloque
et où en est le bitcoin, et l'onglet Cerveau affiche ce que ces journées en liquide ont coûté ou
évité, en dollars. Dans quelques mois le chiffre dira s'il faut garder ce filtre ou l'assouplir.

## ⚖️ A-t-il un avantage ? (onglet Cerveau)
Un bot n'a d'intérêt que s'il bat des stratégies qui ne demandent aucun travail. Le bot se compare
donc en permanence à trois références, sur la même période et avec les mêmes frais :
1. **acheter au hasard** parmi les jetons qu'il a vus, avec ses propres règles de sortie ;
2. **garder du bitcoin** et ne plus y toucher ;
3. **ne rien faire** du tout.

Le verdict s'affiche en haut de l'onglet Cerveau, qu'il soit flatteur ou non. **Au 28 décembre il
en bat une sur trois** : il fait jeu égal avec le hasard (−22,2 % contre −22,6 % par trade en
médiane), il perd contre le bitcoin (−1,91 % contre +3,94 %) et il perd contre ne rien faire.

La moyenne est tirée par quelques très gros gains — la médiane dit ce qui arrive au trade
ordinaire, et c'est elle qui tranche. En dessous de 20 trades, aucune conclusion n'est tirée.

## 🎯 Pourquoi le stop ne tenait pas (décembre 2026)
Le stop était réglé à 20 % sur les memecoins, mais la perte moyenne d'un trade perdant valait
**47 %** de la mise. Sur 30 % pour les lancements, elle valait **59 %**. Attribution en dollars
sur les 98 premiers trades :

| cause | $ | trades |
|---|---|---|
| stop respecté — le coût normal du risque | −38,19 | 45 |
| **dépassement catastrophique du stop** | **−27,26** | **21** |
| jeton mort, part du stop | −9,32 | 14 |
| jeton mort, au-delà du stop (sortie à moitié prix) | −7,25 | 14 |
| dépassement léger (latence, slippage) | −6,61 | 24 |
| durée max, trailing | −1,73 | 6 |

Le dépassement catastrophique représentait **42 % de la perte nette totale**. En regardant les
courbes, la cause n'avait rien à voir avec le marché : une position passait de **+54 % à −71 %
en 9 secondes**, une autre de −5,7 % à −66 % **en 1 seconde**. Trois bugs :

1. **Le pool changeait en cours de route.** Un jeton vit sur plusieurs pools à des prix
   différents. Le bot prenait « le plus liquide » à chaque passage : quand la liquidité basculait
   d'un pool à l'autre, il voyait un saut de prix qui n'existait pas et vendait dessus. Il garde
   désormais le pool d'achat tant qu'il existe.
2. **Deux sources pour un même trade.** Les lancements étaient achetés au prix de la courbe de
   bonding PumpPortal et revendus au prix DexScreener. L'écart entre les deux apparaissait comme
   un gain ou une perte instantanée. La salle d'attente n'achète plus qu'à un prix DexScreener,
   la même source que les sorties.
3. **Aucun garde-fou.** Un prix divisé ou multiplié par plus de 5 en un passage est désormais
   traité comme suspect : le bot ne décide rien et attend la confirmation du passage suivant.

## ⏳ La salle d'attente des lancements
Sur 46 lancements pump.fun achetés à la seconde, **15 ont cessé d'être échangés** et sont partis
à moitié prix : un tiers. J'ai cherché un filtre d'entrée qui sauverait la stratégie — market cap
du lancement, achat du créateur — aucun ne marche : toutes les tranches perdent de l'argent.

Le bot n'achète donc plus au moment du lancement. Il note le jeton, **attend 4 minutes**, et ne
l'achète que s'il est **encore échangé** et revenu au moins à son prix de lancement. Un lancement
qui meurt dans les quatre premières minutes ne sera jamais acheté.

`attente_minutes: 0` dans config.yaml ramène l'ancien comportement. Le cerveau peut régler ce délai
(0 à 15 min) et le seuil de hausse exigé, et les annuler si ça ne marche pas mieux.

## 🔬 Le laboratoire (onglet Cerveau)
Chaque trade clos garde la vraie courbe de prix qu'il a vécue. Le laboratoire la **rejoue** avec
d'autres réglages de sortie — stop plus serré, bénéfice partiel plus tard, trailing plus large —
et classe les combinaisons par ce qu'elles auraient rapporté. Sur des données vraies, sans rien
risquer.

Trois précautions, parce qu'un laboratoire qui se ment ne sert à rien :
- **Les mèches invisibles.** La courbe n'a qu'un point par minute. Sans correction, un stop serré
  paraîtrait toujours meilleur, puisqu'on ne voit pas les creux qui l'auraient déclenché. On
  suppose donc entre deux points un creux proportionnel à l'agitation du jeton.
- **Les jetons morts.** Quand un jeton cesse d'être échangé, la position part à moitié prix, quels
  que soient les réglages. Le laboratoire le reproduit, sinon il annoncerait des gains impossibles.
- **Le contrôle.** Chaque bloc affiche ce que le laboratoire prédit *avec les réglages actuels*
  face à ce que le bot a *vraiment* fait. L'écart (une dizaine de points) est sa marge d'erreur :
  compare les lignes entre elles, jamais les valeurs absolues.

Le cerveau lit ce tableau et peut proposer un changement de sortie — mais seulement à partir de
20 trades rejoués, et seulement si le gain dépasse 3 points. En dessous, il regarde sans toucher.

## 🧬 L'évolution (sélection naturelle des réglages)
La mémoire des regrets est aussi un **jeu de données de backtest construit sur du vrai live et gratuit**.
8 « génomes » (des jeux de réglages) s'affrontent dessus : chacun décide s'il aurait acheté chaque token avec
**ses** seuils, puis on simule la sortie avec **ses** règles. Son score est le gain moyen par trade.

À chaque génération (au plus toutes les 6 h, dès 40 observations) : les 3 meilleurs survivent, se croisent et
mutent pour refaire une population de 8, les autres meurent. L'onglet 🧠 montre le champion, ses gènes, la
courbe des scores et l'arbre généalogique (« né de G2-5 × G3-1 »).

Le champion est ensuite **proposé au cerveau comme expérience** (marquée 🧬), que le cerveau teste en vrai
puis annule si ça ne marche pas. La boucle est fermée : observer → rejouer → évoluer → tester → verdict.
Ça marche même si l'IA est indisponible : l'évolution, elle, ne dépend d'aucun service extérieur.

Garde-fous : les gènes restent dans les bornes de `brain.TUNABLE`, un génome doit avoir pris au moins
8 trades sur le jeu de données pour être noté (sinon « ne rien acheter » gagnerait), et rien ne s'applique
sans passer par le cerveau. Fichier : `data/evolution.json`.

## ⚖️ Réallocation automatique
Chaque semaine, le bot regarde les 30 derniers jours : une stratégie qui perd (au moins 5 trades) cède
jusqu'à 20 % de son cash aux stratégies qui gagnent, au prorata de leurs gains (chacune garde au moins 20 $).
Tu reçois le détail sur Telegram. Réglages : section `reallocation:`.

## 🛡 Anti-arnaque memecoins
En plus des contrôles RugCheck et du test d'aller-retour Jupiter, le bot refuse les jetons dont RugCheck
signale un créateur qui a déjà « rug », des portefeuilles d'initiés ou des achats groupés, et il revend une
position en perte dès qu'une vague de ventes arrive (au moins 15 ventes en 5 min, 3 fois plus que d'achats).

## Memecoins : suivi fantôme des filtres
Chaque token vérifié, acheté ou refusé, est re-mesuré 24 h plus tard. Le tableau de bord montre si les tokens refusés s'effondrent plus souvent que ceux achetés : c'est la preuve (ou non) que les filtres protègent vraiment.

## Optimisation automatique (walk-forward)
Le 1er de chaque mois, `Optimisation` teste des dizaines de combinaisons de réglages :
entraînement sur 60 % de l'historique, puis validation sur les 40 % restants, que les réglages n'ont jamais vus.
Les nouveaux réglages ne sont appliqués **que** s'ils battent les actuels sur la validation **et** gagnent de l'argent. Sinon rien ne change.
Rapport : `backtest/OPTIMISATION.md` + message Telegram.

## Les règles de sécurité intégrées
- Risque fixe par trade (1 % du capital du marché) et taille de position calculée à partir du stop
- Positions max : 4 cryptos, 3 ETF, 3 memecoins
- Perte du jour > 3 % → plus d'achats jusqu'au lendemain
- Perte du mois > 10 % → pause totale, relance manuelle (`resume`)
- Stratégie avec une espérance négative après 30 trades → coupée automatiquement
- Frais et slippage simulés sur chaque trade : un résultat sans frais ne compte pas

## Limites (à connaître honnêtement)
- **Aucun gain n'est garanti.** Le bot applique des règles ; il mesure ensuite honnêtement si elles gagnent et coupe celles qui perdent.
- Un passage toutes les 15 min : un memecoin peut s'effondrer entre deux passages, et le stop se déclenche alors plus bas que prévu. C'est simulé tel quel, sans tricher.
- Les actions sont traitées via des ETF (Dual Momentum mensuel) : moins de trades, pas de biais du survivant.
- GitHub peut décaler un passage de quelques minutes aux heures chargées.
- Si un memecoin disparaît (rug), il est compté comme perte totale.

## Avant de passer un jour en argent réel
Attends au moins 1 à 2 mois de résultats fictifs **positifs après frais**, sur un nombre de trades suffisant. Le passage en réel demandera un module dédié (clés API sans droit de retrait, wallet séparé, plafonds), qui n'est volontairement pas inclus dans cette version.

_Les plus-values réelles en crypto et en actions se déclarent aux impôts en France._
