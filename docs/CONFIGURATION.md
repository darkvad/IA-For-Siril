# Guide de configuration et fiabilisation (Windows & Linux)

Ce document décrit les fichiers de configuration de **Hermes Agent** et de **LiteLLM**, ainsi que les verrous indispensables pour éviter toute dérive du modèle lors de longs traitements astrophotographiques.

Les gabarits complets prêts à copier se trouvent dans le répertoire `hermes/` du dépôt :
* `hermes/hermes.env.example`
* `hermes/config.windows.example.yaml`
* `hermes/config.linux.example.yaml`
* `hermes/litellm_config.example.yaml`
* `hermes/litellm.env.example`

---

## 1. Connexion Hermes -> LiteLLM (`.env`)

Placer ce fichier dans :
* **Windows :** `%LOCALAPPDATA%\hermes\.env` (`C:\Users\<utilisateur>\AppData\Local\hermes\.env`)
* **Linux :** `~/.hermes/.env`

```env
OPENAI_BASE_URL=http://127.0.0.1:4001/v1
OPENAI_API_KEY=sk-VOTRE_CLE_MAITRE_LITELLM
```

> **Note :** Ne pas dupliquer `base_url` ni `api_key` dans `config.yaml` ; laisser `.env` comme source unique d'authentification pour le fournisseur `custom`.

---

## 2. Les 5 verrous de fiabilité dans `config.yaml`

Pour qu'un modèle gratuit ou intermédiaire (27B à 120B paramètres) suive strictement les 5 skills sans oublier de règles au bout de 20 tours, cinq réglages critiques sont intégrés aux fichiers d'exemple :

1. **`context_length: 262144` (sous `model:`) :**
   Débloque la fenêtre native de 256K tokens de `nemotron-3.5-super-vl-120b-a12b` (plafonnée à 131K par défaut sur les endpoints `custom`).
2. **`compression.threshold: 0.85` :**
   Retarde le résumé automatique de l'historique à 85 % du contexte (~222K tokens utiles) afin d'éviter que Hermes ne compresse et n'efface le contenu du `SKILL.md` lu en début d'étape.
3. **`lazy: false` et `keepalive_interval: 30` (sous `mcp_servers.siril:`) :**
   Désactive le chargement différé des outils MCP et maintient le sous-processus `siril_mcp_server.py` actif en permanence. Sans cela, le modèle peut croire que le serveur MCP est absent et tenter de contourner par le terminal.
4. **Désactivation des skills intégrés inutiles (`skills.disabled` + `creation_nudge_interval: 0`) :**
   Élimine ~40 skills superflus (email, musique, web design, bureautique) du prompt système et empêche l'agent d'interrompre le pipeline pour créer des skills non demandés.
5. **Désactivation de `clarify` (retrait de `platform_toolsets.cli`) :**
   L'outil interactif `clarify` expire automatiquement après un délai et valide le choix par défaut en votre absence. En le retirant, Hermes pose ses questions en texte simple et attend indéfiniment votre validation écrite.

---

## 3. Configuration Hermes Agent : Windows vs Linux

### Extrait clé pour Windows (`%LOCALAPPDATA%\hermes\config.yaml`)
*(Voir le fichier complet `hermes/config.windows.example.yaml`)*

```yaml
model:
  provider: "custom"
  default: "act-nemotron-3-5"
  api_mode: "chat_completions"
  context_length: 262144

compression:
  enabled: true
  threshold: 0.85

platform_toolsets:
  cli: [web, terminal, file, skills, todo, memory, vision]

skills:
  creation_nudge_interval: 0
  external_dirs:
    - "C:/Users/<VOTRE_UTILISATEUR>/.agents/skills"

mcp_servers:
  siril:
    command: "C:/Astro/siril-mcp/.venv/Scripts/python.exe"
    args:
      - "C:/Astro/siril-mcp/siril_mcp_server.py"
    env:
      SIRIL_WORKSPACE: "C:/Astro/workspace"
      SIRIL_CMD: "C:/Program Files/SiriL/bin/siril-cli.exe"
      SIRIL_PREVIEW_MODE: "file"
      SIRIL_ALLOW_ALL_SCRIPTS: "1"
      SIRIL_ALLOWED_PYSCRIPTS: "BlurXTerminator.py"
    lazy: false
    keepalive_interval: 30
    timeout: 300
```

### Extrait clé pour Linux / Ubuntu (`~/.hermes/config.yaml`)
*(Voir le fichier complet `hermes/config.linux.example.yaml`)*

```yaml
model:
  provider: "custom"
  default: "act-nemotron-3-5"
  api_mode: "chat_completions"
  context_length: 262144

compression:
  enabled: true
  threshold: 0.85

platform_toolsets:
  cli: [web, terminal, file, skills, todo, memory, vision]

skills:
  creation_nudge_interval: 0
  external_dirs:
    - "/home/<VOTRE_UTILISATEUR>/.agents/skills"

mcp_servers:
  siril:
    command: "/home/<VOTRE_UTILISATEUR>/Astronomie/siril-mcp/.venv/bin/python"
    args:
      - "/home/<VOTRE_UTILISATEUR>/Astronomie/siril-mcp/siril_mcp_server.py"
    env:
      SIRIL_WORKSPACE: "/home/<VOTRE_UTILISATEUR>/Astronomie/workspace"
      SIRIL_CMD: "/usr/bin/siril-cli"
      SIRIL_PREVIEW_MODE: "file"
      SIRIL_ALLOW_ALL_SCRIPTS: "1"
      SIRIL_ALLOWED_PYSCRIPTS: "BlurXTerminator.py"
    lazy: false
    keepalive_interval: 30
    timeout: 300
```

> **Variables d'environnement MCP obligatoires :**
> * `SIRIL_ALLOW_ALL_SCRIPTS: "1"` et `SIRIL_ALLOWED_PYSCRIPTS` autorisent l'exécution de scripts Python externes (`pyscript`) comme `BlurXTerminator.py` ou `GraXpert-AI.py`.
> * `SIRIL_PREVIEW_MODE: "file"` permet à `mcp__siril__preview` d'enregistrer un aperçu JPEG dans le workspace pour inspection visuelle par le modèle multimodal.

---

## 4. Configuration du proxy LiteLLM et bascule Vision (`fallbacks`)

Les endpoints gratuits NVIDIA NIM renvoient parfois une erreur HTTP `503` (*`content safety screening is temporarily unavailable`*) lorsqu'une image est jointe à `nemotron-3.5-super-vl-120b-a12b`.

La configuration `hermes/litellm_config.example.yaml` résout ce problème de manière transparente en déclarant un modèle multimodal de secours sur **Groq** (`groq/qwen/qwen3.8-27b`) et en configurant un `fallback` automatique dans `router_settings:` :

```yaml
model_list:
  - model_name: act-nemotron-3-5
    litellm_params:
      model: nvidia_nim/nvidia/nemotron-3.5-super-vl-120b-a12b
      api_key: os.environ/NVIDIA_API_KEY

  - model_name: groq-qwen-vision
    litellm_params:
      model: groq/qwen/qwen3.8-27b
      api_key: os.environ/GROQ_API_KEY

router_settings:
  fallbacks:
    - {"act-nemotron-3-5": ["groq-qwen-vision"]}
```

Vous pouvez également basculer manuellement de modèle à tout moment en cours de session Hermes via la commande slash :
```text
/model groq-qwen-vision
```

---

## 5. Commandes utiles en session Hermes

* `/new` : Démarre une nouvelle session vierge (recommandé entre deux objets astronomiques) sans redémarrer le serveur MCP Siril.
* `/reload-mcp` : Recharge à chaud `mcp_servers` après une modification de `config.yaml`.
* `/paste` (ou `Ctrl + V` / `Alt + V`) : Colle une capture d'écran du presse-papiers directement dans le chat pour inspection visuelle.
* `/skills list` : Vérifie les compétences actives et désactivées.
