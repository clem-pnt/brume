"""Objets du moteur partagés par tous les onglets : contexte, session réseau, réglages."""

from pathlib import Path

from gi.repository import WebKit

from .bloqueur import Bloqueur
from .config import Config

DATA = Path(__file__).parent / "data"


class Moteur:
    def __init__(self, cfg: Config, quand_pret):
        self.cfg = cfg
        cfg.dossier_donnees.mkdir(parents=True, exist_ok=True)
        cfg.dossier_cache.mkdir(parents=True, exist_ok=True)

        # Pression mémoire : au-delà de ces seuils (fraction de la limite), le
        # processus web vide ses caches et lance un ramasse-miettes complet.
        pression = WebKit.MemoryPressureSettings.new()
        if cfg.limite_memoire_mo:
            pression.set_memory_limit(cfg.limite_memoire_mo)
            pression.set_conservative_threshold(0.3)
            pression.set_strict_threshold(0.5)
            pression.set_poll_interval(5.0)
        WebKit.NetworkSession.set_memory_pressure_settings(pression)
        self.contexte = WebKit.WebContext(memory_pressure_settings=pression)
        self.contexte.set_cache_model(
            WebKit.CacheModel.WEB_BROWSER if cfg.modele_cache == "web" else WebKit.CacheModel.DOCUMENT_BROWSER)

        self.session = WebKit.NetworkSession.new(
            str(cfg.dossier_donnees / "web"), str(cfg.dossier_cache / "web"))
        self.session.set_itp_enabled(True)  # prévention du pistage intersite

        self.reglages = WebKit.Settings()
        # Le cache « précédent/suivant » garde des pages entières en mémoire : désactivé.
        self.reglages.set_enable_page_cache(False)
        self._fonction("SiteIsolation", cfg.isolation_sites)
        # Les service workers vivent dans leur propre processus, qui survit à
        # l'hibernation de l'onglet : on les laisse s'arrêter vite quand ils sont inactifs.
        self._fonction("ShouldUseServiceWorkerShortTimeout", True)
        if not cfg.service_workers:
            self._fonction("ServiceWorkers", False)
        if not cfg.jit:
            self._fonction("CSSSelectorJITCompiler", False)

        self.script_garde = (DATA / "garde.js").read_text()
        self.script_etat = (DATA / "etat.js").read_text()
        self.bloqueur = Bloqueur(cfg.dossier_cache, cfg.dossier_donnees / "blocklist.txt",
                                 cfg.bloqueur, quand_pret)

    def _fonction(self, identifiant: str, actif: bool):
        fonctions = WebKit.Settings.get_all_features()
        for i in range(fonctions.get_length()):
            f = fonctions.get(i)
            if f.get_identifier() == identifiant:
                self.reglages.set_feature_enabled(f, actif)
                return
        print(f"[brume] fonction moteur inconnue : {identifiant}")

    def nouveau_gestionnaire(self) -> WebKit.UserContentManager:
        """Un gestionnaire de contenu par onglet : filtre + scripts de garde et d'état."""
        g = WebKit.UserContentManager()
        self.bloqueur.attacher(g)
        g.add_script(WebKit.UserScript.new(
            self.script_garde, WebKit.UserContentInjectedFrames.TOP_FRAME,
            WebKit.UserScriptInjectionTime.START, None, None))
        g.add_script(WebKit.UserScript.new_for_world(
            self.script_etat, WebKit.UserContentInjectedFrames.TOP_FRAME,
            WebKit.UserScriptInjectionTime.START, "brume", None, None))
        g.register_script_message_handler("brume", None)
        return g

    def nouvelle_vue(self, gestionnaire: WebKit.UserContentManager) -> WebKit.WebView:
        return WebKit.WebView(web_context=self.contexte, network_session=self.session,
                              user_content_manager=gestionnaire, settings=self.reglages)
