"""Blocage des pubs et traqueurs, compilé en automate natif par WebKit.

Les règles (format « content blocker ») sont compilées une seule fois par le
moteur en un automate stocké sur disque et partagé par tous les processus web.
Les requêtes bloquées ne sont jamais émises : ni téléchargement, ni exécution,
ni iframe supplémentaire, donc ni processus ni mémoire consommés pour elles.
"""

import hashlib
import json
import re
from pathlib import Path

from gi.repository import GLib, WebKit

LISTE_INTEGREE = Path(__file__).parent / "data" / "blocklist.txt"
_DOMAINE_VALIDE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$")
PREFIXE = "brume-"


def lire_domaines(*fichiers: Path) -> list[str]:
    domaines = set()
    for fichier in fichiers:
        if not fichier.exists():
            continue
        for ligne in fichier.read_text(errors="replace").splitlines():
            ligne = ligne.split("#", 1)[0].strip().lower()
            # accepte aussi le format « hosts » : « 0.0.0.0 domaine »
            if " " in ligne or "\t" in ligne:
                ligne = ligne.split()[-1]
            if _DOMAINE_VALIDE.match(ligne):
                domaines.add(ligne)
    return sorted(domaines)


def regles(domaines: list[str]) -> list[dict]:
    return [{
        "trigger": {
            "url-filter": r"^[^:]+://+([^:/]+\.)?" + d.replace(".", r"\.") + "[:/]",
            "load-type": ["third-party"],
        },
        "action": {"type": "block"},
    } for d in domaines]


class Bloqueur:
    """Compile (ou recharge depuis le cache) le filtre, puis l'attache aux onglets."""

    def __init__(self, dossier_cache: Path, liste_utilisateur: Path, actif: bool, quand_pret):
        self.actif = actif
        self.filtre = None
        self.nb_regles = 0
        self._quand_pret = quand_pret
        self._en_attente: list[WebKit.UserContentManager] = []
        if not actif:
            GLib.idle_add(self._pret)
            return
        domaines = lire_domaines(LISTE_INTEGREE, liste_utilisateur)
        self.nb_regles = len(domaines)
        self._json = json.dumps(regles(domaines)).encode()
        self.identifiant = PREFIXE + hashlib.sha256(self._json).hexdigest()[:16]
        dossier = dossier_cache / "filtres"
        dossier.mkdir(parents=True, exist_ok=True)
        self._magasin = WebKit.UserContentFilterStore.new(str(dossier))
        self._magasin.load(self.identifiant, None, self._charge)

    def _charge(self, magasin, resultat, *_):
        try:
            self.filtre = magasin.load_finish(resultat)
        except GLib.Error:
            magasin.save(self.identifiant, GLib.Bytes.new(self._json), None, self._compile)
            return
        self._pret()

    def _compile(self, magasin, resultat, *_):
        try:
            self.filtre = magasin.save_finish(resultat)
        except GLib.Error as e:
            print(f"[brume] compilation du filtre impossible : {e.message}")
            self.actif = False
        self._nettoyer_anciens()
        self._pret()

    def _nettoyer_anciens(self):
        def recus(magasin, resultat, *_):
            for ident in magasin.fetch_identifiers_finish(resultat) or []:
                if ident.startswith(PREFIXE) and ident != self.identifiant:
                    magasin.remove(ident, None, lambda m, r, *_: m.remove_finish(r))
        self._magasin.fetch_identifiers(None, recus)

    def _pret(self):
        for gestionnaire in self._en_attente:
            self.attacher(gestionnaire)
        self._en_attente.clear()
        if self._quand_pret:
            self._quand_pret()
            self._quand_pret = None
        return GLib.SOURCE_REMOVE

    def attacher(self, gestionnaire: WebKit.UserContentManager):
        if self.filtre is not None:
            gestionnaire.add_filter(self.filtre)
        elif self.actif:
            self._en_attente.append(gestionnaire)
