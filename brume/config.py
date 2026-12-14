"""Configuration du prototype et préparation de l'environnement du moteur.

`appliquer_environnement()` doit être appelé AVANT d'importer WebKit : les
processus web héritent des variables d'environnement au moment où ils sont
lancés, et JavaScriptCore lit ses options (JSC_*) à son démarrage.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path


def _xdg(var: str, defaut: str) -> Path:
    return Path(os.environ.get(var) or Path.home() / defaut)


@dataclass
class Config:
    jit: bool = False                 # False = JavaScript interprété uniquement
    bloqueur: bool = True             # blocage pubs/traqueurs par défaut
    hiberner_apres: float = 300.0     # secondes d'inactivité ; 0 = jamais
    predictif: bool = True            # réveil anticipé au survol de l'onglet
    service_workers: bool = True      # False = moins de processus, mais pas de mode hors ligne ni de notifications
    isolation_sites: bool = False     # iframes inter-sites dans leur propre processus (expérimental dans WebKit)
    modele_cache: str = "document"    # "document" (caches réduits) ou "web" (défaut des navigateurs)
    limite_memoire_mo: int = 1024     # seuil de pression mémoire par processus web ; 0 = défaut du moteur
    profil: Path | None = None        # dossier de profil (sinon ~/.local/share/brume)
    urls: list[str] = field(default_factory=list)

    @property
    def dossier_donnees(self) -> Path:
        return (self.profil / "donnees") if self.profil else _xdg("XDG_DATA_HOME", ".local/share") / "brume"

    @property
    def dossier_cache(self) -> Path:
        return (self.profil / "cache") if self.profil else _xdg("XDG_CACHE_HOME", ".cache") / "brume"


def appliquer_environnement(cfg: Config) -> None:
    if not cfg.jit:
        # Désactive tous les niveaux de JIT de JavaScriptCore (Baseline, DFG, FTL,
        # expressions régulières). Le code reste exécuté par l'interpréteur LLInt.
        os.environ["JSC_useJIT"] = "false"
        os.environ["JSC_useRegExpJIT"] = "false"
    else:
        os.environ.pop("JSC_useJIT", None)
        os.environ.pop("JSC_useRegExpJIT", None)
