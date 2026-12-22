---
name: siril-starless-workflow
description: Séparation étoiles/nébuleuse via StarNet en phase linéaire et réintégration harmonieuse des étoiles en fin de traitement dans Siril MCP.
---

# Skill : Workflow Starless (StarNet)

> **Note sur les cibles à cœur ultra-lumineux (M42, M31, amas globulaires) :** Sur des cibles présentant des micro-jets ou fronts d'onde de choc très serrés au cœur, StarNet peut confondre ces micro-structures avec des étoiles et laisser de légères cicatrices claires. Sur ces cibles, privilégier `STARLESS = false` (ou valider attentivement l'aperçu `starless_*` avant de poursuivre).
>
> **Cible dont le sujet est les étoiles elles-mêmes (amas ouvert, amas globulaire, champ stellaire) avec peu ou pas de nébulosité :** fixer `STARLESS = false`. StarNet est conçu pour retirer les étoiles et révéler la nébuleuse ; sur un amas d'étoiles, il retirerait le sujet lui-même. Garder les étoiles et protéger les hautes lumières via le paramètre `HP` dans `siril-ghs-iterative` plutôt que de séparer étoiles / nébuleuse.

---

## Règle Impérative : Interdiction d'improviser

**Interdiction d'improviser (MCP + skills uniquement) :** N'utilise **jamais** de script système (`.ssf`, PowerShell, bash, terminal direct) pour piloter Siril. Toute commande doit passer par le serveur MCP `run_siril` et être couverte par un skill chargé. En cas d'échec (timeout, erreur, comportement inattendu), **s'arrêter et poser une question à l'utilisateur** plutôt que d'improviser un contournement.

## Phase 1 : Extraction en Linéaire (avant GHS)
1. Charger `stack_<FILTRE>_linear_ready.fit` (ou `RGB_linear_calibrated.fit`).
2. **Option `-stretch` obligatoire :** Exécuter impérativement **`starnet -stretch`** (jamais `starnet` seul sur une image linéaire, car l'absence de pré-étirement MTF écrase le fond de ciel à zéro et aspire les nébulosités diffuses dans le `starmask`).
3. **Contrôle qualité immédiat après extraction :**
   - Vérifier la présence des deux fichiers générés (`starless_<nom>.fit` et `starmask_<nom>.fit`).
   - Appeler `image_stats` sur `starless_<nom>.fit` : **`frac_zero` doit être `< 0.05`**. Si `frac_zero > 0.10`, l'extraction a clippé le fond (option `-stretch` omise) : rejeter et relancer avec `starnet -stretch`.
   - Inspecter `preview(file="starmask_<nom>.fit", stretch="auto")` pour vérifier que le masque ne contient que les étoiles ponctuelles et non les draperies de la nébuleuse.
4. Envoyer `starless_<nom>.fit` dans `siril-ghs-iterative` (sans valeur `SP` fixe inventée ; calculer `SP = median + k * MAD` comme prescrit dans `siril-ghs-iterative`).

## Phase 2 : Réintégration Complète et Naturelle des Étoiles (en fin de traitement)
1. **Assemblage du masque d'étoiles complet (3 canaux) :**
   - En Narrowband tricolore (`SHO`, `HSO`), assembler les **3 masques d'étoiles** (`starmask_SII`, `starmask_Ha`, `starmask_OIII`) via `rgbcomp` afin de récupérer 100 % des étoiles fines du champ (jamais le seul masque `Ha` qui manque d'étoiles fines) :
     ```
     rgbcomp starmask_<SII>.fit starmask_<Ha>.fit starmask_<OIII>.fit -out=starmask_rgb
     ```
   - En HOO bicolore, utiliser `rgbcomp starmask_<Ha>.fit starmask_<OIII>.fit starmask_<OIII>.fit -out=starmask_rgb`. En RGB, utiliser directement `starmask_RGB_linear_calibrated.fit`.
2. **Étirement contrôlé en 2 passes GHS (pour révéler toutes les étoiles fines sans halos) :**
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
     save starmask_stretched
     ```
3. **Équilibrage naturel des couleurs stellaires (Narrowband uniquement — ne pas désaturer à -1.0) :**
   - En Narrowband (`SHO`, `HOO`, `HSO`), supprimer les teintes vertes et roses/magenta artificielles des étoiles via `rmgreen 1 0.85` suivi d'une inversion anti-magenta (`split` → `pm "1 - $...$"` → `rgbcomp` → `rmgreen 1 0.85` → ré-inversion) et d'une saturation douce (`satu 0.15 1.0`), afin de convertir les étoiles roses/jaunes en teintes stellaires naturelles (blanc, or, bleu pâle).
   - **Contrôle visuel obligatoire :** Appeler `preview(file="starmask_stretched.fit", stretch="none")` pour vérifier que le champ d'étoiles complet est bien visible sur fond noir (`median <= 0.015`).
4. **Fusion écran (`screen`) avec la nébuleuse finale :**
   - Assembler la nébuleuse finale traitée (`<compose_starless>.fit`) et le masque d'étoiles étiré (`starmask_stretched.fit`) via PixelMath (`pm`) en mode écran (`screen`) :
     ```
     load <compose_starless>.fit
     pm "1 - (1 - $<compose_starless>$) * (1 - $starmask_stretched$)"
     save <compose_with_stars_v1>
     ```
   - Inspecter `preview(file="<compose_with_stars_v1>.fit", stretch="none")` pour vérifier la finesse et la densité du champ d'étoiles.
