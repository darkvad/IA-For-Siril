---
name: siril-color-composition
description: Assemblage couleur multi-palettes (Monochrome, RGB avec SPCC, HOO naturel/Foraxx/Rubis, SHO, HSO, HSS), équilibrage chromatique sans clipping par canal, retouches esthétiques à la demande, gestion sans écrasement des variantes et finition Phos dans Siril.
---

# Skill : Assemblage Couleur Multi-Palettes et Finition (Siril MCP)

Ce skill orchestre la mise en couleur des couches traitées (`Mono`, `RGB`, `HOO`, `SHO`, `HSO`, `HSS` et variantes dynamiques `Foraxx` ou `HOO Rubis`), l'équilibrage chromatique **sans clipping de canal**, les retouches esthétiques post-assemblage et la gestion du débruitage non linéaire **Phos** (`Baldur's Astro Phos.py`).

## Garde-fous absolus (Règles apprises)

1. **Vérification des fichiers d'entrée (Plancher `median >= 0.030` et priorité `*_phos.fit`) :**
   - Avant tout assemblage couleur, lister les fichiers avec `list_files` et sélectionner en priorité les fichiers débruités par Phos (`*_phos.fit`) correspondant au mode demandé (`STARLESS = false` vs `STARLESS = true`).
   - **Plancher d'étirement obligatoire :** Vérifier `median` via `image_stats` sur chaque couche d'entrée. Si `median < 0.030`, le fichier est un ancien fichier sous-étiré / quasi-linéaire : **interdiction absolue** de l'utiliser (rechercher la bonne version étirée `*_phos.fit` ou `*_ghs_v*.fit` avec `median >= 0.030`).
2. **Interdiction stricte d'écrasement (Versioning & Variantes) :**
   - **Ne jamais écraser un fichier final ou validé existant** (`compose_final.fit` ou toute variante précédente).
   - Avant toute sauvegarde finale ou création d'une nouvelle palette/variante sur une cible déjà traitée, vérifier les fichiers présents avec `list_files`.
   - Nommer explicitement chaque fichier selon sa palette et son numéro de version dans le répertoire de travail (`stacks_aligned/`) :
     - Première version : `compose_<PALETTE>_v1.fit` (ex. `compose_SHO_Foraxx_v1.fit`, `compose_SHO_Hubble_v1.fit`, `compose_HOO_Foraxx_v1.fit`).
     - Variante ou retouche esthétique ultérieure sur une cible déjà faite : `compose_<PALETTE>_v2.fit`, `v3.fit`...
3. **Interdiction absolue de clipper un canal lors de la neutralisation du fond (Anti-aplat) :**
   - **Ne jamais raboter brutalement un canal (`linstretch -BP`)** pour aligner les médianes : si `BP` dépasse le pied réel du canal (`p0.1`), il écrase les basses lumières à `0.000` et crée des **aplats en marches d'escalier** dans les nébulosités diffuses (notamment sur le canal Vert qui porte le signal `Ha` étendu, ou efface les nébuleuses par réflexion faibles comme NGC 1977 / Running Man).
   - **Règle de sécurité stricte :** Avant tout `linstretch -BP=<valeur> <C>`, vérifier `p0.1_C` via `image_stats`. **`BP` ne doit JAMAIS dépasser `min(0.015, p0.1_C * 0.85)`**.
   - Si un canal (souvent `G` en SHO/HOO) a une médiane plus élevée simplement parce que la nébuleuse `Ha` occupe tout le cadre, **ne pas le raboter avec `linstretch`** : utiliser soit un léger recalage de point noir respectant `BP <= p0.1_C * 0.85`, soit laisser la correction couleur/SCNR équilibrer les tons.
4. **Syntaxe stricte des commandes CLI (`siril-cli`) :**
   - **PixelMath (`pm`) :** Dans `siril-cli`, la commande `pm` **exige qu'une image soit déjà chargée en mémoire** (`load <fichier_ref>.fit` au préalable) afin de connaître les dimensions de sortie, sinon `pm` échoue !
     ```
     load <Ha>.fit
     pm "<expression>"
     save <nom_canal>
     ```
     `pm` ne prend **qu'un seul argument entre guillemets** (`pm "expression"`), sans nom de fichier de sortie à la suite, et produit une image monochrome (1 canal). Les fichiers référencés doivent être écrits **sans extension** entre signes dollar (ex. `$stack_Ha_phos$`). Utiliser `(1 - ($OIII$*$Ha$))` plutôt que `~`. **Ne jamais utiliser de variable fictive comme `$img$`** dans `pm`. **`pm` modifie l'image en mémoire uniquement : le fichier de sortie n'existe pas sur le disque tant que `save <nom>` n'a pas été appelé explicitement.** Une commande en aval (`rgbcomp`, `split`, etc.) ne peut pas lire un résultat `pm` tant qu'il n'a pas été sauvé avec `save`.
   - **Inversion d'image couleur via PixelMath (jamais `neg` ni `negative`) :** Les commandes `neg` et `negative` ne sont pas dans la whitelist CLI. Pour inverser une image RGB `<img_rgb>.fit` lors du retrait du magenta :
     ```
     load <img_rgb>.fit
     split inv_r inv_g inv_b
     load inv_r.fit
     pm "1 - $inv_r$"
     save inv_r
     load inv_g.fit
     pm "1 - $inv_g$"
     save inv_g
     load inv_b.fit
     pm "1 - $inv_b$"
     save inv_b
     rgbcomp inv_r.fit inv_g.fit inv_b.fit -out=<img_rgb>_inv
     ```
   - **Interdiction absolue de simplifier Foraxx :** Lorsque la palette demandée est `SHO_Foraxx` ou `HOO_Foraxx`, il est **strictement interdit** de faire un simple `rgbcomp SII Ha OIII` ou une moyenne linéaire (`R = SII`, `G = (Ha+OIII)/2`). Exécuter impérativement les expressions dynamiques PixelMath ci-dessous.
   - **Paramètre `D` dans `ght` :** Dans Siril, `D` doit toujours être strictement positif (`0.0 < D <= 10.0`, jamais négatif).
5. **Protection stricte des hautes lumières / cœurs brillants en post-assemblage :**
   - Avant toute retouche post-assemblage, vérifier `p99` et `max` via `image_stats`.
   - Toujours utiliser un verrouillage bas (`HP=0.10` au lieu de `0.15`) lorsqu'on étire les basses lumières (`Intention 1`), et **ne jamais** appliquer un étirement GHS à `HP` élevé (`> 0.30`) sur un cœur déjà lumineux. Pour sculpter les volutes internes d'un cœur brillant sans saturer, utiliser un micro-contraste local `clahe 1.3 32` (`Intention 4`).
6. **Compatibilité Mode Starless (`STARLESS = true`) :**
   - Si les couches d'entrée sont `starless_*`, ignorer les alertes stellaires (`ÉTOILES TEINTÉES` dans `diagnose_image`) et enchaîner sur `siril-starless-workflow` (Phase 2) après validation de la nébuleuse couleur.
7. **Placement et exécution automatique de Phos (`Baldur's Astro Phos.py`) :**
   - Phos doit être appliqué **avant le travail sur les couleurs** (individuellement sur chaque couche étirée `<FILTRE>_stretched.fit` → `<FILTRE>_phos.fit`).
   - **Exécution via `run_siril` :** Tous les scripts Python Siril sont autorisés via `pyscript` dans `run_siril`. Ne jamais s'arrêter ni prétendre que Phos n'est pas autorisé : exécuter directement `pyscript "Baldur's Astro Phos.py"` dans `run_siril`. Phos peut tourner **6 à 12 minutes par couche** selon la taille et le contenu de l'image ; ne jamais abandonner le job après un premier `job_status` : suivre avec `job_status(wait_seconds=55)` jusqu'à la ligne `TERMINÉ (code de sortie 0)`. Un `TIMEOUT` n'est pas un échec du script, c'est une coupure du suivi : reprendre le `job_status` jusqu'à completion.
   - **Interdiction de doubler Phos :** Si les couches d'entrée ont déjà été passées dans Phos (`*_phos.fit`), **ne jamais relancer ni reproposer Phos** après la composition couleur finale.
8. **Interdiction de `rgradient` / `pcc` sur une image Narrowband étirée :** Ne jamais lancer `rgradient` ou `pcc` sur une composition Narrowband étirée.
9. **RGB = Étalonnage photométrique en linéaire :** Une image **RGB** doit être composée en linéaire (`rgbcomp`), résolue astrométriquement (`platesolve`) et étalonnée par photométrie (`spcc`) **avant** d'aller dans `siril-ghs-iterative` (et avant `starnet` si `STARLESS = true`).
- **Extension de fichier `.fits` obligatoire :** Siril enregistre systématiquement en `.fits` (jamais `.fit`). Avant chaque `load`, vérifier l'extension réelle sur le disque. Utiliser `.fits` partout, jamais `.fit`. Pour `rgbcomp` avec des noms de fichiers explicites (pas de séquences), passer les extensions réelles telles qu'elles existent sur le disque (ex. `rgbcomp starless_stack_Ha_linear_ready_phos.fits ...`).
11. **Exécution séquentielle des jobs Siril :** Un seul appel `run_siril` à la fois. Des appels en parallèle provoquent une mise en pause du serveur MCP Siril (~33–47 s). Attendre la fin de chaque job (via `job_status`) avant de lancer le suivant.
12. **Extension variable de `split` :** La commande `split` peut produire des fichiers en `.fits` ou en `.fit` de façon non déterministe. Avant de `load` un canal issu de `split`, vérifier l'extension réelle sur le disque.
13. **Interdiction de modifier un skill sans autorisation explicite :** avant tout `skill_manage(action='patch'|'create'|'delete')`, obtenir l'autorisation explicite de l'utilisateur. Ne jamais modifier un skill sur initiative propre, même pour corriger une erreur perçue ou améliorer une procédure. L'utilisateur doit donner un feu vert explicite (ex. « c'est ok ») avant toute modification de skill.

14. **Interdiction d'improviser (MCP + skills uniquement) :** N'utilise **jamais** de script système (`.ssf`, PowerShell, bash, terminal direct) pour piloter Siril. Toute commande doit passer par le serveur MCP `run_siril` et être couverte par un skill chargé. En cas d'échec (timeout, erreur, comportement inattendu), **s'arrêter et poser une question à l'utilisateur** plutôt que d'improviser un contournement.

---

## Pré-étape : Vérification et Exécution de Phos sur les couches étirées

Avant la mise en couleur (en Narrowband ou Monochrome) :
1. Vérifier si les fichiers étirés disponibles dans le workspace ont déjà été débruités avec Phos (`*_phos.fit` avec `median >= 0.030`, ou vérification via `list_jobs(contains="Phos")`).
2. **Si Phos n'a pas encore été appliqué** sur les couches monochromes étirées (`<FILTRE>_stretched.fit` ayant `median >= 0.030`), exécuter Phos **automatiquement maintenant** sur chaque couche monochrome étirée via `run_siril` (avant la composition couleur) et attendre la fin d'exécution dans la console :
   ```
   load <FILTRE>_stretched.fit
   pyscript "Baldur's Astro Phos.py"
   save <FILTRE>_phos
   ```
   *(Attendre la fin de la sortie console ou suivre avec `job_status(wait_seconds=55)` avant de passer à la couche suivante).*

---

## Branche A : Image Monochrome Unique (ex. Ha pur)

1. Charger `<FILTRE>_phos.fit` (ou `<FILTRE>_stretched.fit`), vérifier via `diagnose_image` et `preview(stretch="none")` (si vision active).
2. Sauvegarder le fichier final sans écrasement sous `<CIBLE>_<FILTRE>_v1.fit` (ou `v2.fit` si une version existe déjà).

---

## Branche B : Palette RGB Naturel (Pré-étirement linéaire + Post-étirement)

### Étape B1 : Composition et Étalonnage en Linéaire (avant GHS et avant StarNet)
Sur les 3 couches linéaires issues de `siril-linear-enhancement` (`stack_R_linear_ready.fit`, `stack_G_linear_ready.fit`, `stack_B_linear_ready.fit`) :
1. Exécuter via `run_siril` (dans `workdir="stacks_aligned"`) :
   ```
   rgbcomp stack_R_linear_ready.fits stack_G_linear_ready.fits stack_B_linear_ready.fits -out=RGB_linear_raw
   load RGB_linear_raw.fits
   platesolve
   spcc
   rmgreen 1 0.5
   save RGB_linear_calibrated
   ```
2. Si `STARLESS = true`, exécuter `siril-starless-workflow` (Phase 1) sur `RGB_linear_calibrated.fit`, puis passer `starless_RGB_linear_calibrated.fit` dans `siril-ghs-iterative` ; sinon passer directement `RGB_linear_calibrated.fit` dans `siril-ghs-iterative`.

### Étape B2 : Finition RGB (après GHS)
1. Si Phos n'a pas encore été passé, exécuter **une passe Phos avant l'ajustement final de saturation** (`load RGB_stretched.fit` → `pyscript "Baldur's Astro Phos.py"` → `save RGB_phos`).
2. Charger `RGB_phos.fit` (ou `RGB_stretched.fit`), appliquer une légère saturation (`satu 0.25 1.0`), vérifier avec `diagnose_image` et sauvegarder sans écrasement sous `compose_RGB_v1.fit`.

---

## Branche C : Palettes Narrowband (`HOO`, `SHO`, `HSO`, `HSS`, `Foraxx`, `HOO Rubis`)

À exécuter sur les couches prêtes (`<Ha>`, `<OIII>`, `<SII>`, correspondant soit à `<FILTRE>_phos` si Phos a été passé, soit à `<FILTRE>_stretched` sinon, **ayant impérativement `median >= 0.030`**) dans le dossier où elles résident (`stacks_aligned/`).

### 1. Préparation des canaux monochromes (`pm`) et assemblage 3 canaux (`rgbcomp`)

**Règle d'exécution impérative :** Toujours charger une image de référence (`load <Ha>.fit`) **avant** d'appeler `pm` afin d'initialiser la grille de pixels dans `siril-cli`. Remplacer `<Ha>`, `<OIII>`, `<SII>` par le nom de fichier sans extension (ex. `Ha_phos` ou `stack_Ha_phos`).

* **SHO Foraxx (Dynamique — Obligatoire dès que `SHO_Foraxx` est demandé) :**
  ```
  load <Ha>.fit
  pm "(($<OIII>$*$<Ha>$)^(1-($<OIII>$*$<Ha>$)))*$<SII>$ + (1-(($<OIII>$*$<Ha>$)^(1-($<OIII>$*$<Ha>$))))*$<Ha>$"
  save R_foraxx
  load <Ha>.fit
  pm "(($<OIII>$*$<Ha>$)^(1-($<OIII>$*$<Ha>$)))*$<Ha>$ + (1-(($<OIII>$*$<Ha>$)^(1-($<OIII>$*$<Ha>$))))*$<OIII>$"
  save G_foraxx
  rgbcomp R_foraxx.fit G_foraxx.fit <OIII>.fit -out=compose_raw
  load compose_raw.fit
  ```

* **HOO Foraxx (Dynamique — Teintes rose rubis / or / bleu saphir) :**
  ```
  load <Ha>.fit
  pm "(($<OIII>$*$<Ha>$)^(1-($<OIII>$*$<Ha>$)))*$<Ha>$ + (1-(($<OIII>$*$<Ha>$)^(1-($<OIII>$*$<Ha>$))))*$<OIII>$"
  save G_foraxx
  load <Ha>.fit
  pm "$<OIII>$^0.85"
  save B_foraxx
  rgbcomp <Ha>.fit G_foraxx.fit B_foraxx.fit -out=compose_raw
  load compose_raw.fit
  ```

* **HOO Rubis / Carmin (Rouge profond sans dominante rose/magenta dans les draps Ha) :**
  ```
  load <Ha>.fit
  pm "0.18*$<Ha>$ + 0.82*$<OIII>$"
  save G_rubis
  load <Ha>.fit
  pm "0.90*$<OIII>$"
  save B_rubis
  rgbcomp <Ha>.fit G_rubis.fit B_rubis.fit -out=compose_raw
  load compose_raw.fit
  ```

* **HOO Naturel (Classique — Fidèle aux émissions Hα/Hβ + OIII) :**
  ```
  load <Ha>.fit
  pm "0.2*$<Ha>$ + 0.8*$<OIII>$"
  save G_hoo
  rgbcomp <Ha>.fit G_hoo.fit <OIII>.fit -out=compose_raw
  load compose_raw.fit
  ```

* **SHO Hubble (Classique — Or / bronze chaud et bleu profond) :**
  ```
  rgbcomp <SII>.fit <Ha>.fit <OIII>.fit -out=compose_raw
  load compose_raw.fit
  ```

* **HSO (Rouge=Ha, Vert=SII, Bleu=OIII) :**
  ```
  rgbcomp <Ha>.fit <SII>.fit <OIII>.fit -out=compose_raw
  load compose_raw.fit
  ```

* **HSS (Rouge=Ha, Vert=SII, Bleu=SII — Bicolore Ha/SII) :**
  ```
  load <Ha>.fit
  pm "0.3*$<Ha>$ + 0.7*$<SII>$"
  save G_hss
  rgbcomp <Ha>.fit G_hss.fit <SII>.fit -out=compose_raw
  load compose_raw.fit
  ```

### 2. Équilibrage chromatique initial (Post-assemblage sans clipping)
1. **Amplifier modérément la saturation :** `satu 0.25 1.0`
2. **Correction du vert et conversion anti-magenta selon la palette :**
   - **Si palette `SHO_Foraxx` :** Appliquer un SCNR **doux** (`rmgreen 1 0.35`, car le canal Vert est déjà mélangé avec OIII), suivi de l'inversion anti-magenta (`split` → `pm "1 - $...$"` → `rgbcomp` → `rmgreen 1 0.65` → ré-inversion).
   - **Si palette `SHO` (Hubble classique) ou `HSO` :** Appliquer un SCNR complet en mode Average Neutral (**`rmgreen 0 1.0`**) pour convertir intégralement le vert/jaune-vert dominant du canal `Ha` pur en **or / bronze chaud Hubble**, suivi de l'inversion anti-magenta (`split` → `pm "1 - $...$"` → `rgbcomp` → `rmgreen 1 0.50` → ré-inversion). `rmgreen` peut afficher `error: no suitable data in src fits` dans le log : c'est un avertissement non bloquant (pixels tronqués à la valeur max), le traitement se poursuit normalement. Ne pas l'interpréter comme un échec de commande.
3. **Neutralisation sûre du fond de ciel (Zéro clipping — Anti-aplat) :**
   - Lire `median` et `p0.1` sur les 3 canaux (`R`, `G`, `B`) via `image_stats`.
   - Soit `med_min = min(median_R, median_G, median_B)`.
   - Pour tout canal `C` tel que `median_C > med_min + 0.002` :
     - Calculer $BP_C = \min(	ext{median}_C - 	ext{med\_min}, 0.015, p0.1_C 	imes 0.85)$.
     - **Uniquement si `BP_C > 0.001`**, exécuter `linstretch -BP=<BP_C> <C>`.
     - **Interdiction absolue** d'appliquer un `BP` supérieur à `p0.1_C * 0.85` (cela couperait les basses lumières du canal et effacerait les faibles nébuleuses par réflexion périphériques).
4. **Sauvegarder sans écrasement :**
   - Vérifier les fichiers existants via `list_files`, choisir le prochain nom libre `compose_<PALETTE>_v1` (ou `v2`, `v3`...) et exécuter `save compose_<PALETTE>_v<N>`.
   - Présenter le bilan (`image_stats` + `diagnose_image`) à l'utilisateur. **Si Phos a déjà été appliqué en pré-étape sur les couches monochromes, ne pas le reproposer ici.**

---

## Branche D : Composition LRGB (Luminance + RGB)

**Principe :** La couche L porte le détail, le piqué et le signal structural ; les couches RGB portent la chrominance. L'assemblage se fait **après étirement indépendant** de la L et du RGB, jamais en linéaire (on ne mélange jamais un linéaire avec un étiré). La L est étirée un peu plus fort que le RGB pour éviter l'effet pastel/délavé sur les couleurs après fusion.

### Étape D1 : Préparation linéaire distincte

Sur les 4 couches linéaires issues de `siril-linear-enhancement` (`stack_L_linear_ready.fit`, `stack_R_linear_ready.fit`, `stack_G_linear_ready.fit`, `stack_B_linear_ready.fit`) :

1. **Couche Luminance (L) :** appliquer GraXpert `-bge` (retrait de gradient), puis BlurXTerminator (déconvolution modérée), puis débruitage linéaire léger. Ne pas étirer en linéaire — passer directement à l'étape D2.
2. **Couches Chrominance (R, G, B) :** composer en linéaire avec `rgbcomp`, résoudre astrométriquement (`platesolve`), étalonner (`spcc`), puis passer directement à l'étape D2 sans étirement GHS intermédiaire.

### Étape D2 : Étirement non-linéaire indépendant (GHS itératif)

Étarer la L et le RGB **séparément**, chacun avec son propre palier GHS, en respectant `siril-ghs-iterative` :

1. **Couche L :** étirer avec GHS (palier 1 : `ght -D=3.2 -B=4.0 -LP=0 -SP=<SP_L> -HP=0.25`, `SP_L = median_L + 2.0 × MAD_L`). Viser `median` dans `0.060–0.088` (plafond ouvert).
2. **Couche RGB :** étirer avec GHS (palier 1 : `ght -D=2.4 -B=3.0 -LP=0 -SP=<SP_RGB> -HP=0.25`, `SP_RGB = median_RGB + 2.0 × MAD_RGB`). Viser `median` dans `0.045–0.060`, **inférieur à celui de la L**.
3. **Préservation des couleurs avant tout :** ne jamais injecter la L à 100 % sans vérifier le rendu des étoiles. L'injection totale de L par `rgbcomp -lum` (méthode A) écrase la chrominance : les étoiles rouges et bleues deviennent blanches ou pâles. **Privilégier la méthode B (fusion partielle via PixelMath, ex. 75 % L + 25 % luminance extraite du RGB)** qui apporte le détail de la L sans diluer les couleurs stellaires. La L peut être étirée un peu plus fort que le RGB, mais c'est le **ratio d'injection** qui détermine la saturation perçue, pas seulement la force de l'étirement.
4. **Pas de palier 2 sur amas ouvert :** sauter le palier 2 de contraste si la cible est sans nébulosité étendue — il grise le fond sans révéler d'étoiles supplémentaires.

### Étape D3 : Fusion L + RGB (`rgbcomp -lum`)

Les deux fichiers doivent avoir les mêmes dimensions et être non-linéaires (étirés).

**Méthode B — Fusion partielle / pondérée (recommandée par défaut) :**
1. Extraire la luminance du RGB étiré : splitter en 3 canaux (`split R_rgb G_rgb B_rgb` sur le fichier RGB étiré), puis `pm "0.299*$R_rgb$ + 0.587*$G_rgb$ + 0.114*$B_rgb$"` → `L_rgb`.
2. Construire la luminance hybride : `pm "0.75*$L_stretched$ + 0.25*$L_rgb$"` → `L_blend` (après avoir chargé une référence avec `load` pour initialiser la grille).
3. `rgbcomp -lum=L_blend.fit RGB_etiré.fits`
4. Sauvegarder sous `compose_LRGB_v2`.

**Méthode A — Injection à 100 % de L (alternative uniquement si les couleurs sont déjà bien saturées) :**
```
rgbcomp -lum=L_etiré.fits RGB_etiré.fits
save compose_LRGB_v1
```
Siril enregistre automatiquement sous `composed_lrgb.fits` (vérifier l'extension réelle sur le disque avant tout `load`). Cette méthode risque de délaver les couleurs stellaires (rouges et bleues deviennent pâles) : l'utiliser uniquement quand la méthode B donne un résultat trop faible en détail structurel.

### Risque d'artefact chromatique sur injection de luminance
L'injection de L via `rgbcomp -lum` (méthode A et méthode B) peut créer des disques bleu/cyan solides au centre des étoiles brillantes, quel que soit le ratio d'injection de L. Ce n'est pas dans les brutes ni dans le RGB pur : c'est généré par le remplacement de luminance sur les cœurs saturés. **Avant de valider un LRGB sur un amas ouvert sans nébulosité, comparer systématiquement avec le RGB pur (`compose_RGB_vN.fit`) et privilégier le RGB pur si des artefacts chromatiques apparaissent.**

### Étape D4 : Finition LRGB

1. **Phos :** exécuter une passe Phos sur le fichier LRGB fusionné (`pyscript "Baldur's Astro Phos.py"`) avant tout ajustement final de saturation.
2. **Saturation :** appliquer `satu 0.25 1.0` (ou `0.35` si les étoiles doivent être plus éclatantes, comme sur amas ouvert).
3. **Point noir :** si `median > 0.075`, appliquer `linstretch -BP=...` avec `BP <= p0.1 × 0.85` sans dépasser le pied réel de chaque canal.
4. Sauvegarder sans écrasement sous `compose_LRGB_v<N>` (v1, v2, v3...).

### Quand utiliser LRGB

- **Recommandé :** galaxies (extensions faibles), nébuleuses par réflexion, nébuleuses obscures.
- **Optionnel / tester d'abord en RGB pur :** amas ouverts sans nébulosité (la L ne révèle aucun détail utile sur ce type de cible et ne fait que dégrader les couleurs stellaires en créant des artefacts chromatiques sur les cœurs brillants — toujours tester le RGB pur en premier, et n'envisager le LRGB que si le manque de détail structurel le justifie après comparaison visuelle).
- **Déconseillé :** amas globulaires (risque de cœur brûlé), nébuleuses en émission pures (la L délavé les rouges — préférer HaRGB).
- **Répartition temps de pose :** L:R:G:B = 3:1:1:1 est la référence classique.

---

## Phase 3 : Catalogue de Retouches Esthétiques et Variantes à la Demande (Post-assemblage)

Si l'utilisateur demande un ajustement visuel ou une **nouvelle variante** sur une image couleur existante (`compose_<PALETTE>_v<N>.fit`), exécuter le protocole correspondant en autonomie **sans demander les paramètres à l'utilisateur** et **toujours sauvegarder sous un nouveau nom incrémenté** (`compose_<PALETTE>_v<N+1>`) :

### Intention 1 : « Faire ressortir davantage les draps / extensions rouges (Ha) périphériques ou nébulosités faibles »
1. Charger la version demandée (`load compose_<PALETTE>_v<N>.fit`) et lire `image_stats` : relever `median_R`, `noise_sigma_mad_R` (`mad_R = noise_sigma_mad_R / 1.4826`), `median_G`, `p0.1_R` et `p99_R`.
2. Calculer le point de symétrie juste au-dessus du fond de ciel rouge : $	ext{SP}_R = 	ext{median}_R + 1.2 	imes 	ext{mad}_R$.
3. Appliquer un étirement GHS ciblé uniquement sur le canal **Rouge (`R`)** et strictement verrouillé sur les hautes lumières (`HP=0.12`, avec `HP >= SP_R`) :
   ```
   ght -D=1.2 -B=1.5 -LP=0 -SP=<SP_R> -HP=<max(0.12, SP_R + 0.02)> R
   ```
4. **Préservation des nébulosités faibles :** Ne pas raboter le pied du Rouge tant que `median_R - median_G <= 0.015`. Au-delà, appliquer au maximum $BP_R = \min((	ext{median}_R - 	ext{median}_G) 	imes 0.5, p0.1_R 	imes 0.85)$.
5. Sauvegarder sous un nouveau nom (`save compose_<PALETTE>_v<N+1>`).

### Intention 2 : « Renforcer le bleu / turquoise dans le cœur ou les structures OIII (avec conversion dorée anti-magenta) »
1. Charger la version demandée et appliquer un étirement GHS ciblé uniquement sur le canal **Bleu (`B`)** en protégeant le fond de ciel (`LP=0.15` pour ne pas bleuir le fond ni les étoiles faibles) :
   ```
   ght -D=0.8 -B=1.5 -LP=0.15 -SP=0.30 -HP=0.70 B
   ```
2. **Conversion anti-magenta obligatoire (révélation des tons dorés/cuivrés Foraxx) :** Éliminer immédiatement les transitions violettes/magenta entre le bleu OIII et le rouge Ha par inversion PixelMath (`split` → `pm "1 - $...$"` → `rgbcomp` → `rmgreen 1 0.70` → ré-inversion).
3. Relire `image_stats` : si `median_B > median_R + 0.003`, réaligner doucement le pied du Bleu sans dépasser `p0.1_B * 0.85`.
4. Sauvegarder sous un nouveau nom (`save compose_<PALETTE>_v<N+1>`).

### Intention 3 : « Assombrir le fond de ciel / redonner de la profondeur »
1. Charger la version demandée et lire `image_stats` sur les 3 canaux : repérer `med_min = min(median_R, median_G, median_B)` et `p01_min = min(p0.1_R, p0.1_G, p0.1_B)`.
2. Si `med_min > 0.035` et `p01_min > 0.005`, appliquer un léger recalage global sur les 3 canaux (`BP = min(0.012, p01_min * 0.85)`) :
   ```
   linstretch -BP=<BP>
   ```
3. Sauvegarder sous un nouveau nom (`save compose_<PALETTE>_v<N+1>`).

### Intention 4 : « Redonner du relief et du contraste dans les volutes lumineuses / séparer un cœur trop blanc »
1. Charger la version demandée et appliquer un micro-contraste local adaptatif très doux :
   ```
   clahe 1.3 32
   ```
2. Vérifier `frac_saturated` via `image_stats` et sauvegarder sous un nouveau nom (`save compose_<PALETTE>_v<N+1>`).

### Intention 5 : « Récupérer le cœur d'une nébuleuse trop lumineuse (compression des hautes lumières) »

1. Charger la version demandée (`load compose_<PALETTE>_v<N>.fit`) et lire `image_stats` : relever `max`, `p99.9`, `p99` sur les 3 canaux.
2. Si `max >= 1.0` ou `p99.9 > 0.85` sur un ou plusieurs canaux, le cœur est saturé : appliquer une compression des hautes lumières sur chaque canal via PixelMath :
   - Split l'image en 3 canaux : `split <nom>_r <nom>_g <nom>_b`
   - Sur chaque canal, appliquer `pm "($<nom>_r$ < 0.85) * $<nom>_r$ + ($<nom>_r$ >= 0.85) * (0.85 + ($<nom>_r$ - 0.85) * 0.3)"` (seuil 0.85, facteur de compression 0.3)
   - Réassembler : `rgbcomp <nom>_r.fit <nom>_g.fit <nom>_b.fit -out=compose_<PALETTE>_v<N+1>`
3. Vérifier `image_stats` sur le résultat : `max` doit rester < 1.0, `p99.9` doit diminuer, `frac_saturated` doit rester proche de 0.
4. Sauvegarder sous un nouveau nom (`save compose_<PALETTE>_v<N+1>`).
