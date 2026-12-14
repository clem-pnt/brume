"""Fenêtre du navigateur, gestion des onglets et politique d'hibernation."""

import os
import time
from urllib.parse import quote_plus

from gi.repository import Gio, GLib, Gtk

from . import memoire
from .config import Config
from .moteur import Moteur
from .onglet import Onglet

RECHERCHE = "https://duckduckgo.com/?q="


def normaliser(texte: str) -> str:
    texte = texte.strip()
    if not texte:
        return "about:blank"
    if "://" in texte or texte.startswith(("about:", "file:", "data:")):
        return texte
    if " " not in texte and "." in texte:
        return "https://" + texte
    return RECHERCHE + quote_plus(texte)


class Navigateur(Gtk.ApplicationWindow):
    def __init__(self, app: Gtk.Application, cfg: Config):
        super().__init__(application=app, title="Brume (prototype)", default_width=1280, default_height=820)
        self.cfg = cfg
        self.onglets: list[Onglet] = []
        self._courant: Onglet | None = None
        self.dernier_reveil_ms: float | None = None
        self._construire()
        self.moteur = Moteur(cfg, self._moteur_pret)
        GLib.timeout_add_seconds(2, self._cycle)

    # --- Construction ------------------------------------------------------

    def _construire(self):
        barre = Gtk.HeaderBar()
        self.bouton_retour = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Précédent")
        self.bouton_suivant = Gtk.Button(icon_name="go-next-symbolic", tooltip_text="Suivant")
        self.bouton_recharger = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Recharger")
        self.bouton_retour.connect("clicked", lambda *_: self._vue() and self._vue().go_back())
        self.bouton_suivant.connect("clicked", lambda *_: self._vue() and self._vue().go_forward())
        self.bouton_recharger.connect("clicked", lambda *_: self._vue() and self._vue().reload())
        for b in (self.bouton_retour, self.bouton_suivant, self.bouton_recharger):
            barre.pack_start(b)

        self.adresse = Gtk.Entry(hexpand=True, placeholder_text="Adresse ou recherche")
        self.adresse.connect("activate", self._aller)
        barre.set_title_widget(self.adresse)

        nouveau = Gtk.Button(icon_name="tab-new-symbolic", tooltip_text="Nouvel onglet (Ctrl+T)")
        nouveau.connect("clicked", lambda *_: self.nouvel_onglet())
        hiberner = Gtk.Button(label="💤", tooltip_text="Hiberner tous les onglets en arrière-plan (Ctrl+Maj+H)")
        hiberner.connect("clicked", lambda *_: self.hiberner_arriere_plan())
        barre.pack_end(nouveau)
        barre.pack_end(hiberner)
        self.set_titlebar(barre)

        self.carnet = Gtk.Notebook(scrollable=True, vexpand=True, show_border=False)
        self.carnet.connect("switch-page", self._page_changee)
        self.statut = Gtk.Label(xalign=0, margin_start=8, margin_end=8, margin_top=3, margin_bottom=3,
                                selectable=True)
        self.statut.add_css_class("dim-label")
        boite = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        boite.append(self.carnet)
        boite.append(self.statut)
        self.set_child(boite)

        actions = {
            "nouvel-onglet": (lambda: self.nouvel_onglet(), ["<Control>t"]),
            "fermer-onglet": (lambda: self._courant and self.fermer_onglet(self._courant), ["<Control>w"]),
            "adresse": (lambda: self.adresse.grab_focus(), ["<Control>l", "F6"]),
            "recharger": (lambda: self._vue() and self._vue().reload(), ["<Control>r", "F5"]),
            "onglet-suivant": (lambda: self._decaler(1), ["<Control>Tab"]),
            "onglet-precedent": (lambda: self._decaler(-1), ["<Control><Shift>Tab"]),
            "hiberner": (lambda: self.hiberner_arriere_plan(), ["<Control><Shift>h"]),
        }
        app = self.get_application()
        for nom, (fonction, raccourcis) in actions.items():
            action = Gio.SimpleAction.new(nom, None)
            action.connect("activate", lambda *_a, f=fonction: f())
            self.add_action(action)
            app.set_accels_for_action(f"win.{nom}", raccourcis)

    def _moteur_pret(self):
        urls = self.cfg.urls or [None]
        for i, url in enumerate(urls):
            self.ouvrir_onglet(normaliser(url) if url else None, selectionner=(i == len(urls) - 1))
        if not self.cfg.urls:
            self.adresse.grab_focus()
        self._maj_statut()

    # --- Onglets ------------------------------------------------------------

    def ouvrir_onglet(self, uri, selectionner=True) -> Onglet:
        onglet = Onglet(self, uri)
        self.onglets.append(onglet)
        num = self.carnet.append_page(onglet.conteneur, onglet.etiquette)
        self.carnet.set_tab_reorderable(onglet.conteneur, True)
        onglet.maj_etiquette()
        if selectionner:
            self.carnet.set_current_page(num)
        return onglet

    def nouvel_onglet(self):
        self.ouvrir_onglet(None)
        self.adresse.set_text("")
        self.adresse.grab_focus()

    def fermer_onglet(self, onglet: Onglet):
        onglet.fermer()
        self.onglets.remove(onglet)
        self.carnet.remove_page(self.carnet.page_num(onglet.conteneur))
        if self._courant is onglet:
            self._courant = None
        if not self.onglets:
            self.nouvel_onglet()
        self.etat_change()

    def onglet_courant(self) -> Onglet | None:
        return self._courant

    def _vue(self):
        return self._courant.vue if self._courant else None

    def _decaler(self, pas):
        n = self.carnet.get_n_pages()
        if n:
            self.carnet.set_current_page((self.carnet.get_current_page() + pas) % n)

    def _page_changee(self, _carnet, page, _num):
        nouveau = next((o for o in self.onglets if o.conteneur is page), None)
        if self._courant is not None and self._courant is not nouveau:
            self._courant.passer_arriere_plan()
        self._courant = nouveau
        if nouveau is not None:
            nouveau.passer_premier_plan()
            self.maj_navigation(nouveau)

    def _aller(self, entree):
        if self._courant is None:
            self.ouvrir_onglet(None)
        if self._courant.hiberne:
            self._courant.reveiller()
        self._courant.vue.load_uri(normaliser(entree.get_text()))
        self._courant.vue.grab_focus()

    def maj_navigation(self, onglet: Onglet):
        if onglet is not self._courant:
            return
        vue = onglet.vue
        if not self.adresse.has_focus():
            self.adresse.set_text(onglet.uri)
        self.bouton_retour.set_sensitive(bool(vue and vue.can_go_back()))
        self.bouton_suivant.set_sensitive(bool(vue and vue.can_go_forward()))
        progression = vue.get_estimated_load_progress() if vue and vue.is_loading() else 0.0
        self.adresse.set_progress_fraction(progression if progression < 1.0 else 0.0)

    # --- Hibernation ------------------------------------------------------------

    def _cycle(self):
        delai = self.cfg.hiberner_apres
        maintenant = time.monotonic()
        for onglet in list(self.onglets):
            if onglet is self._courant or onglet.hiberne or onglet.vue is None:
                continue
            raison = onglet.raison_de_rester_actif()
            if raison != onglet.raison_maintien:
                if raison:
                    self.journal(f"gardé actif ({raison}) : {onglet.titre}")
                onglet.raison_maintien = raison
                onglet.maj_etiquette()
            if delai > 0 and not raison and maintenant - onglet.arriere_plan_depuis >= delai:
                onglet.hiberner()
        self._maj_statut()
        return GLib.SOURCE_CONTINUE

    def hiberner_arriere_plan(self):
        for onglet in self.onglets:
            if onglet is not self._courant and not onglet.raison_de_rester_actif():
                onglet.hiberner()

    def etat_change(self):
        self._maj_statut()

    def journal(self, message: str):
        print(f"[brume] {message}", flush=True)

    def _maj_statut(self):
        m = memoire.mesurer(os.getpid())
        cat, nb = m["par_categorie"], m["nb_par_categorie"]
        mo = lambda k: cat.get(k, 0) / 1024
        hiberne = sum(o.hiberne for o in self.onglets)
        actifs = len(self.onglets) - hiberne
        parties = [
            f"RAM (PSS) : {m['total_ko'] / 1024:.0f} Mo",
            f"interface {mo('interface'):.0f} · web {mo('web'):.0f} ({nb.get('web', 0)} proc.) · "
            f"réseau {mo('réseau'):.0f} · GPU {mo('gpu'):.0f} · bac à sable {mo('bac à sable'):.0f}",
            f"onglets : {actifs} vivant(s), {hiberne} hiberné(s)",
            "JIT : " + ("activé" if self.cfg.jit else "désactivé"),
            ("bloqueur : %d domaines" % self.moteur.bloqueur.nb_regles) if self.cfg.bloqueur else "bloqueur : désactivé",
        ]
        if self.cfg.isolation_sites:
            parties.append("isolation des iframes : activée")
        if self.dernier_reveil_ms is not None:
            parties.append(f"dernier réveil : {self.dernier_reveil_ms:.0f} ms")
        self.statut.set_text("   |   ".join(parties))
