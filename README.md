# IA-For-Siril

Automatisation complète du traitement astrophotographique sous **Siril (1.4.5+)** pilotée par **Hermes Agent**, un proxy **LiteLLM** multi-modèles et le serveur **Siril MCP**.

Ce dépôt centralise l'ensemble des fichiers nécessaires pour reproduire une chaîne de traitement déterministe, reproductible et sécurisée sous **Windows** et **Linux (Ubuntu 26.04+)** : calibration, empilement, extraction linéaire, workflow starless, étirement GHS itératif et composition couleur (SHO, HSS, LRGB) avec retouches versionnées.

---

## Architecture du système

```text
+-------------------------------------------------------------------+
|                     Utilisateur (Terminal CLI)                    |
+---------------------------------+---------------------------------+
                                  |
                                  v
+-------------------------------------------------------------------+
|                        Hermes Agent (CLI)                         |
|  - Persona & Règles strictes : SOUL.md                            |
|  - Compétences métier : skills/ (calibration -> composition)      |
|  - Fenêtre de contexte étendue : 262 144 tokens                   |
+----------------+---------------------------------+----------------+
                 |                                 |
    API OpenAI   |                                 | Protocole MCP (stdio)
  (127.0.0.1:4001)                                 |
                 v                                 v
+---------------------------------+ +-------------------------------+
|       Proxy LiteLLM (Local)     | |       Serveur Siril MCP       |
|  - Principal : Nemotron 3.5 VL  | |  - siril_mcp_server.py        |
|  - Secours Vision : Groq Qwen   | |  - Pilotage siril-cli 1.4.5+  |
|  - Routage & Fallbacks 503      | |  - Workspace isolé & sécurisé |
+---------------------------------+ +-------------------------------+
```

---

## Structure du dépôt

* **`hermes/`** : Fichiers de configuration de l'agent et modèles prêts à l'emploi :
  * `SOUL.md` : Règles impératives de l'agent astrophotographe (interdiction d'écrasement, calcul dynamique des points de symétrie GHS, attente de validation humaine, interdiction d'exécuter `siril-cli` hors MCP).
  * `config.windows.example.yaml` / `config.linux.example.yaml` : Configurations complètes de Hermes Agent adaptées à chaque système.
  * `hermes.env.example` : Variables d'environnement de connexion au proxy LiteLLM.
  * `litellm_config.example.yaml` / `litellm.env.example` : Configuration du proxy LiteLLM avec bascule automatique (`fallbacks`) entre modèles gratuits/payants et gestion des clés API.
* **`siril-mcp/`** : Serveur Model Context Protocol (`siril_mcp_server.py`) exposant les 20 outils de pilotage et de diagnostic (`run_siril`, `image_stats`, `star_stats`, `diagnose_image`, `compare_images`, `preview`, etc.) à `siril-cli`.
* **`skills/`** : Compétences modulaires au format `agentskills.io` exécutées séquentiellement par Hermes :
  1. `siril-calibration-stacking` : Calibration (Darks/Flats/Bias), sélection automatique de la meilleure référence (`seqfindstar` -> `setref`), alignement, contrôle de rendement post-`register` et empilement 32-bit.
  2. `siril-linear-enhancement` : Alignement inter-filtres, recadrage commun, retrait de gradient (`GraXpert -bge`), débruitage linéaire (`GraXpert -denoise`) et déconvolution (`BlurXTerminator`).
  3. `siril-starless-workflow` : Séparation nébuleuse / étoiles via StarNet++ (`STARLESS=true`) ou maintien en mode combiné (`STARLESS=false`).
  4. `siril-ghs-iterative` : Étirement non-linéaire progressif par paliers (`ght`) avec recalcul dynamique du point de symétrie `SP` via `image_stats` et protection des hautes lumières (`HP`).
  5. `siril-color-composition` : Assemblage couleur (SHO Hubble, HSS, LRGB), SCNR (`rmgreen`), correction anti-magenta par double inversion PixelMath et retouches esthétiques versionnées (`v1` -> `vn`, incluant la compression des hautes lumières pour le cœur des objets brillants).
* **`docs/`** : Documentation détaillée :
  * [Guide d'installation complet (Windows & Linux)](docs/INSTALLATION.md)
  * [Guide de configuration avancée & fiabilisation (Windows & Linux)](docs/CONFIGURATION.md)

---

## Démarrage rapide

1. **Installer les prérequis et les trois composants** (Siril 1.4.5+, LiteLLM, `siril-mcp`, Hermes Agent) en suivant le [Guide d'installation](docs/INSTALLATION.md).
2. **Déployer les fichiers de configuration** à partir des gabarits du dossier `hermes/` en suivant le [Guide de configuration](docs/CONFIGURATION.md).
3. **Vérifier l'état complet de l'installation :**
   ```bash
   hermes doctor
   hermes skills list
   ```
4. **Démarrer une session de traitement :**
   ```bash
   hermes
   ```
   Puis dans l'invite Hermes :
   ```text
   Appelle siril_info et list_files pour vérifier la version de Siril détectée et l'accès à mon workspace.
   ```

---

## Licence

Ce projet est distribué sous licence **GNU General Public License v2.0** (voir le fichier `LICENSE`).
