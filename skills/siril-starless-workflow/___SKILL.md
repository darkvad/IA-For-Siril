---
name: siril-starless-workflow
description: Séparation étoiles/nébuleuse via StarNet en phase linéaire et réintégration harmonieuse des étoiles en fin de traitement dans Siril MCP.
---

# Skill : Workflow Starless (StarNet)

## Phase 1 : Extraction en Linéaire (avant GHS)
1. Charger `stack_<FILTRE>_linear_ready.fit` (ou `RGB_linear_calibrated.fit`).
2. **Option `-stretch` obligatoire :** Exécuter impérativement **`starnet -stretch`** (jamais `starnet` seul sur une image linéaire, car l'absence de pré-étirement MTF écrase le fond de ciel à zéro et aspire les nébulosités diffuses dans le `starmask`).
3. **Contrôle qualité immédiat après extraction :**
   - Vérifier la présence des deux fichiers générés (`starless_<nom>.fit` et `starmask_<nom>.fit`).
   - Appeler `image_stats` sur `starless_<nom>.fit` : **`frac_zero` doit être `< 0.05`**. Si `frac_zero > 0.10`, l'extraction a clippé le fond (option `-stretch` omise) : rejeter et relancer avec `starnet -stretch`.
   - Inspecter `preview(file="starmask_<nom>.fit", stretch="auto")` pour vérifier que le masque ne contient que les étoiles ponctuelles et non les draperies de la nébuleuse.
4. Envoyer `starless_<nom>.fit` dans `siril-ghs-iterative` (sans valeur `SP` fixe inventée ; calculer `SP = median + k * MAD` comme prescrit dans `siril-ghs-iterative`).

## Phase 2 : Réintégration Complète des Étoiles (en fin de traitement)
1. **Assemblage du masque d'étoiles complet (3 canaux) :**
   - En Narrowband tricolore (`SHO`, `HSO`), assembler les **3 masques d'étoiles** (`starmask_SII`, `starmask_Ha`, `starmask_OIII`) via `rgbcomp` afin de récupérer 100 % des étoiles fines du champ et des teintes stellaires naturelles (jamais le seul masque `Ha` qui manque d'étoiles fines) :
     ```
     rgbcomp starmask_<SII>.fit starmask_<Ha>.fit starmask_<OIII>.fit -out=starmask_rgb
     ```
   - En HOO bicolore, utiliser `rgbcomp starmask_<Ha>.fit starmask_<OIII>.fit starmask_<OIII>.fit -out=starmask_rgb`. En RGB, utiliser directement `starmask_RGB_linear_calibrated.fit`.
2. **Étirement contrôlé en 2 passes GHS (pour révéler toutes les étoiles fines sans halos) :**
   - Les masques d'étoiles sortent de StarNet en linéaire très sombre : une seule passe à `D=3.2` laisse 90 % des étoiles fines invisibles.
   - Lire `image_stats` sur `starmask_rgb.fit` (`SP_1 = median + 2.0 * MAD`) et exécuter **2 passes GHS** :
     ```
     load starmask_rgb.fit
     ght -D=5.0 -B=4.0 -LP=0 -SP=<SP_1> -HP=0.85
     save starmask_p1
     ```
     Puis relire `image_stats` (`SP_2 = median + 1.5 * MAD`) :
     ```
     load starmask_p1.fit
     ght -D=2.5 -B=2.0 -LP=0 -SP=<SP_2> -HP=0.90
     rmgreen 1 0.50
     save starmask_stretched
     ```
   - **Contrôle visuel obligatoire :** Appeler `preview(file="starmask_stretched.fit", stretch="none")` pour vérifier que le champ d'étoiles complet (étoiles brillantes et étoiles fines) est bien visible sur fond noir (`median <= 0.015`). Si les étoiles fines manquent encore, ajouter une passe douce `ght -D=1.8 -B=1.5 -LP=0 -SP=<SP_3> -HP=0.92`.
3. **Fusion écran (`screen`) avec la nébuleuse finale :**
   - Assembler la nébuleuse finale traitée (`<compose_starless>.fit`) et le masque d'étoiles étiré (`starmask_stretched.fit`) via PixelMath (`pm`) en mode écran (`screen`) :
     ```
     load <compose_starless>.fit
     pm "1 - (1 - $<compose_starless>$) * (1 - $starmask_stretched$)"
     save <compose_with_stars_v1>
     ```
   - Inspecter `preview(file="<compose_with_stars_v1>.fit", stretch="none")` pour vérifier la finesse et la densité du champ d'étoiles.
