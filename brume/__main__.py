"""Point d'entrée : python3 -m brume [options] [url ...]"""

import argparse
import sys
from pathlib import Path

from .config import Config, appliquer_environnement


def analyser(argv) -> Config:
    p = argparse.ArgumentParser(prog="brume", description="Prototype de navigateur économe en mémoire.")
    p.add_argument("urls", nargs="*", help="adresses à ouvrir, une par onglet")
    p.add_argument("--fichier-urls", type=Path, help="fichier contenant une adresse par ligne")
    p.add_argument("--jit", action="store_true", help="réactive le JIT JavaScript (pour comparer)")
    p.add_argument("--sans-bloqueur", action="store_true", help="désactive le blocage pubs/traqueurs")
    p.add_argument("--hiberner-apres", type=float, default=300, metavar="SECONDES",
                   help="inactivité avant hibernation d'un onglet en arrière-plan (0 = jamais, défaut 300)")
    p.add_argument("--sans-predictif", action="store_true", help="pas de réveil anticipé au survol")
    p.add_argument("--sans-service-workers", action="store_true",
                   help="désactive les service workers (moins de processus ; perd le hors-ligne et les notifications)")
    p.add_argument("--isolation-sites", action="store_true",
                   help="iframes inter-sites dans des processus séparés (expérimental dans WebKit)")
    p.add_argument("--modele-cache", choices=["document", "web"], default="document")
    p.add_argument("--limite-memoire", type=int, default=1024, metavar="MO",
                   help="limite de pression mémoire par processus web (0 = défaut du moteur)")
    p.add_argument("--profil", type=Path, help="dossier de profil (pour un profil vierge ou de test)")
    a = p.parse_args(argv)

    urls = list(a.urls)
    if a.fichier_urls:
        urls += [l.strip() for l in a.fichier_urls.read_text().splitlines()
                 if l.strip() and not l.lstrip().startswith("#")]
    return Config(jit=a.jit, bloqueur=not a.sans_bloqueur, hiberner_apres=a.hiberner_apres,
                  predictif=not a.sans_predictif, service_workers=not a.sans_service_workers,
                  isolation_sites=a.isolation_sites,
                  modele_cache=a.modele_cache, limite_memoire_mo=a.limite_memoire,
                  profil=a.profil, urls=urls)


def main(argv=None) -> int:
    cfg = analyser(sys.argv[1:] if argv is None else argv)
    appliquer_environnement(cfg)  # avant tout import de WebKit

    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gio, Gtk

    from .fenetre import Navigateur

    app = Gtk.Application(application_id="brume.prototype", flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.connect("activate", lambda a: Navigateur(a, cfg).present())
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    sys.exit(main())
