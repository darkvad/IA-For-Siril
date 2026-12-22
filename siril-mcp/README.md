# Serveur MCP Siril

Permet à Claude de piloter Siril : lancer des commandes, suivre les logs, lire des statistiques
d'image et **regarder** des aperçus à chaque étape. Windows d'abord, Linux avec le même code.

## Outils exposés

| Outil | Rôle |
|---|---|
| `siril_info` | Vérifie la config (version de Siril, workspace, plateforme) |
| `list_files` | Liste les fichiers du workspace (filtre glob) |
| `list_siril_scripts` | Liste les scripts installés dans Siril (noms utilisables avec `pyscript` / `@`) |
| `run_siril` | Exécute des commandes Siril (liste blanche), en arrière-plan si c'est long |
| `job_status` / `cancel_job` | Suit ou arrête un job en cours |
| `image_stats` | Médiane, bruit, percentiles, pixels saturés, par canal (FITS) |
| `star_stats` | Nombre d'étoiles et FWHM (en pixels) via `findstar`, plus les stats de Siril (`bgnoise`) |
| `diagnose_image` | Diagnostic chiffré : surétirement, dégradé, canaux décalés, étoiles de couleur pure, bandes |
| `measure_shift` | Décalage en pixels entre deux images de même taille (par corrélation de phase) |
| `valid_area` | Bords sans données et rectangle d'intersection des zones valides de plusieurs images (avec la commande `crop`) |
| `wait_for_file` | Attend qu'un fichier apparaisse ou soit remplacé (étape manuelle de l'utilisateur) |
| `list_jobs` / `read_job_log` | Historique des jobs Siril passés et lecture de leurs journaux |
| `preview` | Aperçu JPEG étiré, avec zoom (`crop`) ; renvoyé en image ou enregistré sur disque (voir ci-dessous) |

## Installation sous Windows

1. Copie le dossier `siril-mcp` par exemple dans `C:\Astro\siril-mcp`.
2. Dans PowerShell :
   ```
   cd C:\Astro\siril-mcp
   py -3 -m venv .venv
   .venv\Scripts\pip install -r requirements.txt
   ```
3. Vérifie que `siril-cli.exe` existe dans le dossier `bin` de ton installation de Siril
   (en général `C:\Program Files\SiriL\bin\`). Siril 1.2 ou plus récent est requis.
4. Ajoute le serveur dans `%APPDATA%\Claude\claude_desktop_config.json` :
   ```json
   {
     "mcpServers": {
       "siril": {
         "command": "C:\\Astro\\siril-mcp\\.venv\\Scripts\\python.exe",
         "args": ["C:\\Astro\\siril-mcp\\siril_mcp_server.py"],
         "env": {
           "SIRIL_WORKSPACE": "C:\\Astro\\workspace",
           "SIRIL_CMD": "C:\\Program Files\\SiriL\\bin\\siril-cli.exe"
         }
       }
     }
   }
   ```
5. Redémarre Claude Desktop, puis demande-moi d'appeler `siril_info`.

## Clients qui ne transmettent pas les images des outils MCP (ex. Cline)

Certains clients reçoivent l'image de `preview` mais ne la donnent pas au modèle sous forme
d'image : le modèle voit du texte base64 tronqué. Dans ce cas, ajoute dans le bloc `env` de la
config du serveur :

```
"SIRIL_PREVIEW_MODE": "file"
```

`preview` enregistre alors le JPEG dans `<workspace>\.siril_mcp\previews\` (60 derniers conservés)
et ne renvoie que le chemin : plus de base64 qui encombre le contexte. Le modèle peut tenter de
lire le fichier avec l'outil de lecture de fichiers du client ; sinon `diagnose_image` lui donne
les défauts principaux en chiffres. Valeurs possibles : `inline` (défaut), `file`, `both`.

## Version Linux (plus tard)

Le code est le même, seule la configuration change :
```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```
- `siril-cli` s'installe avec le paquet `siril` (apt) ; sinon renseigner `SIRIL_CMD`.
- Pour Flatpak : `SIRIL_CMD="flatpak run --command=siril-cli org.free_astro.siril"`
  (le workspace doit alors être accessible au bac à sable Flatpak).
- Claude Desktop n'existe pas officiellement sous Linux : utilise Claude Code, par exemple
  ```
  claude mcp add siril -e SIRIL_WORKSPACE=/home/alain/astro -- /chemin/.venv/bin/python /chemin/siril_mcp_server.py
  ```

## Sécurité

- Seules les commandes de la liste blanche passent (`ALLOWED_COMMANDS` dans le code). Pas de
  `pyscript`/`python`. Pour en autoriser d'autres : variable `SIRIL_EXTRA_COMMANDS=cmd1,cmd2`.
- Tout chemin doit rester dans `SIRIL_WORKSPACE` (les `..`, chemins absolus extérieurs et
  lettres de lecteur sont refusés).
- Les commandes qui exécutent un script (`pyscript` et `@`) sont interdites par défaut, car elles
  lanceraient du code. Deux façons de les autoriser, à choisir selon la confiance que tu accordes :
  - `SIRIL_ALLOW_ALL_SCRIPTS=1` : tous les scripts installés dans Siril, appelés par leur simple nom
    (jamais par un chemin ni avec `..`, donc seulement ceux que Siril trouve dans ses propres dossiers
    de scripts) ;
  - `SIRIL_ALLOWED_PYSCRIPTS=Nom1.py;Nom2.ssf` : seulement ceux que tu listes (nom ou chemin complet ;
    séparateur `;` sous Windows, `:` sous Linux).
  Dans les deux cas, les arguments de type chemin doivent rester dans le workspace. Un script
  s'exécute avec tes droits (fichiers, réseau) : c'est le choix de confiance que tu fais.
  `SIRIL_SCRIPT_DIRS` indique à l'outil `list_siril_scripts` où chercher les scripts (sinon il
  essaie les emplacements habituels).
- Un seul job Siril à la fois ; timeout par défaut 1 h (`SIRIL_TIMEOUT`).
- Scripts et logs complets de chaque job : `<workspace>/.siril_mcp/`.
- Évite les espaces dans les noms de fichiers.

## Ce qui est testé et ce qui reste à valider

Testé ici (Linux, faux `siril-cli`) : validation des commandes, blocage des chemins, flux des
jobs, stats, aperçus et zoom. **Pas encore testé avec un vrai Siril ni sous Windows.** À vérifier
chez toi :
1. `siril_info` renvoie bien la version de Siril ;
2. un `run_siril` simple (`load`, `stat`, `savefits`) s'exécute et le log est lisible ;
3. l'orientation de l'aperçu (le code retourne l'image si `ROWORDER` vaut `BOTTOM-UP`).

`star_stats` a été écrit à partir d'un vrai log Siril 1.4.5 (français) et testé sur ce format et sur
une variante anglaise supposée. Pas encore vérifié : le comportement de `findstar` sur une image couleur
(paramètre `layer`). La rondeur des étoiles n'est pas dans le log : elle demanderait d'exploiter
`findstar -out=` (fichier de résultats), à regarder si besoin.
