---
name: siril-starless-workflow
description: Séparation étoiles/nébuleuse via StarNet en phase linéaire et réintégration harmonieuse des étoiles en fin de traitement dans Siril MCP.
---

# Skill : Workflow Starless (StarNet)

## Phase 1 : Extraction en Linéaire (avant GHS)
1. Charger `stack_<FILTRE>_linear_ready.fit` (ou `RGB_linear_calibrated.fit`).
2. Exécuter **`starnet -stretch`** (l'option **`-stretch` est strictement obligatoire** en linéaire : elle pré-étire temporairement l'image pour StarNet puis remet automatiquement la nébuleuse `starless_*` et le masque `starmask_*` en linéaire. Ne jamais exécuter `starnet` sans `-stretch` sur une image linéaire, sous peine d'écraser 90 % du fond à zéro et d'aspirer les draperies dans le masque d'étoiles).
3. Vérifier la présence des deux fichiers générés (`starless_<nom>.fit` / `.fits` et `starmask_<nom>.fit` / `.fits` dans `saved_files`).
4. **Contrôle qualité immédiat obligatoire (anti-écrasement) :**
   - Appeler `image_stats` sur `starless_<nom>` : vérifier que **`frac_zero < 0.05`**. Si `frac_zero > 0.10`, l'option `-stretch` a été omise ou a échoué : rejeter les fichiers et ne pas poursuivre vers le GHS.
   - Inspecter `preview(..., stretch="auto")` sur `starmask_<nom>` et `starless_<nom>` : le masque d'étoiles ne doit contenir **que des étoiles ponctuelles** (aucune draperie ni trou noir).
5. Envoyer `starless_<nom>` dans `siril-ghs-iterative` (en conservant le préfixe `starless_` sur tous les fichiers produits).

## Phase 2 : Réintégration des Étoiles (en fin de traitement)
1. **Préparation du masque d'étoiles :**
   - En Narrowband (`SHO_Foraxx`, `HOO_*`), utiliser le masque issu de **`Ha`** (`starmask_stack_Ha_linear_ready`) dupliqué en 3 canaux (`rgbcomp starmask_Ha starmask_Ha starmask_Ha -out=starmask_rgb`) pour obtenir des étoiles blanches et fines sans halos colorés.
   - En RGB, assembler `starmask_R`, `starmask_G`, `starmask_B` via `rgbcomp`.
2. Étirer séparément et modérément le masque d'étoiles (`starmask_rgb`) via un léger `ght` (`-D=3.2 -B=2.5 -LP=0 -SP=<median + 2*MAD> -HP=0.88`, suivi d'un recalage `linstretch -BP` si `median > 0.005`) pour conserver des étoiles fines et ponctuelles sans halos.
3. Assembler la nébuleuse finale traitée (`compose_final.fit`) et le masque d'étoiles étiré (`starmask_stretched.fit`) via PixelMath (`pm`) en mode écran (`screen`) :
   ```
   load compose_final.fit
   pm "1 - (1 - $compose_final$) * (1 - $starmask_stretched$)"
   save compose_with_stars_v1
   ```
