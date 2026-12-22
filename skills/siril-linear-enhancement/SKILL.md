---
name: siril-linear-enhancement
description: Traitement linéaire automatique sur les stacks alignés et recadrés dans Siril via les scripts Python intégrés GraXpert-AI (retrait de gradient + débruitage) et BlurXTerminator (déconvolution CLI silencieuse), avec contrôle qualité via compare_images.
---

# Skill : Traitement Linéaire IA (GraXpert + BlurXTerminator)

Ce skill applique le retrait de gradient, le débruitage linéaire modéré et la déconvolution sur chaque stack linéaire recadré (`stack_<FILTRE>_clean.fit`) avant la séparation StarNet ou l'étirement GHS.

## Garde-fous absolus (Règles apprises)

1. **Interdiction du terminal système pour chercher les scripts :** Ne jamais utiliser `PowerShell`, `bash` ou `list_files` pour chercher `GraXpert-AI.py` ou `BlurXTerminator.py` (ils sont stockés hors du workspace). Utiliser **exclusivement** l'outil MCP `list_siril_scripts()`.
2. **Mode CLI silencieux obligatoire pour BlurXTerminator :** Ne jamais lancer `pyscript RC-Astro/BlurXTerminator.py` sans argument, car cela ouvre une fenêtre GUI bloquante. Toujours lui passer les drapeaux CLI (`--sn 0.45 --ss 0.25 --ansp`) pour déclencher l'exécution silencieuse en arrière-plan.
3. **Débruitage linéaire modéré (`strength=0.5`) :** Ne jamais pousser le débruitage linéaire au-delà de `0.55`, afin de préserver les micro-filaments et de laisser le nettoyage final à Phos après l'étirement.

4. **Interdiction d'improviser (MCP + skills uniquement) :** N'utilise **jamais** de script système (`.ssf`, PowerShell, bash, terminal direct) pour piloter Siril. Toute commande doit passer par le serveur MCP `run_siril` et être couverte par un skill chargé. En cas d'échec (timeout, erreur, comportement inattendu), **s'arrêter et poser une question à l'utilisateur** plutôt que d'improviser un contournement.

---

## Prérequis MCP

- Au démarrage du skill, appeler `list_siril_scripts()` pour confirmer les chemins relatifs exacts des scripts installés (généralement `processing/GraXpert-AI.py` et `RC-Astro/BlurXTerminator.py`).

## Protocole par filtre (sur `stacks_aligned/stack_<FILTRE>_clean.fit`)

### Étape 1 : Retrait de gradient (`processing/GraXpert-AI.py -bge`)
1. Exécuter via `run_siril` (dans `workdir="stacks_aligned"`) :
   ```
   load stack_<FILTRE>_clean.fit
   pyscript processing/GraXpert-AI.py -bge -smoothing=0.5 -correction=Subtraction
   save stack_<FILTRE>_bge
   ```
2. Suivre avec `job_status(wait_seconds=55)` jusqu'à la fin du traitement IA.
3. **Contrôle qualité :** Appeler `compare_images(reference="stacks_aligned/stack_<FILTRE>_clean.fit", candidate="stacks_aligned/stack_<FILTRE>_bge.fit", ignore_background=True)` et vérifier qu'aucune altération de structure n'est signalée.

### Étape 2 : Débruitage linéaire modéré (`processing/GraXpert-AI.py -denoise`)
1. Appliquer un débruitage modéré (`strength=0.5`) :
   ```
   load stack_<FILTRE>_bge.fit
   pyscript processing/GraXpert-AI.py -denoise -strength=0.5
   save stack_<FILTRE>_denoise
   ```
2. Suivre avec `job_status(wait_seconds=55)`.

### Étape 3 : Déconvolution silencieuse (`RC-Astro/BlurXTerminator.py`)
1. Exécuter `BlurXTerminator.py` en mode CLI silencieux sur l'image encore strictement linéaire :
   ```
   load stack_<FILTRE>_denoise.fit
   pyscript RC-Astro/BlurXTerminator.py --sn 0.45 --ss 0.25 --ansp
   save stack_<FILTRE>_linear_ready
   ```
   *(Options de réglage selon l'image : `--sn` entre `0.40` et `0.50` pour les structures non stellaires, `--ss` entre `0.20` et `0.30` pour le piqué stellaire).*
2. Suivre avec `job_status(wait_seconds=55)`.
3. **Contrôle anti-artefacts obligatoire :**
   - Appeler `compare_images(reference="stacks_aligned/stack_<FILTRE>_denoise.fit", candidate="stacks_aligned/stack_<FILTRE>_linear_ready.fit", flux_tolerance=0.25)` pour vérifier l'absence de `CREUX SOMBRES AUTOUR DES ÉTOILES (ringing)`.
   - Si un flag `ringing` apparaît : relancer l'étape 3 avec des valeurs plus douces (`--sn 0.35 --ss 0.15 --ansp`).
   - Appeler `star_stats(file="stacks_aligned/stack_<FILTRE>_linear_ready.fit")` pour confirmer la baisse de la `FWHM` en pixels.

## Livrable de fin de skill

Chaque couche linéaire est sauvegardée sous `stacks_aligned/stack_<FILTRE>_linear_ready.fit`, prête pour :
- `siril-starless-workflow` (Phase 1) si `STARLESS = true`,
- ou directement `siril-ghs-iterative` si `STARLESS = false`.
