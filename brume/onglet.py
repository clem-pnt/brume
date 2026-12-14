"""Un onglet et son cycle de vie : actif → arrière-plan → hiberné → réveillé.

Hiberner = capturer l'état de la page (défilement, formulaires, sessionStorage,
historique de l'onglet) et une capture d'écran compressée, puis TERMINER le
processus web de l'onglet. L'onglet ne coûte alors plus que quelques centaines
de Ko dans le processus d'interface.

Réveiller = recréer une vue, restaurer l'historique, recharger la page (depuis
le cache disque quand c'est possible), puis réappliquer l'état capturé. La
capture d'écran reste affichée par-dessus jusqu'à ce que la page soit prête.
Rien de tout cela n'est écrit sur disque.

Limite du prototype : WebKit ne sait pas sérialiser le tas JavaScript, donc le
réveil RECHARGE la page au lieu de restaurer sa mémoire. Un vrai instantané du
tas nécessiterait de modifier le moteur (voir README).
"""

import json
import time

from gi.repository import Gdk, GLib, Gtk, Pango, WebKit


class Onglet:
    def __init__(self, navigateur, uri: str | None = None):
        self.nav = navigateur
        self.moteur = navigateur.moteur
        self.vue: WebKit.WebView | None = None
        self.gestionnaire = None
        self._signaux = []

        self.titre = "Nouvel onglet"
        self.uri = uri or ""
        self.hiberne = False
        self.en_hibernation = False   # capture en cours
        self.en_reveil = False
        self.arriere_plan_depuis = time.monotonic()
        self.connexions = 0
        self.raison_maintien = ""

        self.capture_png: GLib.Bytes | None = None
        self.etat_session: GLib.Bytes | None = None
        self.etat_page: dict | None = None
        self._script_session = None
        self._debut_reveil = 0.0
        self._image: Gtk.Picture | None = None
        self._minuteur_survol = 0

        self.conteneur = Gtk.Overlay(hexpand=True, vexpand=True)
        self._construire_etiquette()
        self._creer_vue()
        if uri:
            self.vue.load_uri(uri)

    # --- Interface --------------------------------------------------------

    def _construire_etiquette(self):
        self.etiquette = Gtk.Box(spacing=4)
        self._texte = Gtk.Label(label=self.titre, ellipsize=Pango.EllipsizeMode.END,
                                max_width_chars=18, width_chars=12, xalign=0)
        fermer = Gtk.Button(icon_name="window-close-symbolic", has_frame=False)
        fermer.connect("clicked", lambda *_: self.nav.fermer_onglet(self))
        self.etiquette.append(self._texte)
        self.etiquette.append(fermer)

        survol = Gtk.EventControllerMotion()
        survol.connect("enter", self._survol_entree)
        survol.connect("leave", self._survol_sortie)
        self.etiquette.add_controller(survol)

    def maj_etiquette(self):
        prefixe = "💤 " if self.hiberne else ""
        self._texte.set_label(prefixe + (self.titre or self.uri or "Sans titre"))
        if self.hiberne:
            taille = (self.capture_png.get_size() if self.capture_png else 0) + \
                     (self.etat_session.get_size() if self.etat_session else 0)
            info = f"Hiberné : aucun processus, {taille / 1024:.0f} Ko conservés en mémoire"
        elif self.raison_maintien:
            info = f"Gardé actif : {self.raison_maintien}"
        else:
            info = "Actif"
        self.etiquette.set_tooltip_text(f"{self.titre}\n{self.uri}\n{info}")

    # Réveil prédictif : entre le survol et le clic s'écoulent ~200-300 ms.
    def _survol_entree(self, *_):
        if self.hiberne and self.nav.cfg.predictif and not self._minuteur_survol:
            self._minuteur_survol = GLib.timeout_add(120, self._reveil_predictif)

    def _survol_sortie(self, *_):
        if self._minuteur_survol:
            GLib.source_remove(self._minuteur_survol)
            self._minuteur_survol = 0

    def _reveil_predictif(self):
        self._minuteur_survol = 0
        if self.hiberne:
            self.nav.journal(f"réveil anticipé (survol) : {self.titre}")
            self.reveiller()
        return GLib.SOURCE_REMOVE

    # --- Vue web ------------------------------------------------------------

    def _creer_vue(self):
        self.gestionnaire = self.moteur.nouveau_gestionnaire()
        self.vue = self.moteur.nouvelle_vue(self.gestionnaire)
        v, g = self.vue, self.gestionnaire
        self._signaux = [
            (g, g.connect("script-message-received::brume", self._message)),
            (v, v.connect("notify::title", self._titre_change)),
            (v, v.connect("notify::uri", self._uri_change)),
            (v, v.connect("notify::estimated-load-progress", lambda *_: self.nav.maj_navigation(self))),
            (v, v.connect("load-changed", self._chargement)),
            (v, v.connect("decide-policy", self._politique)),
            (v, v.connect("web-process-terminated", self._processus_termine)),
        ]
        self.conteneur.set_child(v)

    def _detruire_vue(self):
        vue, self.vue = self.vue, None
        for objet, ident in self._signaux:
            objet.disconnect(ident)
        self._signaux = []
        self.conteneur.set_child(None)
        if vue is not None:
            vue.terminate_web_process()
        self.gestionnaire = None
        self.connexions = 0

    def _message(self, _gestionnaire, valeur):
        try:
            msg = json.loads(valeur.to_json(0))
        except (ValueError, TypeError):
            return
        if msg.get("type") == "connexions":
            self.connexions = max(0, int(msg.get("nombre", 0)))

    def _titre_change(self, vue, _):
        self.titre = vue.get_title() or self.titre
        self.maj_etiquette()

    def _uri_change(self, vue, _):
        self.uri = vue.get_uri() or ""
        self.nav.maj_navigation(self)

    def _chargement(self, vue, evenement):
        if evenement == WebKit.LoadEvent.STARTED:
            self.connexions = 0  # nouvelle page : les anciennes connexions sont fermées
        if evenement == WebKit.LoadEvent.FINISHED and self.en_reveil:
            self._fin_reveil()
        self.nav.maj_navigation(self)

    def _politique(self, vue, decision, type_decision):
        if type_decision == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION:
            uri = decision.get_navigation_action().get_request().get_uri()
            self.nav.ouvrir_onglet(uri, selectionner=True)
            decision.ignore()
            return True
        return False

    def _processus_termine(self, vue, raison):
        if raison == WebKit.WebProcessTerminationReason.TERMINATED_BY_API:
            return
        noms = {WebKit.WebProcessTerminationReason.CRASHED: "plantage",
                WebKit.WebProcessTerminationReason.EXCEEDED_MEMORY_LIMIT: "limite mémoire dépassée"}
        self.nav.journal(f"processus de l'onglet arrêté ({noms.get(raison, raison)}) : {self.titre} — rechargement")
        vue.reload()

    # --- Cycle de vie --------------------------------------------------------

    def passer_arriere_plan(self):
        self.arriere_plan_depuis = time.monotonic()

    def passer_premier_plan(self):
        if self.hiberne:
            self.reveiller()

    def raison_de_rester_actif(self) -> str:
        v = self.vue
        if v is None:
            return ""
        if v.is_playing_audio():
            return "joue du son"
        actif = WebKit.MediaCaptureState.ACTIVE
        if actif in (v.get_camera_capture_state(), v.get_microphone_capture_state(),
                     v.get_display_capture_state()):
            return "utilise la caméra, le micro ou le partage d'écran"
        if self.connexions > 0:
            return f"{self.connexions} connexion(s) temps réel ouverte(s)"
        if v.is_loading():
            return "en cours de chargement"
        return ""

    def hiberner(self):
        if self.hiberne or self.en_hibernation or self.en_reveil or self.vue is None:
            return
        self.en_hibernation = True
        vue = self.vue
        vue.evaluate_javascript("JSON.stringify(window.__brumeEtat ? __brumeEtat.capturer() : null)",
                                -1, "brume", None, None, lambda v, r, *_: self._etat_capture(v, r))

    def _etat_capture(self, vue, resultat):
        try:
            texte = vue.evaluate_javascript_finish(resultat).to_string()
            self.etat_page = json.loads(texte) if texte and texte != "null" else None
        except (GLib.Error, ValueError):
            self.etat_page = None
        vue.get_snapshot(WebKit.SnapshotRegion.VISIBLE, WebKit.SnapshotOptions.NONE, None,
                         lambda v, r, *_: self._capture_ecran(v, r))

    def _capture_ecran(self, vue, resultat):
        try:
            self.capture_png = vue.get_snapshot_finish(resultat).save_to_png_bytes()
        except GLib.Error:
            self.capture_png = None
        self.en_hibernation = False
        # L'onglet a pu être sélectionné ou fermé pendant la capture.
        if vue is not self.vue or self.nav.onglet_courant() is self:
            return
        self.etat_session = vue.get_session_state().serialize()
        self._detruire_vue()
        self.hiberne = True
        self._afficher_capture()
        self.maj_etiquette()
        self.nav.journal(f"hiberné : {self.titre}")
        self.nav.etat_change()

    def _afficher_capture(self):
        if self._image is not None:
            return
        if self.capture_png is not None:
            texture = Gdk.Texture.new_from_bytes(self.capture_png)
            self._image = Gtk.Picture(paintable=texture, content_fit=Gtk.ContentFit.COVER,
                                      can_shrink=True, hexpand=True, vexpand=True)
        else:
            self._image = Gtk.Label(label=f"💤 {self.titre}")
        self.conteneur.add_overlay(self._image)

    def _retirer_capture(self):
        if self._image is not None:
            self.conteneur.remove_overlay(self._image)
            self._image = None
        return GLib.SOURCE_REMOVE

    def reveiller(self):
        if not self.hiberne:
            return
        self._debut_reveil = time.monotonic()
        self.hiberne = False
        self.en_reveil = True
        self._creer_vue()  # la capture reste par-dessus la vue pendant le chargement
        # Le sessionStorage doit être remis AVANT que les scripts de la page ne s'exécutent.
        if self.etat_page and self.etat_page.get("session"):
            source = ("(() => { const e = %s; if (location.origin !== e.origine) return;"
                      " try { for (const [k, v] of Object.entries(e.session))"
                      " if (sessionStorage.getItem(k) === null) sessionStorage.setItem(k, v); } catch (x) {} })();"
                      % json.dumps({"origine": self.etat_page["origine"], "session": self.etat_page["session"]}))
            self._script_session = WebKit.UserScript.new_for_world(
                source, WebKit.UserContentInjectedFrames.TOP_FRAME,
                WebKit.UserScriptInjectionTime.START, "brume", None, None)
            self.gestionnaire.add_script(self._script_session)
        self.vue.restore_session_state(WebKit.WebViewSessionState.new(self.etat_session))
        element = self.vue.get_back_forward_list().get_current_item()
        if element is not None:
            self.vue.go_to_back_forward_list_item(element)
        elif self.uri:
            self.vue.load_uri(self.uri)
        self.etat_session = None
        self.maj_etiquette()
        self.nav.etat_change()

    def _fin_reveil(self):
        self.en_reveil = False
        if self._script_session is not None:
            self.gestionnaire.remove_script(self._script_session)
            self._script_session = None
        if self.etat_page:
            self.vue.evaluate_javascript(f"__brumeEtat.restaurer({json.dumps(self.etat_page)})",
                                         -1, "brume", None, None, None)
        self.etat_page = None
        self.capture_png = None
        duree = (time.monotonic() - self._debut_reveil) * 1000
        self.nav.journal(f"réveillé en {duree:.0f} ms : {self.titre}")
        self.nav.dernier_reveil_ms = duree
        # Laisse une image au moteur pour peindre avant de retirer la capture.
        GLib.timeout_add(80, self._retirer_capture)
        self.maj_etiquette()
        self.arriere_plan_depuis = time.monotonic()

    def fermer(self):
        if self.vue is not None:
            self._detruire_vue()
        self._survol_sortie()
