---
name: siril-calibration-stacking
description: Prétraitement, sélection automatique de la référence, alignement, contrôle du rendement (arrêt précoce sur nuit nuageuse), empilement avec réjection et recadrage commun de séquences monochromes ou couleur dans Siril via le serveur MCP siril.
---

# Skill : Prétraitement, Empilement et Recadrage (Siril MCP)

Ce skill guide l'agent pour transformer des brutes (lights) et des fichiers de calibration (DOF) en stacks linéaires propres, alignés entre filtres et recadrés sans bord noir, tout en écartant automatiquement les brutes nuageuses ou obstruées.

## Garde-fous absolus (Règles apprises)

1. **Isolation des fichiers :** Ne jamais lancer `convert` ou `link` dans un dossier contenant des `master-dark`, `master-flat` ou anciens `stack` (ils seraient aspirés dans la séquence et décaleraient la numérotation). Toujours travailler dans un sous-dossier dédié par filtre (ex. `work_Ha/`, `work_OIII/`) et référencer les masters par chemin relatif (ex. `-dark=../masters/master-dark.fit`).
2. **Interdiction de l'empilement par somme (`sum`) :** Toujours utiliser un empilement par moyenne avec réjection des pixels déviants (`rej w` ou `rej g`) et normalisation additive avec mise à l'échelle (`-norm=addscale`) afin d'éliminer les traces de satellites et les rayons cosmiques.
3. **Pas de `seqsubsky` automatique sur les grandes nébuleuses :** Ne jamais appliquer `seqsubsky` sur une séquence contenant une nébuleuse étendue : le placement automatique d'échantillons crée des bandes diagonales. Le retrait de gradient se fera sur le stack final (via GraXpert).
4. **Sans Flats :** Si aucun Master-Flat n'est présent dans le workspace, prétraiter uniquement avec le Master-Dark (`-dark=...`) sans ajouter de Master-Bias/Offset (l'offset est déjà inclus dans le Master-Dark non optimisé).
5. **Réutilisation du Master-Dark entre filtres :** Un Master-Dark validé pour un triplet (EXPTIME, GAIN, OFFSET) donné s'applique à **tous les filtres** partageant ces paramètres, quel que soit le nombre de poses (N) de chaque filtre. Le nombre de poses n'affecte pas la validité de l'étalonnage dark. Avant de réutiliser un Master-Dark sur un autre filtre, vérifier via `image_stats` sur une brute de chaque filtre que EXPTIME, GAIN et OFFSET sont identiques. Si l'un de ces trois paramètres diffère, produire un Master-Dark dédié.
6. **Sélection obligatoire de la meilleure référence avant alignement :** Ne jamais laisser Siril prendre l'image `#1` par défaut pour `register` (si le début de nuit est nuageux ou obstrué par un arbre, `#1` échoue et fait échouer tout le lot). Toujours exécuter `seqfindstar pp_light` puis `setref pp_light <N>` sur l'image ayant le plus grand nombre d'étoiles valides (`FWHM > 1.5 px`) avant `register`.
7. **Aperçu linéaire avec `stretch="auto"` :** Pour vérifier visuellement un stack linéaire, toujours appeler `preview(..., stretch="auto")` (et jamais `stretch="none"`, qui apparaît tout noir).

8. **Interdiction d'improviser (MCP + skills uniquement) :** N'utilise **jamais** de script système (`.ssf`, PowerShell, bash, terminal direct) pour piloter Siril. Toute commande doit passer par le serveur MCP `run_siril` et être couverte par un skill chargé. En cas d'échec (timeout, erreur, comportement inattendu), **s'arrêter et poser une question à l'utilisateur** plutôt que d'improviser un contournement.

---

## Étape 1 : Inspection du workspace et des en-têtes

1. Appeler `siril_info` pour vérifier le `workspace` et le `preview_mode` (doit être `"file"`).
2. Appeler `list_files(recursive=True)` pour inventorier :
   - Les dossiers de poses brutes (`lights`) par filtre.
   - Les fichiers maîtres disponibles (`master-dark`, `master-flat`, `master-bias`).
3. Appeler `image_stats` sur une brute de chaque dossier pour lire `FILTER`, `EXPTIME`, `GAIN`, `CCD-TEMP` et vérifier la caméra (`BAYERPAT` absent = monochrome).

---

## Étape 2 : Prétraitement, Filtrage et Empilement par filtre

Pour chaque filtre (ex. `Ha`, `OIII`, `SII`, `R`, `G`, `B`), exécuter les opérations suivantes dans son dossier dédié (`workdir="work_<FILTRE>"`) :

1. **Conversion / Lien des brutes (jamais de copie brute par défaut) :**
   - Pour des FITS déjà lisibles, utiliser la commande Siril `link basename` (via MCP `run_siril`) depuis le dossier source des brutes, avec `-out=work_<FILTRE>` pour créer la séquence dans le dossier dédié par lien symbolique : aucun fichier n'est copié, Siril crée des liens vers les originaux.
   - Alternative : `convert basename -out=work_<FILTRE>` tente aussi le lien symbolique par défaut pour les FITS ; si le système de fichiers ou Windows (sans developer mode) l'interdit, Siril copie — dans ce cas préférer `link` et vérifier qu'aucune copie n'a eu lieu.
   - N'utiliser `convert ... -out=...` (sans passer par le lien) que si une conversion réelle de format est requise (RAW, non-FITS...), jamais pour dupliquer des FITS déjà lisibles.
   - Référencer les masters par chemin relatif depuis `work_<FILTRE>` (ex. `-dark=../masters/master-dark.fit`).

2. **Calibration avec correction cosmétique :**
   - Avec Darks et Flats : `calibrate light -dark=../masters/master-dark.fit -flat=../masters/master-flat.fit -cc=dark 3 3`
   - Avec Darks uniquement (pas de flats) : `calibrate light -dark=../masters/master-dark.fit -cc=dark 3 3`

3. **Détection des étoiles et verrouillage de la meilleure référence (`setref`) :**
   - Lancer `seqfindstar pp_light` dans `work_<FILTRE>`.
   - Inspecter le résultat de `seqfindstar` (log ou fichier de séquence `.seq`) pour identifier l'index `<N>` de la pose présentant le **maximum d'étoiles détectées** avec une FWHM réaliste (`FWHM > 1.5 px` afin d'écarter les faux positifs sur pixels chauds).
   - Si **aucune** pose ne dépasse 15 étoiles valides, stopper immédiatement et signaler à l'utilisateur que l'intégralité du lot est obstruée/nuageuse.
   - Sinon, verrouiller la référence : `setref pp_light <N>`.

4. **Alignement intra-filtre et contrôle de rendement (Arrêt précoce) :**
   - Lancer `register pp_light` (qui rejette automatiquement toutes les poses nuageuses ou obstruées par des arbres ne s'appariant pas géométriquement sur la référence `<N>`).
   - Lire le log du job (`read_job_log`) pour compter le nombre de poses alignées avec succès ($N_{\text{aligned}}$) sur le total brut ($N_{\text{total}}$) :
     - **Règle d'arrêt précoce :** Si $N_{\text{aligned}} / N_{\text{total}} < 0.50$ (moins de 50 % de poses exploitables) **OU** si $N_{\text{aligned}} < 8$, **ne pas lancer `stack` automatiquement**. Présenter le bilan exact à l'utilisateur (ex. *"Seulement 8/80 poses (10 %) alignables — nuit majoritairement nuageuse/obstruée"*) et lui demander s'il souhaite quand même empiler ce résidu ou abandonner ce filtre.

5. **Empilement obligatoire avec réjection et filtrage qualité ($N = N_{\text{aligned}}$) :**
   - Si $N \ge 20$ : `stack r_pp_light rej w 3 3 -norm=addscale -filter-round=0.70 -filter-wfwhm=85% -output_norm -out=../stacks/stack_<FILTRE>`
   - Si $8 \le N < 20$ : `stack r_pp_light rej g 0.3 0.05 -norm=addscale -filter-round=0.70 -output_norm -out=../stacks/stack_<FILTRE>` (GESDT, optimal pour éliminer les satellites sur des séries moyennes).
   - Suivre l'avancement avec `job_status(wait_seconds=45)` jusqu'à la fin du job.

---

## Étape 3 : Contrôle qualité des stacks bruts

Pour chaque `stacks/stack_<FILTRE>.fit` produit :
1. Appeler `image_stats` : vérifier que `frac_saturated < 0.001` et noter `noise_sigma_mad`.
2. Appeler `diagnose_image` (et ouvrir l'aperçu JPEG `stretch="auto"` si vision active) pour vérifier l'absence de bandes, de satellites résiduels ou d'étoiles filées.

---

## Étape 4 : Alignement inter-filtres et Recadrage commun (Crop)

Si plusieurs filtres ont été empilés, ils doivent être superposés au pixel près et débarrassés de leurs bordures noires **avant** tout traitement linéaire ou étirement :

1. **Mesurer le décalage initial :** Appeler `measure_shift` entre le filtre de référence (ex. `Ha` ou `L`/`R`) et chaque autre filtre.
2. **Aligner les stacks entre eux :**
   - Créer un dossier `stacks_aligned/` contenant uniquement les `stack_<FILTRE>.fit` à aligner.
   - Lancer `run_siril` dans `workdir="stacks_aligned"` :
     ```
     convert align
     register align -2pass
     seqapplyreg align
     ```
   - Vérifier avec `measure_shift` que le décalage entre les `r_align_*.fit` est tombé à `< 1.5 px`.
3. **Calculer et appliquer le recadrage commun (`valid_area`) :**
   - Appeler `valid_area` sur la liste de tous les fichiers alignés (ou sur le stack unique s'il n'y a qu'un seul filtre).
   - Si `status` indique des bords à rogner, appliquer la commande `crop` proposée (`crop_if_origin_top_left`) à **toutes** les images via `run_siril` :
     ```
     load r_align_00001.fit
     <commande crop>
     save stack_<FILTRE1>_clean
     ```
   - **Règle d'arrêt précoce (anti-sur-rogne) :** Relancer `valid_area` **une seule fois** après le premier crop. Si des marges résiduelles restent sur un seul filtre (marge < 5 % de la dimension de l'image), **ne pas continuer à itérer** : accepter ces bords résiduels plutôt que de sacrifier une partie substantielle de l'image sur tous les filtres. Le recadrage est considéré validé lorsque les marges invalides tombent à `0` sur la majorité des filtres, ou restent sous 5 % de la dimension sur un filtre unique.
   - **Validation obligatoire :** Relancer `valid_area` sur les fichiers `stack_<FILTRE>_clean.fit`.
     - Si les marges tombent à `0` : le recadrage est validé.
     - Si une marge reste non nulle (convention d'origine inversée) : recharger les `r_align_*` et appliquer `crop_if_origin_bottom_left`.

## Livrable de fin de skill

À l'issue de ce skill, le dossier `stacks_aligned/` contient les fichiers `stack_<FILTRE>_clean.fit` :
- Strictement linéaires (32 bits),
- Alignés entre eux à `< 1 px`,
- Aux dimensions strictement identiques et sans aucune bordure noire ou bruitée,
prêts pour `siril-linear-enhancement`.
