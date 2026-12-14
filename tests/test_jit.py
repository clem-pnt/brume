"""Vérifie que le mode sans JIT est réellement appliqué dans les processus web.

Lance le même calcul JavaScript avec et sans JIT, dans deux processus séparés
(les options de JavaScriptCore sont lues au démarrage du processus web).
Lancer : python3 tests/test_jit.py
"""

import json
import subprocess
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

CALCUL = """
(() => {
  const t0 = performance.now();
  let s = 0;
  for (let i = 0; i < 100_000_000; i++) s = (s + i * 7) | 0;
  const boucle = performance.now() - t0;
  const t1 = performance.now();
  const objets = [];
  for (let i = 0; i < 300_000; i++) objets.push({ a: i, b: String(i) });
  objets.sort((x, y) => y.a - x.a);
  const objetsMs = performance.now() - t1;
  return JSON.stringify({ boucle, objets: objetsMs, wasm: typeof WebAssembly });
})()
"""


def mesurer(jit: bool):
    from brume.config import Config, appliquer_environnement
    appliquer_environnement(Config(jit=jit))
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("WebKit", "6.0")
    from gi.repository import Gtk, WebKit

    app = Gtk.Application(application_id="brume.testjit")

    def activer(a):
        fen = Gtk.ApplicationWindow(application=a, default_width=400, default_height=300)
        vue = WebKit.WebView()
        fen.set_child(vue)
        fen.present()

        def charge(v, evenement):
            if evenement == WebKit.LoadEvent.FINISHED:
                v.evaluate_javascript(CALCUL, -1, None, None, None, fini)

        def fini(v, r, *_):
            print(v.evaluate_javascript_finish(r).to_string(), flush=True)
            a.quit()
        vue.connect("load-changed", charge)
        vue.load_html("<p>test</p>", "about:blank")
    app.connect("activate", activer)
    app.run([])


if __name__ == "__main__":
    if len(sys.argv) > 1:
        mesurer(sys.argv[1] == "jit")
        sys.exit(0)
    res = {}
    for mode in ("jit", "sans-jit"):
        sortie = subprocess.run([sys.executable, __file__, mode], capture_output=True, text=True, timeout=180)
        ligne = [l for l in sortie.stdout.splitlines() if l.startswith("{")]
        res[mode] = json.loads(ligne[-1])
        print(f"{mode:9s} boucle : {res[mode]['boucle']:7.0f} ms   objets : {res[mode]['objets']:6.0f} ms"
              f"   WebAssembly : {res[mode]['wasm']}")
    ratio = res["sans-jit"]["boucle"] / res["jit"]["boucle"]
    print(f"\nRalentissement sur la boucle de calcul : ×{ratio:.1f}")
    print("RÉSULTAT :", "SUCCÈS (le JIT est bien coupé)" if ratio > 3 else "ÉCHEC (le JIT semble encore actif)")
    sys.exit(0 if ratio > 3 else 1)
