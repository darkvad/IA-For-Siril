---
name: siril-ghs-iterative
description: Étirement non-linéaire itératif contrôlé par Generalized Hyperbolic Stretch (GHS) en boucle fermée avec carte de référence autostretch et révélation des faibles signaux dans Siril MCP.
---

# Skill : Étirement Non-Linéaire Itératif (GHS)

## Règles Impératives
1. **Interdiction de contourner le GHS :** N'utilise **jamais** `asinh`, `modasinh` ou `autoghs` pour l'étirement principal de l'image ou de la nébuleuse. Utilise exclusivement `ght` par paliers successifs.
2. **Exécution atomique par palier (`siril-cli` sans état) :** Chaque palier doit s'exécuter dans un **seul appel `run_siril`** contenant `load <entrée>.fit` → `ght ...` (et éventuellement `linstretch ...`) → `save <sortie>`.
3. **Recalcul systématique des statistiques :** Appelle `image_stats` avant **chaque** palier pour calculer le point de symétrie `SP` à partir des valeurs réelles de l'image courante. N'utilise **jamais** une valeur fixe inventée (comme `SP = 0.003`).
4. **Plancher minimum bloquant (Anti-Sous-Étirement) :** À la fin de la boucle GHS, **`median` DOIT impérativement être `>= 0.035`** (cible idéale : `0.060`–`0.085` sur `Ha` / couches à grandes draperies, `0.035`–`0.055` sur `OIII`/`SII`). Il est **strictement interdit** de valider ou d'enregistrer un fichier final `*_stretched.fit` dont `median < 0.035` ou `p99 - p1 < 0.15`.
**Cibles sans nébulosité étendue (amas d'étoiles, galaxies à noyau compact) :** sur ces cibles, >99% du cadre est du fond de ciel. Le critère `p99 - p1 >= 0.15` est conçu pour révéler des draperies nébuleuses et est inatteignable sans pousser le fond au-dessus du plafond `0.088` (fond gris). Pour ce type de cible, **le plafond de fond indicatif (`median <= 0.088`) peut être dépassé jusqu'à ~0.17 sur amas ouvert si le rendu visuel est satisfaisant** sur `p99 - p1 >= 0.15` : accepter un `p99 - p1` inférieur à `0.15` si le `median` reste dans `0.035–0.088` et qu'aucun écrasement de pied n'apparaît (`frac_zero <= 0.0005`).
5. **Chemins de fichier avec `workdir` :** Quand `workdir` est défini dans `run_siril`, les arguments `load` et les noms d'entrée doivent être des **noms de fichiers nus** (ex. `stack_L_denoise.fits`), jamais des chemins relatifs incluant le `workdir` (ex. `stacks_aligned/stack_L_denoise.fits`). Siril résout les chemins par rapport à `workdir` ; préfixer avec le dossier provoque une erreur "fichier non trouvé".
6. **Extension de fichier `.fits` obligatoire :** Siril enregistre systématiquement en `.fits` (jamais `.fit`). Avant chaque `load`, vérifier l'extension réelle sur le disque. Utiliser `.fits` partout, jamais `.fit`.
7. **Exécution séquentielle des jobs Siril :** Un seul appel `run_siril` à la fois. Des appels en parallèle provoquent une mise en pause du serveur MCP Siril (~33–47 s). Attendre la fin de chaque job (via `job_status`) avant de lancer le suivant.
8. **Extension variable de `split` :** La commande `split` peut produire des fichiers en `.fits` ou en `.fit` de façon non déterministe. Avant de `load` un canal issu de `split`, vérifier l'extension réelle sur le disque.
9. **Chemins absolus pour `preview` :** La commande MCP `preview` résout les noms de fichiers à la **racine du workspace** (`C:\Astro\workspace\`), **pas** par rapport au `workdir` de `run_siril`. Toujours passer un **chemin absolu complet** (ex. `C:/Astro/workspace/NGC869/stacks_aligned/image.fits`) à `preview(file=...)` ; un nom de fichier seul provoque une erreur "Fichier introuvable". Pour évaluer une image déjà étirée (non-linéaire), utiliser systématiquement `stretch="none"` ; le mode `stretch="auto"` ré-étire artificiellement, amplifie le bruit et les dégradés, et fausse totalement le jugement. Réserver `auto` à la Phase 0 sur images linéaires uniquement.
10. **Preview sans autostretch sur images étirées (obligatoire) :** Toute image déjà étirée (après un palier GHS, après Phos, ou toute image non-linéaire) doit impérativement être jugée avec `preview(stretch="none")`. L'utilisation de `preview(stretch="auto")` sur une image déjà étirée est **interdite** car elle ré-étire artificiellement le bruit et les dégradés, faussant totalement le diagnostic du fond et du bruit. `preview(stretch="auto")` n'est autorisé que sur des images linéaires en phase Phase 0 (carte de référence visuelle). Tout jugement visuel sur une image étirée doit se faire en mode linéaire `stretch="none"`.
11. **Le jugement visuel de l'utilisateur prime sur les valeurs du skill :** Les paramètres (D, HP, SP, saturation, BP, seuils de médiane, plafonds de bruit) sont des **points de départ et des gardes-fous**, pas des lois immuables. Il est **autorisé et encouragé de déroger** à toute valeur du skill si le rendu visuel est meilleur pour l'utilisateur sans écraser le fond, sans brûler les étoiles et sans introduire d'artefacts. Un skill est un guide de procédure, pas un carnet de recettes rigide : la structure (étapes, contrôles, preview en stretch="none") reste obligatoire, mais les valeurs numériques sont librement ajustables selon le résultat obtenu à l'écran.

12. **Interdiction d'improviser (MCP + skills uniquement) :** N'utilise **jamais** de script système (`.ssf`, PowerShell, bash, terminal direct) pour piloter Siril. Toute commande doit passer par le serveur MCP `run_siril` et être couverte par un skill chargé. En cas d'échec (timeout, erreur, comportement inattendu), **s'arrêter et poser une question à l'utilisateur** plutôt que d'improviser un contournement.

---

## Phase 0 : Carte de Référence Visuelle & Calcul de Dynamique (Obligatoire)
Avant de lancer le premier palier `ght` sur une image linéaire (couche *starless* ou image complète avec étoiles) :

1. **Inspection `autostretch` :** Appelle `preview(file="ève.fit", stretch="auto")` (et `stretch="auto_unlinked"` si l'image est en couleur). `preview` ne retourne **pas** une description visuelle : il génère un fichier JPEG et en donne le chemin. Passe ce chemin à `vision_analyze` pour obtenir la description réelle des structures faibles. Ne considère pas `preview` comme suffisant pour l'inventaire Phase 0.
2. **Inventaire écrit des structures faibles :** Identifie et liste explicitement les **structures cohérentes** présentes dans le fond de ciel (draperies périphériques, volutes diffuses, filaments, halo externe), en les distinguant du grain aléatoire uniforme amplifié par le mode `auto`. *(En mode `STARLESS = false`, fais abstraction du gonflement des étoiles sur cet aperçu `auto`).* Ces structures deviennent tes **objectifs de révélation**.
3. **Calcul de la dynamique (\(R_{	ext{dyn}}\)) et profil de protection des hautes lumières (`HP_base`) :**
   - Lis `image_stats` et l'en-tête `OBJECT`.
   - Calcule \(R_{	ext{dyn}} = rac{p99.9 - 	ext{median}}{	ext{noise\_sigma\_mad}}\).
   - **Cible à cœur brillant / dynamique extrême** (\(R_{	ext{dyn}} > 500\) ou cible connue à cœur très brillant comme M42, M31, NGC 7000, amas globulaires) : fixe **`HP_base = 0.12`** (puis `0.15` au Palier 2) pour contenir le cœur et les étoiles.
   - **Cible diffuse / dynamique modérée** (\(R_{	ext{dyn}} \le 500\) sans cœur brûlant) : fixe **`HP_base = 0.25`** (puis `0.30` au Palier 2).
   - **Amas ouvert ou champ stellaire sans nébulosité étendue** (quel que soit \(R_{	ext{dyn}}\)) : fixe **`HP_base = 0.25`** (puis `0.28` au Palier 2). Le sujet est constitué d'étoiles ponctuelles éparses sur fond noir ; il n'y a pas de cœur saturé à protéger et `HP = 0.12` sur-protège les hautes lumières, aplatissant le contraste et masquant les étoiles faibles. Le plafond de fond (`median <= 0.088`) prime sur `p99 - p1 >= 0.15` : accepter un `p99 - p1` inférieur si le `median` reste dans `0.035–0.088` et qu'aucun écrasement de pied n'apparaît (`frac_zero <= 0.0005`). Sur un amas ouvert, privilégier un `median` vers le haut de la fourchette (`0.070–0.17`) avec `HP_base = 0.25` pour rendre les étoiles faibles visibles sans griser le fond.

- **Pas de palier 2 sur amas ouvert :** ne pas enchaîner de palier 2 de contraste après le palier 1 sur cible sans nébulosité étendue. Il relève le fond (`median > 0.15`) et grise le ciel sans révéler d'étoiles supplémentaires. Phos + saturation suffit à faire ressortir les étoiles faibles et à éclater les brillantes.

---

## Phase 1 : Boucle GHS en 3 Paliers + Cas A Automatique

### Palier 1 — Sortie du pied linéaire
- Calculer `SP_1 = median + 2.0 * MAD`.
- Si `median < 0.001` (image linéaire 32 bits très sombre) :
  `ght -D=4.6 -B=6.0 -LP=0 -SP=<SP_1> -HP=<HP_base>`
- Sinon (`median >= 0.001`) :
  `ght -D=3.2 -B=4.0 -LP=0 -SP=<SP_1> -HP=<HP_base>`
  **Plafond D :** sur cible sans nébulosité étendue, ne pas dépasser `D=3.2` au palier 1 — `D=4.2` ou plus pousse `median` au-dessus de 0,10 et grise le fond sans bénéfice sur le nombre d'étoiles.
- Sauvegarder `<nom>_ghs_p1`.
- **Contrôle & recalage pied noir (obligatoire après chaque palier GHS) :** Lire `image_stats`. Si `median > 0.045` et `p0.1 > 0.003`, calculer `BP = p0.1 * 0.85` et vérifier `min > BP` avant d'appliquer `linstretch -BP=<BP>` (si `min <= BP`, le clip écrase le pied et `frac_zero` remonte). Appliquer impérativement `linstretch -BP=<BP>` pour ramener le fond vers `~0.032` sans jamais clipper de pixels (`frac_zero` doit rester `<= 0.0005`). Il est **strictement interdit** de sauter cette étape de recalage BP après un palier GHS avant de passer à Phos ou à toute autre étape. Jamais de `ght` directement suivi de Phos sans contrôle BP intermédiaire.

### Palier 2 — Montée du corps nébulaire
- **Guard amas ouvert :** si la cible est un amas ouvert ou une cible sans nébulosité étendue, sauter ce palier et passer directement à Phos : le palier 2 grise le fond sans révéler d'étoiles supplémentaires.
- Lire `image_stats` sur `<nom>_ghs_p1.fit` et calculer `SP_2 = median + 1.8 * MAD`.
- Exécuter :
  `ght -D=2.4 -B=2.2 -LP=0 -SP=<SP_2> -HP=<HP_base + 0.03>`
- Sauvegarder `<nom>_ghs_p2`.
- **Contrôle & recalage fond (obligatoire après chaque palier GHS) :** Lire `image_stats`. Si `median > 0.045` et `p0.1 > 0.003`, calculer `BP = p0.1 * 0.85` et vérifier `min > BP` avant d'appliquer `linstretch -BP=<BP>` (si `min <= BP`, le clip écrase le pied et `frac_zero` remonte). Appliquer impérativement `linstretch -BP=<BP>` pour caler le fond autour de `0.035–0.040`. Il est **strictement interdit** de sauter cette étape de recalage BP.

### Palier 3 — Modelage des demi-teintes
- Lire `image_stats` sur `<nom>_ghs_p2.fit`.
- Exécuter :
  `ght -D=0.8 -B=1.5 -LP=0 -SP=0.16 -HP=0.55`
- Sauvegarder `<nom>_ghs_step3`.

### Phase 1 bis — Déclenchement Automatique du Cas A (Révélation des Draperies & Plancher Minimum)
Lire `image_stats` et inspecter `preview(file="<nom>_ghs_step3.fit", stretch="none")`.

**Déclencher automatiquement le Cas A si l'UNE de ces deux conditions est vraie :**
1. **Plancher non atteint :** `median < 0.035` (l'image est encore trop sombre).
2. **Draperies sous-révélées :** Des structures faibles cohérentes repérées sur la carte `auto` de la Phase 0 (volutes périphériques, draps diffus) sont encore timides ou peu lisibles sur l'aperçu `stretch="none"`, **et** le bruit de fond reste maîtrisé (`noise_sigma_mad < 0.032`). Ce seuil bruit est une **garde-fou dure** : si `noise_sigma_mad >= 0.032`, le Cas A ne se déclenche pas même si les draperies sont sous-révélées, car amplifier davantage dégraderait le grain.

**Exécution du Cas A basses lumières :**
- Calculer `SP_A = median + 1.2 * MAD`.
- Exécuter :
  `ght -D=2.0 -B=1.2 -LP=0 -SP=<SP_A> -HP=0.20`
- **Garde-fous et ajustement adaptatif (max 2 itérations, anti-boucle infinie) :**
  - Lire `image_stats` après la passe.
  - Si **`median > 0.095`** ou **`noise_sigma_mad > 0.052`** : rejeter cette passe, recharger `<nom>_ghs_step3.fit` et rejouer avec **`D = D * 0.8`** (par exemple `D = 1.6`). Ne jamais dépasser **2 ajustements (`× 0.8`)** : après au plus 2 ajustements, conserver le meilleur compromis obtenu.
  - Si **`median < 0.035`** (image encore trop sombre après un premier Cas A) : exécuter une seconde passe `ght -D=1.8 -B=1.2 -LP=0 -SP=<median + 1.2*MAD> -HP=0.20`.
- **Interdiction de raboter le fond après le Cas A :** Tant que `median <= 0.088`, **ne jamais appliquer `linstretch -BP`** après le Cas A afin de préserver les draperies faibles qui viennent d'être révélées.

---

## Phase 2 : Contrôle Qualité Final & Point de Contrôle Utilisateur
Avant de sauvegarder le fichier final `<nom>_stretched.fit` (ou avant de passer à l'Étape 5 Phos), vérifier obligatoirement :
1. **`0.035 <= median`** (interdiction absolue de valider si `median < 0.035`).
2. **`p99 - p1 >= 0.15`** (image réellement étirée, non linéaire). **Sauf cible sans nébulosité étendue** (amas d'étoiles, galaxie à noyau compact) : sur ce type de cible, le critère est relaxé si le `median` reste dans `0.035–0.088` (le plafond de fond prime, voir règle #4).
3. **`noise_sigma_mad <= 0.052`** (grain maîtrisé avant Phos).
4. **`frac_zero <= 0.0005`** (aucun écrasement du pied de l'histogramme).
5. **Plafond hautes lumières :** `p99.9 <= 0.82` (en mode *starless*) ou `p99.9 <= 0.88` (en mode avec étoiles).

Afficher le tableau comparatif complet + les aperçus `stretch="none"` et marquer un **point de contrôle humain** avant l'Étape 5 (Phos) en proposant au choix :
- **Validation** → passage à Phos (`Baldur's Astro Phos.py`).
- **Cas A renforcé** (pousser encore un peu les basses lumières si le bruit le permet).
- **Cas B contraste** (resserrer les demi-teintes si le cœur manque de relief).
- **Cas C recalage fond (obligatoire si median > 0.075) :** assombrir légèrement le fond via `linstretch -BP <= p0.1 * 0.85`. Cette étape n'est pas optionnelle quand le seuil est dépassé.
- **Finition amas ouvert :** après Phos, appliquer `satu 0.35 1.0` (saturation +35%) pour rendre les étoiles brillantes éclatantes (canal à 1,0, blanc pur) sans écraser le fond (`frac_saturated` reste < 0,0002).
