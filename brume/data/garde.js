// Injecté dans le monde principal de chaque page, avant ses propres scripts.
// Compte les connexions temps réel ouvertes (WebSocket, WebRTC, EventSource) :
// un onglet qui en a ne doit pas être hiberné, sinon il raterait des messages.
(() => {
  if (window.__brumeGarde) return;
  window.__brumeGarde = true;
  let ouvertes = 0;
  const signaler = () => {
    try { window.webkit.messageHandlers.brume.postMessage({ type: "connexions", nombre: ouvertes }); } catch (e) {}
  };
  const suivre = () => {
    ouvertes++; signaler();
    let finie = false;
    return () => { if (!finie) { finie = true; ouvertes--; signaler(); } };
  };
  const envelopper = (nom, brancher) => {
    const Original = window[nom];
    if (!Original) return;
    window[nom] = new Proxy(Original, {
      construct(cible, args, nouvelleCible) {
        const objet = Reflect.construct(cible, args, nouvelleCible);
        brancher(objet, suivre());
        return objet;
      },
    });
  };
  envelopper("WebSocket", (ws, fin) => {
    ws.addEventListener("close", fin);
  });
  envelopper("EventSource", (es, fin) => {
    es.addEventListener("error", () => { if (es.readyState === 2) fin(); });
    const fermer = es.close.bind(es);
    es.close = () => { fin(); fermer(); };
  });
  envelopper("RTCPeerConnection", (pc, fin) => {
    pc.addEventListener("connectionstatechange", () => {
      if (pc.connectionState === "closed" || pc.connectionState === "failed") fin();
    });
    const fermer = pc.close.bind(pc);
    pc.close = () => { fin(); fermer(); };
  });
})();
