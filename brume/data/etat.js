// Injecté dans un monde JavaScript ISOLÉ ("brume") : la page ne voit pas ces
// fonctions et ne peut pas les modifier, mais elles partagent le même DOM.
// Elles capturent l'état visible d'une page avant hibernation et le restaurent au réveil.
(() => {
  const CHAMPS = "input, textarea, select";
  const EXCLUS = new Set(["password", "hidden", "file", "submit", "button", "reset", "image"]);
  // On ne conserve jamais les mots de passe ni les données de carte bancaire.
  const sensible = (el) => EXCLUS.has(el.type) || /^(cc-|one-time-code)/.test(el.autocomplete || "");
  const cocheable = (el) => el.type === "checkbox" || el.type === "radio";

  const capturer = () => {
    const champs = [];
    document.querySelectorAll(CHAMPS).forEach((el, index) => {
      if (sensible(el)) return;
      const modifie = cocheable(el)
        ? el.checked !== el.defaultChecked
        : el.tagName === "SELECT"
          ? [...el.options].some((o) => o.selected !== o.defaultSelected)
          : el.value !== el.defaultValue;
      if (!modifie) return;
      const memeNom = el.name ? [...document.getElementsByName(el.name)] : [];
      champs.push({
        index, id: el.id || null, nom: el.name || null, rangNom: memeNom.indexOf(el),
        valeur: cocheable(el) ? null : el.value, coche: el.checked,
      });
    });
    let session = {};
    try {
      let taille = 0;
      for (let i = 0; i < sessionStorage.length; i++) {
        const cle = sessionStorage.key(i), valeur = sessionStorage.getItem(cle);
        taille += cle.length + valeur.length;
        if (taille > 1_000_000) break;  // borne : 1 Mo de sessionStorage
        session[cle] = valeur;
      }
    } catch (e) { session = {}; }
    return { origine: location.origin, url: location.href, x: scrollX, y: scrollY, champs, session };
  };

  const retrouver = (c) => {
    if (c.id) { const el = document.getElementById(c.id); if (el) return el; }
    if (c.nom) { const el = document.getElementsByName(c.nom)[c.rangNom]; if (el) return el; }
    return document.querySelectorAll(CHAMPS)[c.index] || null;
  };

  const restaurer = (etat) => {
    if (!etat || location.href !== etat.url) return false;
    for (const c of etat.champs) {
      const el = retrouver(c);
      if (!el || sensible(el)) continue;
      if (cocheable(el)) el.checked = c.coche; else el.value = c.valeur;
      el.dispatchEvent(new Event("input", { bubbles: true }));
      el.dispatchEvent(new Event("change", { bubbles: true }));
    }
    // Le contenu chargé tardivement peut allonger la page : on réessaie le défilement.
    const defiler = () => window.scrollTo(etat.x, etat.y);
    defiler();
    requestAnimationFrame(defiler);
    setTimeout(defiler, 300);
    setTimeout(defiler, 1000);
    return true;
  };

  window.__brumeEtat = { capturer, restaurer };
})();
