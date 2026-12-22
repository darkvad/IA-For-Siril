# Guide d'installation (Windows & Linux)

Ce guide détaille l'installation pas à pas de l'ensemble de la chaîne **Siril + Siril MCP + LiteLLM + Hermes Agent** sur **Windows (10/11)** et **Linux (Ubuntu 26.04+)**.

> **Important sur le port réseau :** Par défaut, NoMachine (`nxd`) ou d'autres services locaux occupent le port `4000`. Toute l'architecture de ce dépôt utilise le port **`4001`** (`127.0.0.1:4001`) pour le proxy LiteLLM afin d'éviter tout conflit.

---

## 1. Prérequis logiciels

### Windows
1. **Siril 1.4.5 ou supérieur :** Installer la version officielle Windows dans `C:\Program Files\SiriL\` (l'exécutable CLI doit être présent à `C:\Program Files\SiriL\bin\siril-cli.exe`).
2. **Scripts externes dans Siril :** Configurer dans Siril les chemins vers **GraXpert**, **StarNet++** et le script Python **BlurXTerminator** (`RC-Astro/BlurXTerminator.py`) si vous les utilisez.
3. **Python 3.11+ et Git :** Installés et accessibles depuis PowerShell.

### Linux (Ubuntu 26.04+)
1. **Installer Siril 1.4.5+ et les outils système :**
   ```bash
   sudo add-apt-repository ppa:lock042/siril -y
   sudo apt update && sudo apt install -y siril python3-venv python3-pip git curl
   ```
   Vérifier la présence du binaire CLI :
   ```bash
   which siril-cli
   # Résultat attendu : /usr/bin/siril-cli
   ```
2. **Scripts externes dans Siril :** Installer les versions Linux natives de **GraXpert**, **StarNet++** et **BlurXTerminator** et vérifier leur fonctionnement dans l'interface graphique de Siril avant d'automatiser.

---

## 2. Clonage du dépôt et installation de `siril-mcp`

### Windows (PowerShell)
```powershell
mkdir C:\Astro -Force
cd C:\Astro
git clone https://github.com/darkvad/IA-For-Siril.git

# Créer l'environnement virtuel dédié au serveur MCP
python -m venv C:\Astro\siril-mcp\.venv
Copy-Item C:\Astro\IA-For-Siril\siril-mcp\* C:\Astro\siril-mcp\ -Recurse -Force
C:\Astro\siril-mcp\.venv\Scripts\pip install -r C:\Astro\siril-mcp\requirements.txt

# Créer le workspace isolé de Siril
mkdir C:\Astro\workspace -Force
```

### Linux / Ubuntu (Bash)
```bash
mkdir -p ~/Astronomie
cd ~/Astronomie
git clone https://github.com/darkvad/IA-For-Siril.git

# Créer l'environnement virtuel dédié au serveur MCP
mkdir -p ~/Astronomie/siril-mcp
cp -r ~/Astronomie/IA-For-Siril/siril-mcp/* ~/Astronomie/siril-mcp/
python3 -m venv ~/Astronomie/siril-mcp/.venv
~/Astronomie/siril-mcp/.venv/bin/pip install -r ~/Astronomie/siril-mcp/requirements.txt

# Créer le workspace isolé de Siril
mkdir -p ~/Astronomie/workspace
```

---

## 3. Installation du proxy LiteLLM (port `4001`)

Le proxy LiteLLM permet d'unifier l'accès aux modèles gratuits et payants (NVIDIA NIM, Groq, DeepSeek, OpenRouter) et de gérer la bascule automatique (`fallbacks`) en cas d'indisponibilité d'un fournisseur.

### Windows (PowerShell)
```powershell
mkdir C:\IA\liteLLM -Force
python -m venv C:\IA\liteLLM\litellm-env
C:\IA\liteLLM\litellm-env\Scripts\pip install "litellm[proxy]"
```
Copier `hermes/litellm_config.example.yaml` vers `C:\IA\liteLLM\config.yaml` (ainsi que `custom_callbacks.py` si utilisé), renseigner vos clés API dans votre script lanceur PowerShell `start-litellm.ps1` et démarrer sur `127.0.0.1:4001`.

### Linux / Ubuntu (Bash + service `systemd`)
```bash
mkdir -p ~/IA
python3 -m venv ~/IA/litellm-env
~/IA/litellm-env/bin/pip install "litellm[proxy]"
```
1. Copier `hermes/litellm_config.example.yaml` vers `~/IA/config.yaml` et `hermes/litellm.env.example` vers `~/IA/.env` (renseigner vos clés et protéger avec `chmod 600 ~/IA/.env`).
2. Créer le script lanceur `~/IA/start-litellm.sh` :
   ```bash
   #!/usr/bin/env bash
   set -euo pipefail
   SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
   set -a
   source "$SCRIPT_DIR/.env"
   set +a
   export PYTHONPATH="$SCRIPT_DIR:${PYTHONPATH:-}"
   exec "$SCRIPT_DIR/litellm-env/bin/litellm" --config "$SCRIPT_DIR/config.yaml" --host 127.0.0.1 --port 4001
   ```
   Rendre exécutable : `chmod +x ~/IA/start-litellm.sh`.
3. **(Recommandé) Automatiser le démarrage via `systemd --user` :**
   Créer `~/.config/systemd/user/litellm.service` :
   ```ini
   [Unit]
   Description=LiteLLM Proxy (127.0.0.1:4001)
   After=network-online.target

   [Service]
   Type=simple
   WorkingDirectory=%h/IA
   ExecStart=%h/IA/start-litellm.sh
   Restart=on-failure
   RestartSec=5

   [Install]
   WantedBy=default.target
   ```
   Activer le service :
   ```bash
   mkdir -p ~/.config/systemd/user
   systemctl --user daemon-reload
   systemctl --user enable --now litellm.service
   ```

---

## 4. Installation de Hermes Agent, de `SOUL.md` et des Skills

### Windows (PowerShell)
1. **Installer Hermes Agent :**
   Suivre la procédure officielle Windows de Hermes Agent, puis interrompre l'assistant interactif (`Ctrl + C`) si vous utilisez directement les fichiers de ce dépôt.
2. **Déployer `SOUL.md` et les skills :**
   ```powershell
   # Copier la persona et les règles strictes
   Copy-Item C:\Astro\IA-For-Siril\hermes\SOUL.md "$env:LOCALAPPDATA\hermes\SOUL.md" -Force

   # Copier les 5 skills astrophotographiques
   mkdir "$env:USERPROFILE\.agents\skills" -Force
   Copy-Item C:\Astro\IA-For-Siril\skills\* "$env:USERPROFILE\.agents\skills\" -Recurse -Force
   ```
3. **Déployer la configuration :**
   Copier `hermes/config.windows.example.yaml` vers `$env:LOCALAPPDATA\hermes\config.yaml` et `hermes/hermes.env.example` vers `$env:LOCALAPPDATA\hermes\.env` (voir [CONFIGURATION.md](CONFIGURATION.md)).

### Linux / Ubuntu (Bash)
1. **Installer Hermes Agent :**
   ```bash
   git clone https://github.com/NousResearch/hermes-agent.git ~/.hermes/hermes-agent
   bash ~/.hermes/hermes-agent/scripts/install.sh
   ```
   *(Appuyer sur `Ctrl + C` lorsque `hermes setup` démarre afin de copier directement les fichiers préconfigurés).*
2. **Déployer `SOUL.md` et les skills :**
   ```bash
   mkdir -p ~/.hermes ~/.agents/skills
   cp ~/Astronomie/IA-For-Siril/hermes/SOUL.md ~/.hermes/SOUL.md
   cp -r ~/Astronomie/IA-For-Siril/skills/* ~/.agents/skills/
   ```
3. **Déployer la configuration :**
   Copier `hermes/config.linux.example.yaml` vers `~/.hermes/config.yaml` et `hermes/hermes.env.example` vers `~/.hermes/.env` en remplaçant `<VOTRE_UTILISATEUR>` par votre nom d'utilisateur Linux (voir [CONFIGURATION.md](CONFIGURATION.md)).

---

## 5. Validation post-installation

Exécuter dans votre terminal (PowerShell ou Bash) :
```bash
hermes doctor --fix
hermes skills list
```

Vérifier que :
* `API key or custom endpoint configured` est au vert (`✓`).
* `vision` est actif (`✓`).
* Seuls vos 5 skills `siril-*` et vos outils transverses utiles sont en statut `enabled` (tous les skills intégrés superflus étant désactivés).
