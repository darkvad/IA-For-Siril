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
     `pm` ne prend **qu'un seul argument entre guillemets** (`pm "expression"`), sans nom de fichier de sortie à la suite, et produit une image monochrome (1 canal). Les fichiers référencés doivent être écrits **sans extension** entre signes dollar (ex. `$stack_Ha_phos$`). Utiliser `(1 - ($OIII$*$Ha$))` plutôt que `~`. **Ne jamais utiliser de variable fictive comme `$img$`** dans `pm`.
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
   - **Exécution via `run_siril` :** Tous les scripts Python Siril sont autorisés via `pyscript` dans `run_siril`. Ne jamais s'arrêter ni prétendre que Phos n'est pas autorisé : exécuter directement `pyscript "Baldur's Astro Phos.py"` dans `run_siril` et attendre la fin de la sortie console (`job_status(wait_seconds=55)` si nécessaire).
   - **Interdiction de doubler Phos :** Si les couches d'entrée ont déjà été passées dans Phos (`*_phos.fit`), **ne jamais relancer ni reproposer Phos** après la composition couleur finale.
8. **Interdiction de `rgradient` / `pcc` sur une image Narrowband étirée :** Ne jamais lancer `rgradient` ou `pcc` sur une composition Narrowband étirée.
9. **RGB = Étalonnage photométrique en linéaire :** Une image **RGB** doit être composée en linéaire (`rgbcomp`), résolue astrométriquement (`platesolve`) et étalonnée par photométrie (`spcc`) **avant** d'aller dans `siril-ghs-iterative` (et avant `starnet` si `STARLESS = true`).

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
   rgbcomp stack_R_linear_ready.fit stack_G_linear_ready.fit stack_B_linear_ready.fit -out=RGB_linear_raw
   load RGB_linear_raw.fit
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
   - **Si palette `SHO` (Hubble classique) ou `HSO` :** Appliquer un SCNR **soutenu** (**`rmgreen 1 0.85`**) pour convertir le jaune-vert dominant du canal `Ha` pur en **or / bronze chaud Hubble**, suivi de l'inversion anti-magenta (`split` → `pm "1 - $...$"` → `rgbcomp` → `rmgreen 1 0.50` → ré-inversion).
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
