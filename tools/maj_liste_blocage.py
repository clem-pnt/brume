#!/usr/bin/env python3
"""Télécharge une liste étendue de domaines publicitaires vers le profil de Brume.

Par défaut : la liste de Peter Lowe (pgl.yoyo.org, ~3 500 domaines), au format
« un domaine par ligne ». Elle est enregistrée dans le profil de l'utilisateur
(~/.local/share/brume/blocklist.txt) et non dans le dépôt : vérifiez les
conditions d'utilisation d'une liste avant de la redistribuer.

Toute liste au format « un domaine par ligne » ou « hosts » (0.0.0.0 domaine)
convient : python3 tools/maj_liste_blocage.py --url <adresse>
"""

import argparse
import sys
import urllib.request
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
from brume.bloqueur import lire_domaines  # noqa: E402
from brume.config import Config  # noqa: E402

URL_DEFAUT = ("https://pgl.yoyo.org/adservers/serverlist.php"
              "?hostformat=nohtml&showintro=0&mimetype=plaintext")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--url", default=URL_DEFAUT)
    p.add_argument("--profil", type=Path, help="dossier de profil (sinon le profil par défaut)")
    a = p.parse_args()

    destination = Config(profil=a.profil).dossier_donnees / "blocklist.txt"
    requete = urllib.request.Request(a.url, headers={"User-Agent": "brume-prototype"})
    with urllib.request.urlopen(requete, timeout=30) as reponse:
        contenu = reponse.read(20_000_000).decode("utf-8", errors="replace")

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporaire = destination.with_suffix(".tmp")
    temporaire.write_text(contenu)
    domaines = lire_domaines(temporaire)
    if len(domaines) < 10:
        temporaire.unlink()
        raise SystemExit(f"liste suspecte ({len(domaines)} domaines valides) : rien n'a été remplacé")
    temporaire.replace(destination)
    print(f"{len(domaines)} domaines enregistrés dans {destination}")
    print("Ils seront compilés au prochain démarrage de Brume (en plus de la liste intégrée).")


if __name__ == "__main__":
    main()
