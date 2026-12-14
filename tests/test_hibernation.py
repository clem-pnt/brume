"""Test de bout en bout : un onglet modifié est hiberné, son processus disparaît,
puis il est réveillé avec son défilement, ses champs et son sessionStorage.

Ouvre une vraie fenêtre (il faut un affichage).  Lancer : python3 tests/test_hibernation.py
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from brume.config import Config, appliquer_environnement  # noqa: E402

PAGE = (RACINE / "tests" / "page_test.html").as_uri()
cfg = Config(hiberner_apres=3, predictif=False, profil=Path(tempfile.mkdtemp(prefix="brume-test-")),
             urls=[PAGE, "about:blank"])
appliquer_environnement(cfg)

import gi  # noqa: E402
gi.require_version("Gtk", "4.0")
gi.require_version("WebKit", "6.0")
from gi.repository import Gio, GLib, Gtk  # noqa: E402

from brume import memoire  # noqa: E402
from brume.fenetre import Navigateur  # noqa: E402

echecs, nav = [], None


def verifier(condition, message):
    print(("  OK   " if condition else "  ÉCHEC ") + message, flush=True)
    if not condition:
        echecs.append(message)


def processus_web():
    return sum(1 for pid, nom in memoire.arbre(os.getpid()) if nom.startswith("WebKitWebProces"))


def js(vue, code, rappel, monde=None):
    vue.evaluate_javascript(code, -1, monde, None, None,
                            lambda v, r, *_: rappel(v.evaluate_javascript_finish(r).to_string()))


def attendre(condition, puis, delai=20):
    fin = time.monotonic() + delai

    def sonder():
        if condition():
            puis()
            return GLib.SOURCE_REMOVE
        if time.monotonic() > fin:
            verifier(False, "délai dépassé")
            terminer()
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE
    GLib.timeout_add(100, sonder)


def etape_1():
    """Les deux onglets sont chargés : on remplit l'onglet de test."""
    onglet = nav.onglets[0]
    nav.carnet.set_current_page(0)
    code = """
      document.getElementById('nom').value = 'Clément';
      document.querySelector('[name=message]').value = 'Bonjour\\nligne 2';
      document.querySelector('[name=choix]').checked = true;
      document.getElementById('pays').selectedIndex = 2;
      document.getElementById('secret').value = 'motdepasse';
      sessionStorage.setItem('panier', '3 articles');
      window.scrollTo(0, 5000);
      JSON.stringify({y: scrollY, n: compteurChargements});
    """
    def suite(res):
        global avant
        avant = json.loads(res)
        print(f"  page remplie, défilement à {avant['y']} px", flush=True)
        GLib.timeout_add(300, etape_2)
    js(onglet.vue, code, suite)


def etape_2():
    """On passe à l'autre onglet : le premier doit hiberner après 3 s."""
    global proc_avant
    proc_avant = processus_web()
    nav.carnet.set_current_page(1)
    attendre(lambda: nav.onglets[0].hiberne, etape_3)
    return GLib.SOURCE_REMOVE


def etape_3():
    def apres():
        proc_apres = processus_web()
        o = nav.onglets[0]
        verifier(o.vue is None, "l'onglet hiberné n'a plus de vue web")
        verifier(proc_apres == proc_avant - 1, f"processus web : {proc_avant} → {proc_apres}")
        if os.environ.get("BRUME_CAPTURE") and o.capture_png:
            Path(os.environ["BRUME_CAPTURE"]).write_bytes(o.capture_png.get_data())
        verifier(o.capture_png is not None, f"capture d'écran conservée ({o.capture_png.get_size() // 1024 if o.capture_png else 0} Ko)")
        verifier(o.etat_page and not any(c.get("valeur") == "motdepasse" for c in o.etat_page["champs"]),
                 "le mot de passe n'est pas conservé")
        nav.carnet.set_current_page(0)
        attendre(lambda: not o.hiberne and not o.en_reveil, etape_4)
        return GLib.SOURCE_REMOVE
    GLib.timeout_add(1500, apres)  # laisse le processus se terminer


def etape_4():
    def controle(res):
        etat = json.loads(res)
        print(f"  état après réveil : {etat}", flush=True)
        verifier(etat["n"] == avant["n"] + 1, "la page a été rechargée (un nouveau chargement)")
        verifier(etat["nom"] == "Clément", "champ texte restauré")
        verifier(etat["message"] == "Bonjour\nligne 2", "zone de texte restaurée")
        verifier(etat["choix"] is True, "case à cocher restaurée")
        verifier(etat["pays"] == 2, "liste déroulante restaurée")
        verifier(etat["secret"] == "", "mot de passe NON restauré (volontaire)")
        verifier(etat["panier"] == "3 articles", "sessionStorage restauré")
        verifier(abs(etat["y"] - avant["y"]) < 5, f"défilement restauré ({etat['y']} px)")
        verifier(nav.dernier_reveil_ms is not None, f"réveil mesuré : {nav.dernier_reveil_ms:.0f} ms")
        terminer()
    code = """JSON.stringify({n: compteurChargements, y: scrollY,
      nom: document.getElementById('nom').value,
      message: document.querySelector('[name=message]').value,
      choix: document.querySelector('[name=choix]').checked,
      pays: document.getElementById('pays').selectedIndex,
      secret: document.getElementById('secret').value,
      panier: sessionStorage.getItem('panier')})"""
    GLib.timeout_add(1500, lambda: js(nav.onglets[0].vue, code, controle) and False)


def terminer():
    print("\nRÉSULTAT :", "SUCCÈS" if not echecs else f"{len(echecs)} échec(s)", flush=True)
    app.quit()


def demarrer(a):
    global nav
    nav = Navigateur(a, cfg)
    nav.present()
    attendre(lambda: len(nav.onglets) == 2 and all(o.vue and not o.vue.is_loading() for o in nav.onglets),
             lambda: GLib.timeout_add(500, lambda: etape_1() and False))


app = Gtk.Application(application_id="brume.test", flags=Gio.ApplicationFlags.NON_UNIQUE)
app.connect("activate", demarrer)
app.run([])
sys.exit(1 if echecs else 0)
