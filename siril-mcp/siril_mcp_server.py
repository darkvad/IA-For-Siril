#!/usr/bin/env python3
"""
siril_mcp_server.py - Serveur MCP pour piloter Siril depuis Claude.

Portable Windows / Linux : aucun chemin en dur, tout passe par des variables
d'environnement (voir README.md) et par pathlib.

Principe
--------
* Claude envoie des commandes Siril (liste blanche) via l'outil `run_siril`.
* Le serveur les écrit dans un script .ssf temporaire et lance `siril-cli -s`.
* Les calculs de stats et les aperçus sont faits en Python (astropy/numpy/Pillow),
  indépendamment de Siril, pour que Claude puisse "voir" l'image à chaque étape.
* Tout reste confiné dans SIRIL_WORKSPACE (aucun accès en dehors).

Variables d'environnement
-------------------------
SIRIL_WORKSPACE  Dossier racine de travail (défaut : ~/astro)
SIRIL_CMD        Chemin de siril-cli, ou commande complète (défaut : auto-détection)
SIRIL_TIMEOUT    Durée max d'un job en secondes (défaut : 3600)
SIRIL_PREVIEW_MODE  inline (défaut) | file | both : comment preview renvoie l'image
SIRIL_EXTRA_COMMANDS  Commandes Siril supplémentaires autorisées, séparées par des virgules
SIRIL_ALLOW_ALL_SCRIPTS  1 = autorise tous les scripts installés dans Siril (`pyscript` / `@` avec un simple
                    nom de script, jamais un chemin). Défaut : 0.
SIRIL_SCRIPT_DIRS  Dossiers de scripts de Siril pour l'outil list_siril_scripts (séparés par ';' / ':')
SIRIL_ALLOWED_PYSCRIPTS  Scripts que `pyscript` ou `@` peuvent lancer : nom tel qu'il apparaît dans Siril
                    (ex. MonScript.py) ou chemin complet, séparés par ';' sous Windows et ':' sous Linux.
                    Vide = exécution de scripts interdite.

Dépendances Python : mcp, numpy, astropy, Pillow  (voir requirements.txt)
"""
from __future__ import annotations

import functools
import inspect
import io
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import numpy as np
from astropy.io import fits
from mcp.server.fastmcp import FastMCP, Image as MCPImage
from PIL import Image as PILImage

SERVER_VERSION = "0.9.6"

# Les MCP en stdio utilisent stdout pour le protocole : on ne logge que sur stderr.
logging.basicConfig(stream=sys.stderr, level=logging.INFO,
                    format="[siril-mcp] %(levelname)s %(message)s")
log = logging.getLogger("siril-mcp")

IS_WINDOWS = os.name == "nt"
WORKSPACE = Path(os.environ.get("SIRIL_WORKSPACE", str(Path.home() / "astro"))).expanduser().resolve()
META_DIR = WORKSPACE / ".siril_mcp"          # scripts .ssf et logs complets
JOB_TIMEOUT = int(os.environ.get("SIRIL_TIMEOUT", "3600"))
PREVIEW_DIR = META_DIR / "previews"
# inline : image renvoyée dans la réponse MCP (Claude Desktop) ; file : JPEG enregistré sur disque,
# seul le chemin est renvoyé (clients qui ne transmettent pas les images MCP au modèle, ex. Cline) ;
# both : les deux.
PREVIEW_MODE = os.environ.get("SIRIL_PREVIEW_MODE", "inline").strip().lower()
MAX_COMMANDS = 200

mcp = FastMCP("siril")

TOOL_LOG = META_DIR / "tool_calls.jsonl"


def _log_tool_call(name: str, sig: inspect.Signature, args: tuple, kwargs: dict, t0: float,
                   result: object, error: Optional[BaseException]) -> None:
    """Journal d'audit : une ligne JSON par appel d'outil (nom, arguments, durée, début du résultat). Sert à
    vérifier après coup ce que le modèle a réellement fait. Ne doit jamais faire échouer un outil."""
    try:
        META_DIR.mkdir(parents=True, exist_ok=True)
        if TOOL_LOG.exists() and TOOL_LOG.stat().st_size > 5_000_000:
            TOOL_LOG.replace(META_DIR / "tool_calls.old.jsonl")
        try:
            bound = sig.bind_partial(*args, **kwargs)
            shown = {k: (v if isinstance(v, (int, float, bool, type(None))) else str(v)[:400])
                     for k, v in bound.arguments.items()}
        except TypeError:
            shown = {}
        rec = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "tool": name, "args": shown,
               "ms": int((time.time() - t0) * 1000), "ok": error is None,
               "result": (f"{type(error).__name__}: {error}" if error else str(result))[:240]}
        with open(TOOL_LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:  # noqa: BLE001
        pass


def tool(fn):
    """Déclare un outil MCP en le journalisant dans .siril_mcp/tool_calls.jsonl."""
    sig = inspect.signature(fn)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        t0 = time.time()
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            _log_tool_call(fn.__name__, sig, args, kwargs, t0, None, exc)
            raise
        _log_tool_call(fn.__name__, sig, args, kwargs, t0, result, None)
        return result

    return mcp.tool()(wrapper)


# --------------------------------------------------------------------------
# Liste blanche des commandes Siril
# --------------------------------------------------------------------------
# Volontairement exclues : pyscript / python (exécution de code), exit, et tout
# ce qui n'est pas listé. On peut en ajouter via SIRIL_EXTRA_COMMANDS.
ALLOWED_COMMANDS = {
    # navigation / fichiers
    "requires", "cd", "load", "save", "savefits", "savetif", "savetif8", "savetif32",
    "savejpg", "savepng", "close", "convert", "convertraw", "link",
    # prétraitement / empilement
    "calibrate", "calibrate_single", "preprocess", "preprocess_single", "register",
    "seqapplyreg", "stack", "stackall", "seqsubsky", "subsky", "seqclean", "cosme",
    "seqcosme", "seqcosme_cfa", "setref", "merge", "merge_cfa", "seqextract_haoiii",
    "extract_ha", "extract_haoiii", "split", "split_cfa", "rgbcomp", "extract",
    # fond de ciel / photométrie / astrométrie
    "bg", "bgnoise", "stat", "seqstat", "findstar", "seqfindstar", "psf", "seqpsf",
    "setfindstar", "setphot", "platesolve", "seqplatesolve", "pcc", "spcc",
    "spcc_list", "rmgreen", "ccm",
    # étirement / couleur
    "autostretch", "asinh", "modasinh", "ght", "invght", "mtf", "linstretch",
    "satu", "clahe", "histo", "negative", "offset", "fmul", "fdiv", "iadd", "isub",
    "imul", "idiv", "pm", "autoghs", "invmodasinh",
    # netteté / bruit / étoiles
    "denoise", "deconv", "rl", "wiener", "makepsf", "unsharp", "wavelet", "wrecons",
    "epf", "starnet", "synthstar", "unclipstars", "fix_banding", "fixbanding",
    "rgradient", "fftd", "fftf", "median",
    # géométrie
    "crop", "resample", "rotate", "rotatepi", "mirrorx", "mirrory", "binxy", "clear",
    # réglages
    "setcompress", "set16bits", "set32bits", "setext", "setcpu", "setmem", "cdg",
    "capabilities", "help",
}
ALLOWED_COMMANDS |= {c.strip().lower()
                     for c in os.environ.get("SIRIL_EXTRA_COMMANDS", "").split(",") if c.strip()}

def _load_allowed_pyscripts() -> list[str]:
    raw = os.environ.get("SIRIL_ALLOWED_PYSCRIPTS", "")
    return [e.strip() for e in raw.split(os.pathsep) if e.strip()]


ALLOWED_PYSCRIPTS = _load_allowed_pyscripts()
ALLOW_ALL_SCRIPTS = os.environ.get("SIRIL_ALLOW_ALL_SCRIPTS", "").strip().lower() in ("1", "true", "yes", "oui")


def _is_bare_name(tok: str) -> bool:
    return bool(tok) and not any(c in tok for c in ("/", "\\", "..", ":", "~"))

def _is_safe_script_relpath(tok: str) -> bool:
    """Autorise un nom de script ou un chemin relatif de sous-dossier (ex. RC-Astro/BlurXTerminator.py),
    mais interdit tout chemin absolu ou remontée (..)."""
    if not tok or any(c in tok for c in ("..", ":", "~")):
        return False
    if tok.startswith(("/", "\\")):
        return False
    return True
    
def _pyscript_allowed(tok: str) -> bool:
    """Autorisé si le script est déclaré dans SIRIL_ALLOWED_PYSCRIPTS (chemin complet identique ou
    nom identique), ou si SIRIL_ALLOW_ALL_SCRIPTS est actif et que tok est un simple nom : Siril le
    cherche alors lui-même dans ses dossiers de scripts, jamais ailleurs."""
    cand = tok.strip()
    if ALLOW_ALL_SCRIPTS and _is_safe_script_relpath(cand):
        return True
    for entry in ALLOWED_PYSCRIPTS:
        is_full = ("/" in entry) or ("\\" in entry)
        if is_full:
            if os.path.normcase(os.path.abspath(cand)) == os.path.normcase(os.path.abspath(entry)):
                return True
        elif cand.lower() == entry.lower():
            return True
    return False


_TOKEN_RE = re.compile(r'''(?:[^\s"']+|"[^"]*"|'[^']*')+''')


def _tokenize(line: str) -> list[str]:
    return [t.replace('"', "").replace("'", "") for t in _TOKEN_RE.findall(line)]


def _looks_like_path(tok: str) -> bool:
    return ("/" in tok or "\\" in tok or ".." in tok or tok.startswith("~")
            or re.match(r"^[A-Za-z]:", tok) is not None)


def _inside(p: str, base: Path) -> Path:
    """Résout p (relatif à base) et vérifie qu'il reste dans le workspace."""
    if not IS_WINDOWS and re.match(r"^[A-Za-z]:", p):
        raise PermissionError(f"Chemin de type Windows refusé sous cette plateforme : {p}")
    path = Path(p).expanduser()
    if not path.is_absolute():
        path = base / path
    path = path.resolve()
    if not path.is_relative_to(WORKSPACE):
        raise PermissionError(f"Chemin hors du workspace ({WORKSPACE}) : {p}")
    return path


def _resolve(p: str) -> Path:
    """Chemin fourni par Claude, relatif à la racine du workspace."""
    return _inside(p, WORKSPACE)


def validate_commands(commands: list[str], workdir: Path) -> list[str]:
    if len(commands) > MAX_COMMANDS:
        raise ValueError(f"Trop de commandes ({len(commands)} > {MAX_COMMANDS})")
    cwd = workdir
    cleaned: list[str] = []
    for raw in commands:
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if any(c in line for c in ("\n", "\r", "\x00")):
            raise ValueError("Une commande par élément de liste (pas de retour à la ligne).")
        toks = _tokenize(line)
        name = toks[0].lower()
        if name == "pyscript" or toks[0].startswith("@"):
            # Exécution d'un script (pyscript <script> ... ou @<script> ...) : seulement ceux déclarés.
            if name == "pyscript":
                script = toks[1] if len(toks) > 1 else ""
                args = toks[2:]
            else:
                script = toks[0][1:] or (toks[1] if len(toks) > 1 else "")
                args = toks[1:] if toks[0][1:] else toks[2:]
            if not ALLOWED_PYSCRIPTS and not ALLOW_ALL_SCRIPTS:
                raise PermissionError("L'exécution de scripts est interdite (ni SIRIL_ALLOWED_PYSCRIPTS ni "
                                      "SIRIL_ALLOW_ALL_SCRIPTS n'est défini).")
            if not script or not _pyscript_allowed(script):
                raise PermissionError(
                    f"Script non autorisé : '{script}'. "
                    + ("Donne seulement le nom d'un script installé dans Siril (pas de chemin). "
                       if ALLOW_ALL_SCRIPTS else f"Scripts autorisés : {', '.join(ALLOWED_PYSCRIPTS)}"))
            for tok in args:
                val = tok.split("=", 1)[1] if (tok.startswith("-") and "=" in tok) else tok
                if (not tok.startswith("-") or "=" in tok) and _looks_like_path(val):
                    _inside(val, cwd)
            cleaned.append(line)
            continue
        if name not in ALLOWED_COMMANDS:
            hint = ""
            if name in ("dir", "ls", "cat", "type", "find", "tree", "pwd"):
                hint = (" Ce n'est pas une commande Siril : pour lister ou explorer les fichiers, "
                        "utilise l'outil list_files (et image_stats / preview pour les images).")
            raise PermissionError(
                f"Commande Siril non autorisée : '{toks[0]}'.{hint} "
                f"Autorisées : {', '.join(sorted(ALLOWED_COMMANDS))}")
        for tok in toks[1:]:
            val = tok.split("=", 1)[1] if (tok.startswith("-") and "=" in tok) else tok
            if not tok.startswith("-") or "=" in tok:
                if _looks_like_path(val):
                    _inside(val, cwd)
        if name == "cd":
            if len(toks) < 2:
                raise ValueError("cd sans argument")
            cwd = _inside(toks[1], cwd)
        cleaned.append(line)
    return cleaned


# --------------------------------------------------------------------------
# Localisation de siril-cli
# --------------------------------------------------------------------------
def find_siril() -> list[str]:
    custom = os.environ.get("SIRIL_CMD", "").strip()
    if custom:
        return [custom] if Path(custom).exists() else shlex.split(custom)
    found = shutil.which("siril-cli")
    if found:
        return [found]
    if IS_WINDOWS:
        roots = [os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)"),
                 r"C:\Program Files"]
        for root in filter(None, roots):
            for folder in ("SiriL", "Siril"):
                cand = Path(root) / folder / "bin" / "siril-cli.exe"
                if cand.exists():
                    return [str(cand)]
    else:
        for cand in ("/usr/bin/siril-cli", "/usr/local/bin/siril-cli", "/opt/siril/bin/siril-cli"):
            if Path(cand).exists():
                return [cand]
    raise RuntimeError(
        "siril-cli introuvable. Définir la variable d'environnement SIRIL_CMD "
        "(chemin complet de siril-cli, ou commande complète, ex. flatpak).")


# --------------------------------------------------------------------------
# Jobs Siril (exécution en arrière-plan, un seul à la fois)
# --------------------------------------------------------------------------
@dataclass
class Job:
    id: str
    commands: list[str]
    workdir: Path
    script: Path
    log: Path
    started: float = field(default_factory=time.time)
    finished: Optional[float] = None
    exit_code: Optional[int] = None
    error: Optional[str] = None
    timed_out: bool = False
    cancelled: bool = False
    proc: Optional[subprocess.Popen] = None
    done: threading.Event = field(default_factory=threading.Event)


_JOBS: dict[str, Job] = {}
_LAST_JOB: Optional[str] = None
_LOCK = threading.Lock()


def _worker(job: Job, cmd: list[str]) -> None:
    try:
        flags = subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0
        with open(job.log, "wb") as logf:
            job.proc = subprocess.Popen(cmd, stdout=logf, stderr=subprocess.STDOUT,
                                        stdin=subprocess.DEVNULL, cwd=str(job.workdir),
                                        creationflags=flags)
            try:
                job.exit_code = job.proc.wait(timeout=JOB_TIMEOUT)
            except subprocess.TimeoutExpired:
                job.timed_out = True
                _kill(job.proc)
                job.exit_code = job.proc.wait()
    except Exception as exc:  # noqa: BLE001
        job.error = f"{type(exc).__name__}: {exc}"
        job.exit_code = -1
    finally:
        job.finished = time.time()
        job.done.set()


def _kill(proc: subprocess.Popen) -> None:
    try:
        if IS_WINDOWS:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            proc.kill()
    except Exception:  # noqa: BLE001
        log.exception("Échec de l'arrêt du processus Siril")


def _start_job(commands: list[str], workdir: Path) -> Job:
    global _LAST_JOB
    with _LOCK:
        if _LAST_JOB and not _JOBS[_LAST_JOB].done.is_set():
            raise RuntimeError(
                f"Un job Siril est déjà en cours ({_LAST_JOB}). "
                "Attends sa fin (job_status) ou annule-le (cancel_job).")
        siril = find_siril()
        META_DIR.mkdir(parents=True, exist_ok=True)
        job_id = uuid.uuid4().hex[:8]
        script = META_DIR / f"job_{job_id}.ssf"
        logfile = META_DIR / f"job_{job_id}.log"
        lines = ["requires 1.2.0", f'cd "{workdir.as_posix()}"', *commands, "exit"]
        script.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
        job = Job(id=job_id, commands=commands, workdir=workdir, script=script, log=logfile)
        _JOBS[job_id] = job
        _LAST_JOB = job_id
        cmd = [*siril, "-d", str(workdir), "-s", str(script)]
        log.info("Job %s : %s", job_id, " ".join(cmd))
        threading.Thread(target=_worker, args=(job, cmd), daemon=True).start()
        return job


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
_ERR_RE = re.compile(r"\b(error|erreur|failed|échec|echec)\b", re.IGNORECASE)


def _read_log_lines(job: Job) -> list[str]:
    return _clean_log_file(job.log)


def _clean_log_file(path: Path) -> list[str]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    text = _ANSI_RE.sub("", text)
    lines: list[str] = []
    for ln in text.split("\n"):
        parts = [p for p in ln.split("\r") if p.strip()]   # barres de progression
        if parts:
            lines.append(parts[-1].rstrip())
    return lines


def _render_job(job: Job, tail_lines: int) -> str:
    if not job.done.is_set():
        state = "EN COURS"
        duration = time.time() - job.started
    else:
        duration = (job.finished or time.time()) - job.started
        if job.error:
            state = f"ERREUR ({job.error})"
        elif job.cancelled:
            state = "ANNULÉ"
        elif job.timed_out:
            state = f"TIMEOUT après {JOB_TIMEOUT} s"
        else:
            state = f"TERMINÉ (code de sortie {job.exit_code})"
    lines = _read_log_lines(job)
    errors = [ln for ln in lines if _ERR_RE.search(ln)]
    out = [f"job {job.id} | {state} | durée {duration:.1f} s",
           f"log complet : {job.log}"]
    if job.done.is_set() is False:
        out.append("Le job continue en arrière-plan : appelle job_status pour suivre.")
    if errors:
        out.append(f"Lignes d'erreur détectées ({len(errors)}) :")
        out += [f"  ! {e}" for e in errors[:15]]
    tail = lines[-max(1, tail_lines):]
    out.append(f"--- {len(tail)} dernières lignes du log ({len(lines)} au total) ---")
    out += tail
    return "\n".join(out)


_NOT_LIGHT_RE = re.compile(r"(master|stack|result|dark|flat|bias|offset)", re.IGNORECASE)


def _preflight_warnings(commands: list[str], workdir: Path) -> list[str]:
    """Avertit si un `link` ou `convert` va aspirer des fichiers qui ne sont probablement pas des poses
    (master dark, stack...) : ils deviendraient des images de la séquence et décaleraient la numérotation."""
    if not any(c.split()[0].lower() in ("link", "convert") for c in commands if c.split()):
        return []
    suspicious = sorted(f.name for f in workdir.iterdir()
                        if f.is_file() and f.suffix.lower() in (".fit", ".fits", ".fts") and _NOT_LIGHT_RE.search(f.name))
    if not suspicious:
        return []
    return [f"AVERTISSEMENT : le dossier de travail contient des fichiers FITS qui ne sont probablement pas des "
            f"poses ({', '.join(suspicious[:5])}). `link` et `convert` les inclueraient dans la séquence "
            "(triés par DATE-OBS, un master dark daté plus tôt deviendrait l'image n° 1 et décalerait toute la "
            "numérotation). Garde ces fichiers dans un autre dossier et référence-les par chemin "
            "(ex. -dark=../MasterDark.fit). Ne continue pas avant d'avoir vérifié."]


def _get_job(job_id: str) -> Job:
    jid = job_id or _LAST_JOB
    if not jid or jid not in _JOBS:
        raise ValueError("Aucun job correspondant.")
    return _JOBS[jid]


# --------------------------------------------------------------------------
# Lecture FITS / stats / étirement (indépendants de Siril)
# --------------------------------------------------------------------------
FITS_EXT = {".fit", ".fits", ".fts"}


def _load_fits(path: Path) -> tuple[np.ndarray, fits.Header]:
    """Retourne (données float32 de forme (C,H,W), orientée haut->bas, header)."""
    if not path.is_file():
        raise FileNotFoundError(f"Fichier introuvable : {path}")
    if path.suffix.lower() not in FITS_EXT:
        raise ValueError("Seuls les fichiers FITS (.fit/.fits/.fts) sont supportés.")
    with fits.open(path, memmap=False) as hdul:
        hdu = next((h for h in hdul if h.data is not None and h.data.ndim >= 2), None)
        if hdu is None:
            raise ValueError("Aucune image dans ce FITS.")
        data = np.asarray(hdu.data)
        header = hdu.header.copy()
    if np.issubdtype(data.dtype, np.integer):
        data = data.astype(np.float32) / float(np.iinfo(data.dtype).max)
    else:
        data = data.astype(np.float32)
        finite_max = float(np.nanmax(data)) if data.size else 0.0
        if finite_max > 1.5:                       # float non normalisé
            data /= 65535.0 if finite_max <= 65535.0 * 1.01 else finite_max
    if data.ndim == 2:
        data = data[None]
    elif data.ndim == 3 and data.shape[0] not in (1, 3) and data.shape[-1] == 3:
        data = np.moveaxis(data, -1, 0)
    if data.ndim != 3 or data.shape[0] not in (1, 3):
        raise ValueError(f"Forme non supportée : {data.shape} (attendu mono ou RVB).")
    if str(header.get("ROWORDER", "BOTTOM-UP")).upper().startswith("BOTTOM"):
        data = data[:, ::-1, :]                    # Siril écrit de bas en haut
    return np.ascontiguousarray(data), header


def _subsample(ch: np.ndarray, target: int = 4_000_000) -> np.ndarray:
    step = max(1, int(np.sqrt(ch.size / target)))
    a = ch[::step, ::step].ravel()
    return a[np.isfinite(a)]


def _channel_stats(ch: np.ndarray) -> dict:
    a = _subsample(ch)
    med = float(np.median(a))
    mad = float(np.median(np.abs(a - med)))
    p01, p1, p99, p999 = (float(v) for v in np.percentile(a, [0.1, 1, 99, 99.9]))
    return {
        "median": round(med, 6), "mean": round(float(a.mean()), 6),
        "std": round(float(a.std()), 6), "noise_sigma_mad": round(1.4826 * mad, 6),
        "min": round(float(a.min()), 6), "max": round(float(a.max()), 6),
        "p0.1": round(p01, 6), "p1": round(p1, 6), "p99": round(p99, 6), "p99.9": round(p999, 6),
        "frac_zero": round(float((a <= 0).mean()), 6),
        "frac_saturated": round(float((a >= 0.999).mean()), 6),
    }


def _mtf(m: float, x: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        y = ((m - 1.0) * x) / ((2.0 * m - 1.0) * x - m)
    return np.clip(np.nan_to_num(y), 0.0, 1.0)


def _stretch_params(data: np.ndarray, linked: bool,
                    shadow_clip: float = -2.8, target_bg: float = 0.25) -> list[tuple[float, float]]:
    meds, c0s = [], []
    for ch in data:
        a = _subsample(ch)
        med = float(np.median(a))
        sigma = 1.4826 * float(np.median(np.abs(a - med)))
        meds.append(med)
        c0s.append(float(np.clip(med + shadow_clip * sigma, 0.0, 1.0)))
    if linked:
        meds = [float(np.mean(meds))] * len(meds)
        c0s = [float(np.mean(c0s))] * len(c0s)
    params = []
    for med, c0 in zip(meds, c0s):
        x_med = max(med - c0, 1e-6) / max(1.0 - c0, 1e-6)
        mid = float(_mtf(target_bg, np.array([x_med], dtype=np.float32))[0])
        params.append((c0, mid))
    return params


# --------------------------------------------------------------------------
# Analyse du log de `stat` et `findstar` (français ou anglais)
# --------------------------------------------------------------------------
# Format réel observé (Siril 1.4.5, interface en français) :
#   Canal B&W : Moyenne : 733.7, Médiane : 695.9, Sigma : 723.5, Min : 595.8, Max : 63940.8, bgnoise : 20.0
#   Trouvé 4880 profils d'étoiles Gaussien dans l'image, canal #0 (FWHM 2.408418)
_STAR_RE = re.compile(r"(\d+)\s+.*?(?:canal|channel)\s*#?(\d+)\s*\(FWHM\s+([\d.]+)\)", re.IGNORECASE)
_STAT_LABEL_RE = re.compile(r"(?:Canal|Channel)\s+(.+?)\s*:\s*(?:Moyenne|Mean)\s*:", re.IGNORECASE)
_KV_RE = re.compile(r"([A-Za-z\u00C0-\u00FF]+)\s*:\s*(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")
_KEY_MAP = {"moyenne": "mean", "mean": "mean", "m\u00e9diane": "median", "mediane": "median",
            "median": "median", "sigma": "sigma", "min": "min", "max": "max", "bgnoise": "bgnoise"}


def _parse_stat_and_stars(lines: list[str]) -> tuple[dict, list[dict]]:
    stat: dict = {}
    stars: list[dict] = []
    for ln in lines:
        m = _STAT_LABEL_RE.search(ln)
        if m:
            vals = {}
            for key, num in _KV_RE.findall(ln):
                mapped = _KEY_MAP.get(key.lower())
                if mapped:
                    vals[mapped] = float(num)
            if vals:
                stat[m.group(1).strip()] = vals
            continue
        m = _STAR_RE.search(ln)
        if m:
            stars.append({"channel": int(m.group(2)), "star_count": int(m.group(1)),
                          "fwhm_px": float(m.group(3))})
    return stat, stars


# --------------------------------------------------------------------------
# Diagnostic chiffré d'une image (pour les modèles qui ne reçoivent pas les aperçus)
# --------------------------------------------------------------------------
def _emphasize_stars(a: np.ndarray) -> np.ndarray:
    return np.clip(a - np.median(a), 0, None) ** 2


def _phase_shift(a: np.ndarray, b: np.ndarray) -> tuple[int, int, float]:
    f = np.fft.fft2(a) * np.conj(np.fft.fft2(b))
    f /= np.abs(f) + 1e-12
    c = np.real(np.fft.ifft2(f))
    y, x = np.unravel_index(int(np.argmax(c)), c.shape)
    h, w = c.shape
    return int(x - w if x > w // 2 else x), int(y - h if y > h // 2 else y), float(c.max())


def _crops(h: int, w: int, size: int = 1024) -> list[tuple[int, int, int, int]]:
    sz_h, sz_w = min(size, h), min(size, w)
    spots = [((h - sz_h) // 2, (w - sz_w) // 2), (0, 0), (h - sz_h, w - sz_w)]
    return [(y, x, sz_h, sz_w) for y, x in spots]


def _channel_shifts(data: np.ndarray) -> dict:
    names = ["R", "G", "B"]
    out = {}
    for i, j in ((0, 1), (0, 2), (1, 2)):
        if np.array_equal(data[i][::16, ::16], data[j][::16, ::16]):
            out[f"{names[i]}-{names[j]}"] = {"identiques": True}
            continue
        res = []
        for y, x, hh, ww in _crops(data.shape[1], data.shape[2]):
            dx, dy, peak = _phase_shift(_emphasize_stars(data[i, y:y + hh, x:x + ww]),
                                        _emphasize_stars(data[j, y:y + hh, x:x + ww]))
            res.append((dx, dy))
        agree = sum(1 for r in res if abs(r[0] - res[0][0]) <= 1 and abs(r[1] - res[0][1]) <= 1)
        out[f"{names[i]}-{names[j]}"] = {
            "decalage_par_zone_px": [list(r) for r in res],
            "zones_concordantes": agree,
            "decalage_px": round(float(np.hypot(*res[0])), 1) if agree >= 2 else None,
        }
    return out


def _star_color_check(data: np.ndarray, max_stars: int = 4000) -> Optional[dict]:
    """Couleur des étoiles par tranches de luminosité (part du rouge dans R+V+B). Un HOO avec V = B donne une part de
    0,33 pour une étoile blanche. La tranche des étoiles les plus brillantes ne suffit pas : des canaux d'étoiles
    étirés différemment peuvent être neutres sur les brillantes et teintés (cyan ou rouge) sur les faibles."""
    if data.shape[0] != 3:
        return None
    from numpy.lib.stride_tricks import sliding_window_view
    h, w = data.shape[1:]
    y0, x0 = max(0, (h - 2048) // 2), max(0, (w - 2048) // 2)
    sub = data[:, y0:y0 + 2048, x0:x0 + 2048]
    lum = sub.mean(axis=0)
    med = float(np.median(lum))
    sig = 1.4826 * float(np.median(np.abs(lum - med)))
    win = 7
    local_max = sliding_window_view(lum, (win, win)).max(axis=(-1, -2))
    core = lum[win // 2:-(win // 2), win // 2:-(win // 2)]
    ys, xs = np.nonzero((core == local_max) & (core > med + 5 * sig))
    if len(ys) < 10:
        return {"etoiles_analysees": int(len(ys)), "note": "trop peu d'étoiles détectées"}
    order = np.argsort(core[ys, xs])[::-1][:max_stars]
    ys, xs = ys[order] + win // 2, xs[order] + win // 2
    shares = np.full(len(ys), np.nan)
    for i, (y, x) in enumerate(zip(ys, xs)):
        v = []
        for ch in sub:
            bg = float(np.median(ch[max(0, y - 7):y + 8, max(0, x - 7):x + 8]))
            v.append(float(ch[max(0, y - 1):y + 2, max(0, x - 1):x + 2].mean()) - bg)
        tot = sum(v)
        if tot > 0:
            shares[i] = v[0] / tot
    ok = ~np.isnan(shares)
    shares_all = shares[ok]
    bright = shares_all[:min(300, len(shares_all))]
    tiers = []
    for lo, hi in ((0, 400), (400, 1500), (1500, 4000)):
        t = shares_all[lo:hi]
        if len(t) >= 30:
            tiers.append({"rang": f"{lo}-{hi}", "etoiles": int(len(t)),
                          "part_rouge_mediane": round(float(np.median(t)), 3),
                          "fraction_cyan_ou_rouge_pures": round(float(np.mean((t < 0.15) | (t > 0.6))), 3)})
    return {"etoiles_analysees": int(len(shares_all)),
            "part_rouge_mediane": round(float(np.median(bright)), 3),
            "fraction_etoiles_rouge_ou_cyan_pures": round(float(np.mean((bright > 0.75) | (bright < 0.10))), 3),
            "par_tranche_de_luminosite": tiers}


def _spectrum_norm_map(c: np.ndarray, r0: int = 16) -> tuple[np.ndarray, float]:
    """Spectre de puissance du fond divisé par sa médiane par anneau de fréquence : le bruit
    coloré (spectre en pente, fréquent après empilement) devient plat, seul un pic étroit
    ressort. Étoiles écrêtées, basses fréquences exclues. Renvoie (carte, sigma du fond)."""
    hh, ww = c.shape
    med = float(np.median(c))
    sig = 1.4826 * float(np.median(np.abs(c - med)))
    c = np.clip(c, med - 4 * sig, med + 3 * sig)
    c = c - c.mean()
    c = c * np.outer(np.hanning(hh), np.hanning(ww))
    p = np.abs(np.fft.fftshift(np.fft.fft2(c))) ** 2
    cy, cx = hh // 2, ww // 2
    yy, xx = np.ogrid[:hh, :ww]
    ri = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2).astype(np.int64)
    rmax = min(cy, cx)
    sel = (ri >= r0) & (ri < rmax)
    out = np.zeros_like(p)
    vals, rad = p[sel], ri[sel]
    order = np.argsort(rad, kind="stable")
    vals_s, rad_s = vals[order], rad[order]
    bounds = np.flatnonzero(np.diff(rad_s)) + 1
    lookup = np.zeros(rmax + 1)
    lookup[rad_s[np.r_[0, bounds]]] = [np.median(g) for g in np.split(vals_s, bounds)]
    out[sel] = vals / np.maximum(lookup[rad], 1e-300)
    return out, sig


def _dilate3(a: np.ndarray) -> np.ndarray:
    m = a.copy()
    for dy in (-1, 0, 1):
        for dx in (-1, 0, 1):
            if dy or dx:
                m = np.maximum(m, np.roll(a, (dy, dx), (0, 1)))
    return m


def _periodic_pattern(lum: np.ndarray) -> dict:
    """Cherche un motif périodique STATIONNAIRE (même fréquence dans 3 zones de l'image).
    score : sur du bruit seul, y compris un stack linéaire propre ou du bruit coloré, environ
    9 ; des bandes d'amplitude 0,15 fois le bruit donnent environ 1000 (validé en simulation).
    amplitude_sigma : amplitude approximative du motif en unités de bruit du fond (sous-estimée
    d'environ un facteur 1,7). Un score élevé avec une amplitude minuscule est sans importance."""
    spots = _crops(*lum.shape)
    maps, sigs, windows = [], [], []
    for y, x, hh, ww in spots:
        m, sig = _spectrum_norm_map(lum[y:y + hh, x:x + ww].astype(np.float64))
        maps.append(_dilate3(m))
        sigs.append(sig)
    common = np.minimum.reduce(maps)
    idx = int(np.argmax(common))
    ky, kx = np.unravel_index(idx, common.shape)
    hh, ww = common.shape
    fx, fy = int(kx - ww // 2), int(ky - hh // 2)
    amps = []
    for (y, x, h2, w2), sig in zip(spots, sigs):
        c = lum[y:y + h2, x:x + w2].astype(np.float64)
        med = float(np.median(c))
        c = np.clip(c, med - 4 * sig, med + 3 * sig)
        c -= c.mean()
        w = np.outer(np.hanning(h2), np.hanning(w2))
        f = np.abs(np.fft.fftshift(np.fft.fft2(c * w)))
        cy, cx = h2 // 2, w2 // 2
        ya, xa = (cy + fy) % h2, (cx + fx) % w2
        loc = f[max(0, ya - 1):ya + 2, max(0, xa - 1):xa + 2].max()
        amps.append(2 * loc / w.sum() / max(sig, 1e-30))
    freq = float(np.hypot(fx / ww, fy / hh))
    return {"score": round(float(common.max()), 1), "frequence_bins": [fx, fy],
            "periode_px": round(1 / freq, 1) if freq > 0 else None,
            "amplitude_sigma": round(float(np.median(amps)), 3)}


SEE_HINT = ("POUR REGARDER CETTE IMAGE : ouvre le fichier JPEG indiqué ci-dessus avec ton outil de "
            "lecture de fichiers (read_file ou read_files selon ton client). Ne dis pas que tu ne peux pas voir les images sans avoir essayé.")


def _render_jpeg(data: np.ndarray, stretch: str = "auto", crop: Optional[list[int]] = None,
                 max_size: int = 1200) -> tuple[bytes, int, int]:
    """Rend un tableau (C,H,W) en JPEG. Retourne (octets, largeur, hauteur)."""
    params = None if stretch == "none" else _stretch_params(data, linked=(stretch == "auto"))
    full_h, full_w = data.shape[1], data.shape[2]
    if crop:
        if len(crop) != 4:
            raise ValueError("crop = [x, y, largeur, hauteur]")
        x, y, w, h = (int(v) for v in crop)
        x, y = max(0, min(x, full_w - 1)), max(0, min(y, full_h - 1))
        w, h = max(1, min(w, full_w - x)), max(1, min(h, full_h - y))
        data = data[:, y:y + h, x:x + w]
    out = np.empty_like(data)
    for i, ch in enumerate(data):
        if params is None:
            out[i] = np.clip(ch, 0.0, 1.0)
        else:
            c0, mid = params[i]
            out[i] = _mtf(mid, np.clip((ch - c0) / max(1.0 - c0, 1e-6), 0.0, 1.0))
    arr = (np.clip(out, 0, 1) * 255 + 0.5).astype(np.uint8)
    arr = arr[0] if arr.shape[0] == 1 else np.moveaxis(arr, 0, -1)
    img = PILImage.fromarray(arr)
    max_size = max(256, min(int(max_size), 2400))
    if max(img.size) > max_size:
        scale = max_size / max(img.size)
        img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))),
                         PILImage.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=90)
    return buf.getvalue(), img.width, img.height


def _save_jpeg(jpeg: bytes, stem: str) -> Path:
    PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    out_path = PREVIEW_DIR / f"{stem}_{time.strftime('%H%M%S')}_{uuid.uuid4().hex[:4]}.jpg"
    out_path.write_bytes(jpeg)
    for q in sorted(PREVIEW_DIR.glob("*.jpg"), key=lambda f: f.stat().st_mtime)[:-60]:
        q.unlink(missing_ok=True)                 # ne garde que les 60 derniers aperçus
    return out_path


def _edge_invalid(profile: np.ndarray) -> int:
    """Nombre de positions invalides au début d'un profil (médianes par colonne ou par ligne). On cherche, dans
    la frange extérieure (3 % de la longueur, au moins 16 positions), le DERNIER saut brutal entre deux
    positions voisines : un bord noir ou une rampe de couverture partielle en produit un, un dégradé lent
    (vignetage, gradient de fond) n'en produit pas. Le seuil est exprimé en bruit du profil intérieur."""
    n = len(profile)
    inner = profile[int(n * 0.2):int(n * 0.8)]
    if inner.size < 8:
        return 0
    d_inner = np.diff(inner)
    sig_diff = 1.4826 * float(np.median(np.abs(d_inner - np.median(d_inner))))
    thr = max(8 * sig_diff, 1e-9)
    limit = max(16, int(n * 0.03))
    d = np.abs(np.diff(profile[:limit + 1]))
    jumps = np.flatnonzero(d > thr)
    return int(jumps[-1]) + 1 if jumps.size else 0


def _edge_noisy(profile: np.ndarray, tol: float) -> int:
    """Nombre de positions du bord où le bruit local s'écarte de celui de l'intérieur : plus élevé de plus de `tol`
    (stack avec rejet : zéros des bords non couverts rejetés, niveau normal mais moins de poses), ou plus bas de
    plus de 30 % (lignes ou colonnes de bord lissées par l'interpolation)."""
    n = len(profile)
    inner = profile[int(n * 0.2):int(n * 0.8)]
    if inner.size < 8:
        return 0
    ref = float(np.median(inner))
    if ref <= 0:
        return 0
    sm = np.convolve(np.pad(profile, 1, mode="edge"), np.ones(3) / 3, mode="valid")
    limit = max(16, int(n * 0.05))
    for i in range(limit):
        if all((ref * 0.7) <= sm[i + k] <= ref * (1 + tol) for k in range(5)):
            return i
    return limit


def _valid_margins(lum: np.ndarray, noise_tol: float = 0.15) -> dict:
    h, w = lum.shape
    y0, y1, x0, x1 = int(h * 0.2), int(h * 0.8), int(w * 0.2), int(w * 0.8)
    cols = np.median(lum[y0:y1, :], axis=0)
    rows = np.median(lum[:, x0:x1], axis=1)
    m = {"left": _edge_invalid(cols), "right": _edge_invalid(cols[::-1]),
         "top": _edge_invalid(rows), "bottom": _edge_invalid(rows[::-1])}
    if noise_tol > 0:
        ncols = 1.4826 * np.median(np.abs(np.diff(lum[y0:y1, :], axis=0)), axis=0) / np.sqrt(2)
        nrows = 1.4826 * np.median(np.abs(np.diff(lum[:, x0:x1], axis=1)), axis=1) / np.sqrt(2)
        m["left"] = max(m["left"], _edge_noisy(ncols, noise_tol))
        m["right"] = max(m["right"], _edge_noisy(ncols[::-1], noise_tol))
        m["top"] = max(m["top"], _edge_noisy(nrows, noise_tol))
        m["bottom"] = max(m["bottom"], _edge_noisy(nrows[::-1], noise_tol))
    return m


# --------------------------------------------------------------------------
# Outils MCP
# --------------------------------------------------------------------------
@tool
def siril_info() -> dict:
    """Diagnostic : version de Siril détectée, workspace, plateforme, nombre de commandes autorisées.
    À appeler en premier pour vérifier que tout est correctement configuré."""
    info: dict = {
        "server_version": SERVER_VERSION,
        "platform": sys.platform,
        "python": sys.version.split()[0],
        "workspace": str(WORKSPACE),
        "workspace_exists": WORKSPACE.is_dir(),
        "job_timeout_s": JOB_TIMEOUT,
        "allowed_commands_count": len(ALLOWED_COMMANDS),
        "allowed_pyscripts": ALLOWED_PYSCRIPTS,
        "allow_all_siril_scripts": ALLOW_ALL_SCRIPTS,
        "preview_mode": PREVIEW_MODE,
    }
    try:
        siril = find_siril()
        info["siril_cmd"] = siril
        res = subprocess.run([*siril, "--version"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=30,
                             stdin=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW if IS_WINDOWS else 0)
        info["siril_version_output"] = (res.stdout or res.stderr).strip()[:300]
    except Exception as exc:  # noqa: BLE001
        info["siril_error"] = f"{type(exc).__name__}: {exc}"
    return info


def _script_dirs() -> list[Path]:
    dirs: list[Path] = []
    for e in os.environ.get("SIRIL_SCRIPT_DIRS", "").split(os.pathsep):
        if e.strip():
            dirs.append(Path(e.strip()).expanduser())
    if not dirs:   # emplacements habituels (à confirmer par SIRIL_SCRIPT_DIRS si la liste est vide)
        home = Path.home()
        if IS_WINDOWS:
            local = Path(os.environ.get("LOCALAPPDATA", home / "AppData" / "Local"))
            roam = Path(os.environ.get("APPDATA", home / "AppData" / "Roaming"))
            pf = Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
            dirs += [
                local / "siril-scripts",
                local / "siril" / "siril-scripts",
                local / "siril" / "scripts",
                roam / "siril" / "scripts",
                roam / "siril" / "siril-scripts",
                pf / "SiriL" / "share" / "siril" / "scripts",
            ]
        else:
            dirs += [home / ".local/share/siril/siril-scripts", home / ".local/share/siril/scripts",
                     home / ".config/siril/scripts", Path("/usr/share/siril/scripts"),
                     Path("/usr/local/share/siril/scripts")]
    return [d for d in dirs if d.is_dir()]


@tool
def list_siril_scripts(pattern: str = "*") -> dict:
    """Liste les scripts (.py et .ssf) installés dans les dossiers de scripts de Siril, pour connaître
    le nom à donner à `pyscript` ou `@` dans run_siril. Utilise SIRIL_SCRIPT_DIRS si défini, sinon
    des emplacements habituels. N'exécute rien. Ne lance un script que pour une étape prévue ou
    demandée par l'utilisateur."""
    found: list[dict] = []
    dirs = _script_dirs()
    for d in dirs:
        for f in sorted(d.rglob("*")):
            if f.suffix.lower() in (".py", ".ssf") and f.is_file() and f.match(pattern):
                found.append({"name": f.name, "folder": str(f.parent.relative_to(d)) or ".", "root": str(d)})
            if len(found) >= 400:
                break
    return {"allow_all_siril_scripts": ALLOW_ALL_SCRIPTS, "directories_searched": [str(d) for d in dirs],
            "count": len(found), "scripts": found,
            "note": ("Aucun dossier de scripts trouvé : définir SIRIL_SCRIPT_DIRS." if not dirs else
                     "Si un script n'est pas trouvé par Siril avec son simple nom, demander à l'utilisateur.")}


_FILE_BASELINES: dict[str, Optional[tuple[float, int]]] = {}


@tool
def wait_for_file(path: str, wait_seconds: int = 50, stable_seconds: int = 3,
                  accept_if_modified_within_s: int = 0, reset: bool = False) -> dict:
    """Attend qu'un fichier du workspace apparaisse ou soit remplacé (étape manuelle dans un logiciel
    externe, par exemple Phos qui enregistre sa sortie). Au PREMIER appel pour un chemin, l'état actuel du
    fichier sert de référence : le fichier doit ensuite apparaître ou changer (date ou taille), puis rester
    stable `stable_seconds`. Rend la main au bout de `wait_seconds` (max 55) avec status 'en_attente' :
    rappelle alors l'outil jusqu'à status 'pret'. accept_if_modified_within_s : accepte aussi un fichier
    déjà modifié depuis moins de N secondes (utile si l'utilisateur a pu agir avant le premier appel).
    reset=True : redémarre avec le fichier actuel comme nouvelle référence."""
    p = _resolve(path)
    key = str(p)
    if reset or key not in _FILE_BASELINES:
        if p.is_file():
            st = p.stat()
            _FILE_BASELINES[key] = (st.st_mtime, st.st_size)
        else:
            _FILE_BASELINES[key] = None
    base = _FILE_BASELINES[key]
    t0 = time.time()
    deadline = t0 + max(0, min(int(wait_seconds), 55))
    while True:
        if p.is_file():
            st = p.stat()
            changed = base is None or (st.st_mtime, st.st_size) != base
            recent = accept_if_modified_within_s > 0 and (time.time() - st.st_mtime) <= accept_if_modified_within_s
            if (changed or recent) and (time.time() - st.st_mtime) >= stable_seconds:
                time.sleep(1.0)
                st2 = p.stat()
                if st2.st_size == st.st_size and st2.st_mtime == st.st_mtime:
                    _FILE_BASELINES.pop(key, None)
                    return {"status": "pret", "file": p.relative_to(WORKSPACE).as_posix(),
                            "size_mb": round(st2.st_size / 1_048_576, 2),
                            "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st2.st_mtime))}
        if time.time() >= deadline:
            return {"status": "en_attente", "file": p.relative_to(WORKSPACE).as_posix(),
                    "exists": p.is_file(), "waited_s": round(time.time() - t0),
                    "note": "Pas encore prêt : rappelle wait_for_file avec le même chemin. Ne relance rien d'autre."}
        time.sleep(1.0)


@tool
def list_jobs(contains: str = "", limit: int = 15) -> dict:
    """Historique des jobs Siril passés, y compris ceux d'une conversation ou d'une session précédente
    (les scripts et journaux sont conservés dans .siril_mcp). Du plus récent au plus ancien : identifiant,
    date, dossier de travail, commandes lancées, nombre de lignes d'erreur. `contains` filtre sur un mot
    des commandes ou du journal (ex. 'calibrate', 'seqsubsky'). Lire ensuite un journal avec read_job_log."""
    out: list[dict] = []
    if META_DIR.is_dir():
        for f in sorted(META_DIR.glob("job_*.ssf"), key=lambda q: q.stat().st_mtime, reverse=True):
            jid = f.stem[len("job_"):]
            script = f.read_text(encoding="utf-8", errors="replace")
            log_path = META_DIR / f"job_{jid}.log"
            lines = _clean_log_file(log_path) if log_path.exists() else []
            if contains and contains.lower() not in (script + "\n".join(lines)).lower():
                continue
            script_lines = [ln for ln in script.splitlines() if ln.strip()]
            workdir = next((ln[3:].strip().strip('"') for ln in script_lines if ln.startswith("cd ")), "")
            cmds = [ln for ln in script_lines if not ln.startswith(("requires", "cd ", "exit"))]
            out.append({"job_id": jid, "date": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(f.stat().st_mtime)),
                        "workdir": workdir, "commands": cmds[:12],
                        "log_lines": len(lines), "error_lines": sum(1 for ln in lines if _ERR_RE.search(ln))})
            if len(out) >= max(1, limit):
                break
    return {"directory": str(META_DIR), "count": len(out), "jobs": out}


@tool
def read_job_log(job_id: str, grep: str = "", tail_lines: int = 80, context: int = 1) -> dict:
    """Lit le journal d'un job Siril passé ou en cours (identifiant donné par list_jobs ou run_siril).
    Avec `grep`, renvoie les lignes qui contiennent ce mot (insensible à la casse) avec `context` lignes
    autour ; sinon les `tail_lines` dernières lignes."""
    log_path = META_DIR / f"job_{job_id.strip()}.log"
    if not log_path.is_file():
        raise FileNotFoundError(f"Pas de journal pour le job {job_id} : utiliser list_jobs.")
    lines = _clean_log_file(log_path)
    if grep:
        hits = [i for i, ln in enumerate(lines) if grep.lower() in ln.lower()]
        keep: list[int] = []
        for i in hits:
            keep.extend(range(max(0, i - context), min(len(lines), i + context + 1)))
        keep = sorted(set(keep))[:300]
        return {"job_id": job_id, "total_lines": len(lines), "matches": len(hits),
                "lines": [f"{i + 1}: {lines[i]}" for i in keep]}
    tail = lines[-max(1, tail_lines):]
    return {"job_id": job_id, "total_lines": len(lines), "lines": tail}


@tool
def list_files(path: str = ".", pattern: str = "*", recursive: bool = False,
               max_entries: int = 200) -> dict:
    """Liste les fichiers d'un dossier du workspace (chemin relatif à la racine du workspace).
    pattern : filtre glob, ex. '*.fit' ou 'r_pp_light_*.fit'."""
    base = _resolve(path)
    if not base.is_dir():
        raise NotADirectoryError(f"Pas un dossier : {path}")
    try:
        it = base.rglob(pattern) if recursive else base.glob(pattern)
        items = sorted(p for p in it
                       if META_DIR not in p.parents and p.resolve().is_relative_to(WORKSPACE))
    except NotImplementedError as exc:
        raise ValueError(f"Motif invalide : {pattern}") from exc
    entries = []
    for p in items[:max(1, max_entries)]:
        st = p.stat()
        entries.append({
            "path": p.relative_to(WORKSPACE).as_posix(),
            "type": "dir" if p.is_dir() else "file",
            "size_mb": None if p.is_dir() else round(st.st_size / 1_048_576, 2),
            "modified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st.st_mtime)),
        })
    return {"directory": base.relative_to(WORKSPACE).as_posix() or ".",
            "total_matches": len(items), "returned": len(entries),
            "truncated": len(items) > len(entries), "entries": entries}


@tool
def run_siril(commands: list[str], workdir: str = ".", wait_seconds: int = 45,
              tail_lines: int = 80) -> str:
    """Exécute des commandes Siril (une commande par élément de liste) dans `workdir`
    (relatif au workspace). Exemple : ["load m31.fit", "autostretch", "savejpg m31_preview 90"].
    Seules les commandes de la liste blanche sont acceptées ; tous les chemins doivent rester
    dans le workspace. Si le job dépasse `wait_seconds` (max 55), il continue en arrière-plan :
    utiliser job_status pour le suivre. Un seul job à la fois."""
    wd = _resolve(workdir)
    if not wd.is_dir():
        raise NotADirectoryError(f"Dossier de travail introuvable : {workdir}")
    cleaned = validate_commands(commands, wd)
    if not cleaned:
        raise ValueError("Aucune commande à exécuter.")
    warnings = _preflight_warnings(cleaned, wd)
    job = _start_job(cleaned, wd)
    job.done.wait(timeout=max(0, min(wait_seconds, 55)))
    return ("\n".join(warnings) + "\n\n" if warnings else "") + _render_job(job, tail_lines)


@tool
def job_status(job_id: str = "", wait_seconds: int = 0, tail_lines: int = 80) -> str:
    """État et log d'un job Siril (par défaut : le dernier). Peut attendre jusqu'à
    `wait_seconds` (max 55) que le job se termine."""
    job = _get_job(job_id)
    if wait_seconds > 0:
        job.done.wait(timeout=min(wait_seconds, 55))
    return _render_job(job, tail_lines)


@tool
def cancel_job(job_id: str = "") -> str:
    """Arrête le job Siril en cours (par défaut : le dernier)."""
    job = _get_job(job_id)
    if job.done.is_set():
        return f"Le job {job.id} est déjà terminé."
    job.cancelled = True
    if job.proc is not None:
        _kill(job.proc)
    job.done.wait(timeout=10)
    return _render_job(job, 20)


@tool
def image_stats(file: str) -> dict:
    """Statistiques d'un FITS du workspace, par canal : médiane, bruit de fond (sigma via MAD),
    percentiles, fraction de pixels à zéro / saturés. Valeurs normalisées 0-1."""
    path = _resolve(file)
    data, header = _load_fits(path)
    names = ["L"] if data.shape[0] == 1 else ["R", "G", "B"]
    keys = ("EXPTIME", "EXPOSURE", "GAIN", "OFFSET", "CCD-TEMP", "SET-TEMP", "XBINNING", "STACKCNT",
            "LIVETIME", "FILTER", "INSTRUME", "BAYERPAT", "FOCALLEN", "XPIXSZ", "DATE-OBS", "OBJECT")
    return {
        "file": path.relative_to(WORKSPACE).as_posix(),
        "width": int(data.shape[2]), "height": int(data.shape[1]),
        "channels": int(data.shape[0]), "bitpix": header.get("BITPIX"),
        "plate_solved": "CTYPE1" in header,
        "header": {k: header[k] for k in keys if k in header},
        "channel_stats": {n: _channel_stats(ch) for n, ch in zip(names, data)},
    }


@tool
def star_stats(file: str, layer: Optional[int] = None) -> dict:
    """Détecte les étoiles avec Siril (commandes load + stat + findstar) et renvoie, par canal,
    le nombre d'étoiles et le FWHM moyen en pixels, plus les statistiques de Siril (dont
    `bgnoise`, son estimation du bruit de fond). Valeurs en unités du fichier (ex. 0-65535).
    layer : canal à analyser pour une image couleur (0, 1, 2) ; sans valeur, Siril choisit.
    Utilise le même verrou que run_siril : un seul job Siril à la fois."""
    path = _resolve(file)
    if not path.is_file():
        raise FileNotFoundError(f"Fichier introuvable : {file}")
    find = "findstar" + (f" -layer={int(layer)}" if layer is not None else "")
    job = _start_job([f'load "{path.name}"', "stat", find], path.parent)
    if not job.done.wait(timeout=55):
        return {"status": "running", "job_id": job.id,
                "note": "Analyse longue : suivre avec job_status (le log contiendra le résultat)."}
    lines = _read_log_lines(job)
    stat, stars = _parse_stat_and_stars(lines)
    result: dict = {
        "file": path.relative_to(WORKSPACE).as_posix(),
        "siril_exit_code": job.exit_code,
        "stat_siril": stat,
        "stars": stars,
        "fwhm_unit": "pixels",
        "job_id": job.id,
        "log": str(job.log),
    }
    if not stars:
        result["warning"] = ("Aucune ligne 'FWHM' reconnue dans le log (aucune étoile trouvée, "
                             "erreur Siril ou format de log inattendu). Fin du log ci-dessous.")
        result["log_tail"] = lines[-25:]
    return result


@tool
def diagnose_image(file: str) -> dict:
    """Diagnostic chiffré d'un FITS, pensé pour qu'un modèle qui ne peut pas voir les aperçus
    repère les défauts classiques : image surétirée, dégradé de fond, canaux décalés entre eux
    (étoiles rouges et cyan séparées), étoiles de couleur pure, motif périodique (bandes).
    Renvoie une liste de 'flags' en français et les mesures détaillées. En mode d'aperçu 'file', renvoie aussi
    le chemin d'un JPEG de l'image à ouvrir avec read_file / read_files."""
    path = _resolve(file)
    data, _ = _load_fits(path)
    c, h, w = data.shape
    lum = data.mean(axis=0)
    names = ["L"] if c == 1 else ["R", "G", "B"]
    ch_stats = {n: _channel_stats(ch) for n, ch in zip(names, data)}
    med_l = float(np.median(_subsample(lum)))
    sig_l = 1.4826 * float(np.median(np.abs(_subsample(lum) - med_l)))
    tiles = []
    for r in range(4):
        row = []
        for q in range(4):
            t = lum[r * h // 4:(r + 1) * h // 4, q * w // 4:(q + 1) * w // 4]
            row.append(round(float(np.median(_subsample(t, 250_000))), 4))
        tiles.append(row)
    flat = np.array(tiles).ravel()
    grad_rel = float((flat.max() - flat.min()) / max(med_l, 1e-6))
    pattern = _periodic_pattern(lum)
    lp1, lp99, lp999 = (float(v) for v in np.percentile(_subsample(lum), [1, 99, 99.9]))
    span = lp99 - lp1
    stretched = med_l > 0.05
    flags: list[str] = []
    if stretched and span < 0.15:
        flags.append(f"PEU DE CONTRASTE : l'image est relevée (médiane {med_l:.3f}) mais l'étalement entre le "
                     f"percentile 1 ({lp1:.3f}) et le percentile 99 ({lp99:.3f}) n'est que de {span:.3f}. Les détails "
                     "sont écrasés dans une bande étroite : ramener le point noir près du niveau du fond (soustraire "
                     "environ le percentile 1), puis étirer davantage.")
    if stretched and lp1 > 0.12:
        flags.append(f"POINT NOIR TROP HAUT : le fond (percentile 1) est à {lp1:.3f}. Le recaler vers 0,02 à 0,05 "
                     "avant d'étirer.")
    if float(data.max()) > 1.0005:
        flags.append(f"VALEURS AU-DESSUS DE 1 : maximum {float(data.max()):.3f} ({float((data > 1.0).mean()) * 100:.4f} % "
                     "des pixels). Écrêter, ou recomposer avec un mélange écran plutôt qu'une addition.")
    if med_l > 0.25 and sig_l > 0.0:
        flags.append(f"FOND TROP CLAIR : médiane {med_l:.3f} (repère visuel 0,10 à 0,20 pour une image étirée).")
    if sig_l > 0.05 and med_l > 0.05:
        flags.append(f"BRUIT ÉLEVÉ : sigma du fond {sig_l:.3f} (au-delà de 0,05 l'image est probablement surétirée).")
    if grad_rel > 0.30:
        flags.append(f"DÉGRADÉ DE FOND : les zones diffèrent de {grad_rel * 100:.0f} % de la médiane "
                     "(vérifier l'extraction du fond, voir la grille).")
    if pattern["score"] > 40 and pattern["amplitude_sigma"] >= 0.05:
        flags.append(f"MOTIF PÉRIODIQUE : bandes ou trame régulière présentes dans les 3 zones testées "
                     f"(période environ {pattern['periode_px']} px, amplitude environ "
                     f"{pattern['amplitude_sigma']} fois le bruit). Le bruit seul donne un score d'environ 9 ; "
                     f"score mesuré : {pattern['score']}.")
    elif pattern["score"] > 40:
        flags.append(f"Motif périodique détecté mais d'amplitude négligeable "
                     f"({pattern['amplitude_sigma']} fois le bruit) : sans importance visible.")
    shifts = _channel_shifts(data) if c == 3 else {}
    for pair, r in shifts.items():
        if r.get("decalage_px") and r["decalage_px"] >= 2:
            flags.append(f"CANAUX DÉCALÉS {pair} : environ {r['decalage_px']} px, concordant sur "
                         f"{r['zones_concordantes']} zones sur 3 : réaligner avant de composer.")
    stars = _star_color_check(data)
    if stars:
        for t in stars.get("par_tranche_de_luminosite", []):
            if t["fraction_cyan_ou_rouge_pures"] > 0.30:
                flags.append(f"ÉTOILES TEINTÉES (rang de luminosité {t['rang']}) : {t['fraction_cyan_ou_rouge_pures'] * 100:.0f} % "
                             f"de ces étoiles sont cyan ou rouges seulement (part rouge médiane {t['part_rouge_mediane']}). "
                             "Si les plus brillantes sont neutres, les canaux d'étoiles n'ont pas reçu le même étirement "
                             "ou le même niveau : appliquer EXACTEMENT le même étirement aux deux canaux d'étoiles, ou "
                             "utiliser une seule image d'étoiles pour les trois canaux (étoiles blanches).")
                break
    if stars and stars.get("fraction_etoiles_rouge_ou_cyan_pures", 0) > 0.4:
        flags.append(f"ÉTOILES DE COULEUR PURE : {stars['fraction_etoiles_rouge_ou_cyan_pures'] * 100:.0f} % "
                     "des étoiles les plus brillantes sont rouges ou cyan seulement (canaux décalés ou "
                     "étirement trop fort sur les étoiles).")
    if any(v["frac_saturated"] > 0.01 for v in ch_stats.values()):
        flags.append("SATURATION : plus de 1 % de pixels saturés dans au moins un canal.")
    view: dict = {}
    if PREVIEW_MODE != "inline":
        used = "none" if stretched else "auto"
        jpeg, _, _ = _render_jpeg(data, used, None, 1000)
        view = {"ACTION_REQUISE": "Avant de répondre, ouvre le JPEG 'apercu_jpeg' avec read_file / read_files "
                                  "et décris-le (fond, nébuleuse, étoiles, bords). Ne dis pas que les images "
                                  "ne te sont pas transmises : il suffit de lire ce fichier.",
                "apercu_jpeg": str(_save_jpeg(jpeg, path.stem + "_diag")),
                "apercu_stretch": used, "pour_voir": SEE_HINT}
    return {
        "file": path.relative_to(WORKSPACE).as_posix(),
        "size": f"{w}x{h}", "channels": c,
        **view,
        "flags": flags or ["Aucun défaut détecté par ces tests (ils ne remplacent pas un regard humain)."],
        "background": {"median_luminance": round(med_l, 4), "noise_sigma_luminance": round(sig_l, 4),
                       "p1": round(lp1, 4), "p99": round(lp99, 4), "p99_9": round(lp999, 4),
                       "etalement_p1_p99": round(span, 4),
                       "grille_4x4_mediane_par_zone": tiles, "ecart_relatif_max_min": round(grad_rel, 3)},
        "periodic_pattern": pattern,
        "channel_shifts": shifts or None,
        "star_colors": stars,
        "channel_stats": ch_stats,
        "seuils": "flags : image étirée (médiane>0,05) avec étalement p1-p99<0,15 ou p1>0,12 ; valeurs>1 ; fond>0,25 ; sigma>0,05 ; dégradé>30 % ; motif score>40 et amplitude>=0,05 sigma ; décalage>=2 px ; étoiles pures>40 %",
    }


@tool
def valid_area(files: list[str], margin: int = 4, noise_tolerance: float = 0.15) -> dict:
    """Détecte les bords sans données ou dégradés (noirs, ou rampes de couverture partielle abruptes) de un ou plusieurs
    FITS de MÊME taille, et calcule le rectangle d'INTERSECTION des zones valides, à appliquer à l'identique à
    tous (ex. stacks Ha et OIII alignés, ou composition finale). `margin` : pixels de sécurité ajoutés
    (franges d'interpolation). Renvoie la commande crop pour les deux conventions d'origine (Siril peut
    compter y depuis le haut ou depuis le bas selon la commande) : la bonne se confirme en relançant
    valid_area sur le résultat, dont les marges doivent alors tomber à 0. Détecte aussi les bords d'un stack
    avec rejet, où le niveau est normal mais où moins de poses contribuent : le bruit y dépasse de plus de
    `noise_tolerance` (15 % par défaut, 0 pour désactiver) celui de l'intérieur."""
    if not files:
        raise ValueError("Donner au moins un fichier.")
    per: dict[str, dict] = {}
    dims = None
    for f in files:
        path = _resolve(f)
        data, _ = _load_fits(path)
        d = (data.shape[1], data.shape[2])
        if dims is None:
            dims = d
        elif d != dims:
            raise ValueError(f"Dimensions différentes ({dims[1]}x{dims[0]} contre {d[1]}x{d[0]} pour {f}) : "
                             "les images doivent d'abord être alignées à la même taille.")
        per[path.relative_to(WORKSPACE).as_posix()] = _valid_margins(data.mean(axis=0), noise_tolerance)
    h, w = dims
    raw = {k: max(v[k] for v in per.values()) for k in ("left", "right", "top", "bottom")}
    m = {k: (raw[k] + margin if raw[k] > 0 else 0) for k in raw}      # marge de sécurité seulement si un défaut est détecté
    x, y_top = m["left"], m["top"]
    cw, ch = w - m["left"] - m["right"], h - m["top"] - m["bottom"]
    if cw < 16 or ch < 16:
        raise ValueError("Rectangle d'intersection quasi vide : les images ne se recouvrent presque pas.")
    y_bottom = h - (y_top + ch)
    clean = all(v == 0 for v in raw.values())
    return {"dimensions": f"{w}x{h}", "invalid_margins_per_file_px": per,
            "intersection_margins_px": m,
            "status": ("PROPRE : aucun bord à rogner, ne rien rogner de plus." if clean else
                       "Bords à rogner : appliquer le crop proposé, puis relancer valid_area (une seule fois suffit)."),
            "intersection": {"x": x, "y_from_top": y_top, "width": cw, "height": ch},
            "crop_if_origin_top_left": f"crop {x} {y_top} {cw} {ch}",
            "crop_if_origin_bottom_left": f"crop {x} {y_bottom} {cw} {ch}",
            "note": ("Appliquer le MÊME crop à toutes les images. Tester d'abord sur une copie, puis relancer "
                     "valid_area sur le résultat : si les marges invalides sont à 0 mais que les bords sont "
                     "plus étroits que prévu, la convention d'origine était fausse (utiliser l'autre ligne).")}


@tool
def compare_images(reference: str, candidate: str, max_stars: int = 150, noise_tolerance: float = 0.15,
                   flux_tolerance: float = 0.05, ignore_background: bool = False) -> dict:
    """Compare une image traitée (candidate) à son image de départ (reference), de MÊME taille, pour juger si un
    traitement (BXT, débruitage...) a dégradé quelque chose. Mesures sur les étoiles les plus brillantes de la
    référence : flux conservé ou non, netteté (pic / flux), creux sombres autour des étoiles (ringing) ; sur le
    fond : bruit (tolérance réglable par noise_tolerance, 15 % par défaut ; un affinage augmente toujours un peu le
    bruit), niveau, structure de la nébuleuse (corrélation des médianes par blocs de 16x16), pixels négatifs. Renvoie des `flags` en français et un `verdict`. Complète star_stats (FWHM, nombre d'étoiles).
    flux_tolerance : écart toléré du flux des étoiles (5 % par défaut). Le « flux » est la lumière nette de chaque étoile
    (somme des pixels d'une fenêtre de 9x9 moins le fond local) ; un affinage stellaire (BXT) la fait baisser par
    construction : prendre 0,20 pour juger BXT, garder 0,05 pour une opération qui ne doit pas toucher aux étoiles.
    ignore_background=True : juge la structure sur les détails de 16 à 128 pixels et ignore les grandes échelles
    (dégradés) ; à utiliser pour un retrait de fond (GraXpert, subsky), qui modifie le dégradé par définition."""
    from numpy.lib.stride_tricks import sliding_window_view
    ra, _ = _load_fits(_resolve(reference))
    rb, _ = _load_fits(_resolve(candidate))
    if ra.shape != rb.shape:
        raise ValueError(f"Tailles différentes : {ra.shape[2]}x{ra.shape[1]} contre {rb.shape[2]}x{rb.shape[1]}.")
    A, B = ra.mean(axis=0).astype(np.float64), rb.mean(axis=0).astype(np.float64)
    h, w = A.shape

    def noise_med(x: np.ndarray) -> tuple[float, float]:
        v = _subsample(x)
        med = float(np.median(v))
        return med, 1.4826 * float(np.median(np.abs(v - med)))

    med_a, sig_a = noise_med(A)
    med_b, sig_b = noise_med(B)
    # --- étoiles (zone centrale, au plus 2048x2048) ---
    yc, xc = max(16, (h - 2048) // 2), max(16, (w - 2048) // 2)
    ys0, ys1, xs0, xs1 = yc, min(h - 16, yc + 2048), xc, min(w - 16, xc + 2048)
    sub = A[ys0:ys1, xs0:xs1]
    win = 9
    mx = sliding_window_view(sub, (win, win)).max(axis=(-1, -2))
    core = sub[win // 2:-(win // 2), win // 2:-(win // 2)]
    yy, xx = np.nonzero((core == mx) & (core > med_a + 12 * sig_a))
    order = np.argsort(core[yy, xx])[::-1][:max_stars]
    yy, xx = yy[order] + win // 2 + ys0, xx[order] + win // 2 + xs0
    gy, gx = np.mgrid[-12:13, -12:13]
    rad = np.hypot(gy, gx)
    ring = (rad >= 4.5) & (rad <= 9.0)
    outer = (np.maximum(np.abs(gy), np.abs(gx)) >= 11)
    fl_a, fl_b, pk_a, pk_b, un_a, un_b, fw_a, fw_b = [], [], [], [], [], [], [], []
    for y, x in zip(yy, xx):
        wa, wb = A[y - 12:y + 13, x - 12:x + 13], B[y - 12:y + 13, x - 12:x + 13]
        if wa.shape != (25, 25):
            continue
        ba, bb = np.median(wa[outer]), np.median(wb[outer])
        fa, fb = float((wa - ba)[8:17, 8:17].sum()), float((wb - bb)[8:17, 8:17].sum())
        if fa <= 0:
            continue
        fl_a.append(fa); fl_b.append(fb)
        fw_a.append(float((wa - ba)[2:23, 2:23].sum())); fw_b.append(float((wb - bb)[2:23, 2:23].sum()))
        pk_a.append(float((wa - ba)[11:14, 11:14].mean())); pk_b.append(float((wb - bb)[11:14, 11:14].mean()))
        un_a.append((ba - wa[ring].min()) / max(sig_a, 1e-12)); un_b.append((bb - wb[ring].min()) / max(sig_b, 1e-12))
    n_st = len(fl_a)
    flux_ratio = np.array(fl_b) / np.array(fl_a) if n_st else np.array([1.0])
    wide_ratio = np.array(fw_b) / np.maximum(np.array(fw_a), 1e-12) if n_st else np.array([1.0])
    peak_ratio = np.array(pk_b) / np.maximum(np.array(pk_a), 1e-12) if n_st else np.array([1.0])
    ring_a = float(np.mean(np.array(un_a) > 6)) if n_st else 0.0
    ring_b = float(np.mean(np.array(un_b) > 6)) if n_st else 0.0
    # --- structure : médianes par blocs de 16x16 (insensibles aux étoiles, qui n'occupent que peu de pixels du bloc) ---
    hb, wb_ = (h // 16) * 16, (w // 16) * 16
    ba_ = A[:hb, :wb_].reshape(hb // 16, 16, wb_ // 16, 16)
    bb_ = B[:hb, :wb_].reshape(hb // 16, 16, wb_ // 16, 16)
    # blocs écartés : ceux où une étoile très brillante (plus de 6 sigma sur 16 pixels, grosse étoile) change la médiane
    star_free = (np.mean(ba_ > med_a + 6 * sig_a, axis=(1, 3)) < 0.15) & (np.mean(bb_ > med_b + 6 * sig_b, axis=(1, 3)) < 0.15)
    ga = np.median(ba_.transpose(0, 2, 1, 3).reshape(hb // 16, wb_ // 16, 256), axis=2)
    gb = np.median(bb_.transpose(0, 2, 1, 3).reshape(hb // 16, wb_ // 16, 256), axis=2)
    ma, mb = ga[star_free], gb[star_free]
    corr = float(np.corrcoef(ma, mb)[0, 1]) if ma.size > 50 and ma.std() > 0 and mb.std() > 0 else None
    # même comparaison sans les grandes échelles : on retire de chaque bloc la médiane de son super-bloc de 8x8 blocs
    nby, nbx = ga.shape[0] // 8 * 8, ga.shape[1] // 8 * 8
    ga8, gb8 = ga[:nby, :nbx], gb[:nby, :nbx]
    ha_ = ga8 - np.kron(np.median(ga8.reshape(nby // 8, 8, nbx // 8, 8).transpose(0, 2, 1, 3).reshape(nby // 8, nbx // 8, 64), axis=2), np.ones((8, 8)))
    hb_ = gb8 - np.kron(np.median(gb8.reshape(nby // 8, 8, nbx // 8, 8).transpose(0, 2, 1, 3).reshape(nby // 8, nbx // 8, 64), axis=2), np.ones((8, 8)))
    sf = star_free[:nby, :nbx]
    corr_hp = (float(np.corrcoef(ha_[sf], hb_[sf])[0, 1])
               if sf.sum() > 50 and ha_[sf].std() > 0 and hb_[sf].std() > 0 else None)
    neg_new = float((B < 0).mean() - (A < 0).mean())
    # --- verdict ---
    flags: list[str] = []
    fr = float(np.median(flux_ratio))
    if abs(fr - 1) > flux_tolerance:
        flags.append(f"FLUX DES ÉTOILES MODIFIÉ : médiane {fr:.3f} fois le flux d'origine (tolérance {flux_tolerance * 100:.0f} %).")
    if sig_b > (1 + noise_tolerance) * sig_a:
        flags.append(f"BRUIT AUGMENTÉ : {sig_b / sig_a:.2f} fois le bruit d'origine (tolérance {noise_tolerance * 100:.0f} %).")
    if abs(med_b - med_a) > 0.5 * sig_a and abs(med_b - med_a) > 0.02 * max(abs(med_a), 1e-9):
        flags.append(f"NIVEAU DU FOND DÉPLACÉ : {(med_b - med_a) / max(sig_a, 1e-12):+.2f} sigma.")
    if ring_b - ring_a > 0.10:
        flags.append(f"CREUX SOMBRES AUTOUR DES ÉTOILES (ringing) : {ring_b * 100:.0f} % des étoiles contre {ring_a * 100:.0f} % avant.")
    judged = corr_hp if ignore_background else corr
    if judged is not None and judged < 0.97:
        flags.append(f"STRUCTURE DE LA NÉBULEUSE ALTÉRÉE : corrélation {judged:.3f} avec l'original (seuil 0,97"
                     + (", dégradés ignorés)." if ignore_background else ")."))
    if neg_new > 0.001:
        flags.append(f"NOUVEAUX PIXELS NÉGATIFS : {neg_new * 100:.3f} % de l'image.")
    return {
        "reference": _resolve(reference).relative_to(WORKSPACE).as_posix(),
        "candidate": _resolve(candidate).relative_to(WORKSPACE).as_posix(),
        "stars_compared": n_st,
        "star_flux_ratio_median": round(fr, 4),
        "star_flux_ratio_p10_p90": [round(float(np.percentile(flux_ratio, 10)), 3), round(float(np.percentile(flux_ratio, 90)), 3)],
        "star_flux_wide_aperture_ratio_median_(21x21)": round(float(np.median(wide_ratio)), 4),
        "star_peak_ratio_median_(sharper_if_>1)": round(float(np.median(peak_ratio)), 3),
        "ringing_fraction_before_after": [round(ring_a, 3), round(ring_b, 3)],
        "noise_sigma_before_after": [round(sig_a, 6), round(sig_b, 6)],
        "background_median_before_after": [round(med_a, 6), round(med_b, 6)],
        "structure_correlation": None if corr is None else round(corr, 4),
        "structure_correlation_without_gradients": None if corr_hp is None else round(corr_hp, 4),
        "flags": flags,
        "verdict": "OK : aucune dégradation mesurée" if not flags else "DÉGRADATION : voir flags",
        "seuils": f"flux ±{flux_tolerance * 100:.0f} % ; bruit +{noise_tolerance * 100:.0f} % ; fond 0,5 sigma ; ringing +10 points ; corrélation ≥ 0,97 ; négatifs < 0,1 %",
    }


@tool
def measure_shift(file_a: str, file_b: str) -> dict:
    """Mesure le décalage en pixels entre deux FITS de même taille (ex. stack Ha et stack OIII),
    par corrélation de phase sur les étoiles, dans 3 zones de l'image. À utiliser AVANT une
    composition couleur, et de nouveau après l'alignement pour vérifier qu'il est corrigé.
    Un résultat concordant d'au moins 2 px signifie que les images ne se superposent pas.
    Les deux fichiers doivent avoir exactement les mêmes dimensions."""
    pa, pb = _resolve(file_a), _resolve(file_b)
    a, _ = _load_fits(pa)
    b, _ = _load_fits(pb)
    if a.shape[1:] != b.shape[1:]:
        raise ValueError(
            f"Dimensions différentes : {a.shape[2]}x{a.shape[1]} contre {b.shape[2]}x{b.shape[1]}. "
            "Les images doivent d'abord être recadrées ou alignées à la même taille.")
    la, lb = a.mean(axis=0), b.mean(axis=0)
    shifts = []
    for y, x, hh, ww in _crops(*la.shape):
        dx, dy, _ = _phase_shift(_emphasize_stars(la[y:y + hh, x:x + ww]),
                                 _emphasize_stars(lb[y:y + hh, x:x + ww]))
        shifts.append([dx, dy])
    agree = sum(1 for r in shifts if abs(r[0] - shifts[0][0]) <= 1 and abs(r[1] - shifts[0][1]) <= 1)
    mag = float(np.hypot(*shifts[0])) if agree >= 2 else None
    if agree < 2:
        verdict = "Mesure non concluante (zones discordantes) : peu d'étoiles communes ou images très bruitées."
    elif mag < 1.5:
        verdict = "Images alignées (décalage inférieur à environ 1 px)."
    else:
        verdict = (f"Images décalées d'environ {mag:.1f} px : les déplacer avant de composer. "
                   f"Pour superposer B sur A, il faut décaler B de dx={shifts[0][0]:+d}, dy={shifts[0][1]:+d} px "
                   "(x vers la droite, y vers le bas comme dans l'aperçu ; Siril compte y vers le haut : "
                   "inverser le signe de dy pour ses commandes).")
    return {"file_a": pa.relative_to(WORKSPACE).as_posix(), "file_b": pb.relative_to(WORKSPACE).as_posix(),
            "dimensions": f"{la.shape[1]}x{la.shape[0]}", "decalage_par_zone_px": shifts,
            "zones_concordantes": agree, "verdict": verdict}


@tool
def preview(file: str, max_size: int = 1200, stretch: str = "auto",
            crop: Optional[list[int]] = None, output: str = ""):
    """Aperçu JPEG d'un FITS pour que Claude puisse regarder l'image.
    stretch : 'auto' (étirement type STF, canaux liés), 'auto_unlinked' (canaux indépendants)
    ou 'none' (linéaire brut). crop : [x, y, largeur, hauteur] en pixels, origine en haut à
    gauche de l'image affichée - utile pour zoomer (étoiles, artefacts). Le stretch est calculé
    sur l'image entière puis appliqué au recadrage.
    output : 'inline' (image dans la réponse), 'file' (JPEG enregistré, chemin renvoyé) ou 'both' ;
    vide = valeur de SIRIL_PREVIEW_MODE. En mode 'file', le résultat contient le chemin d'un JPEG :
    pour le regarder, l'ouvrir avec l'outil de lecture de fichiers du client (read_file ou read_files).
    Si tu ne peux vraiment pas voir les images, utilise diagnose_image."""
    mode = (output or PREVIEW_MODE).lower()
    if mode not in ("inline", "file", "both"):
        raise ValueError("output doit valoir 'inline', 'file' ou 'both'.")
    if stretch not in ("auto", "auto_unlinked", "none"):
        raise ValueError("stretch doit valoir 'auto', 'auto_unlinked' ou 'none'.")
    path = _resolve(file)
    data, _ = _load_fits(path)
    full_h, full_w = data.shape[1], data.shape[2]
    jpeg, pw, ph = _render_jpeg(data, stretch, crop, max_size)
    note = (f"{path.name} : image {full_w}x{full_h}, aperçu {pw}x{ph}, "
            f"stretch={stretch}" + (f", crop={list(crop)}" if crop else ""))
    if mode == "inline":
        return [note, MCPImage(data=jpeg, format="jpeg")]
    out_path = _save_jpeg(jpeg, path.stem)
    note += f"\nJPEG enregistré : {out_path}\n{SEE_HINT}"
    if mode == "file":
        return note
    return [note, MCPImage(data=jpeg, format="jpeg")]


if __name__ == "__main__":
    WORKSPACE.mkdir(parents=True, exist_ok=True)
    log.info("Démarrage v%s | workspace=%s | plateforme=%s", SERVER_VERSION, WORKSPACE, sys.platform)
    mcp.run()
