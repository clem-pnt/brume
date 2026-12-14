#!/usr/bin/env python3
"""Banc de mesure : RAM réelle (PSS) de Chrome et de plusieurs variantes de Brume
sur la même liste de sites.

Chaque variante est lancée avec un profil vierge, ouvre tous les sites (un onglet
chacun, le dernier au premier plan), puis la PSS de tout son arbre de processus
est relevée à intervalles réguliers. Le chiffre retenu est la médiane des
derniers relevés.

Exemple : python3 bench/mesurer.py --duree 120 --variantes chrome,brume
"""

import argparse
import json
import os
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))
from brume import memoire  # noqa: E402

VARIANTES = {
    "chrome": "Google Chrome, réglages par défaut",
    "brume-moteur": "Moteur WebKit seul : JIT, sans bloqueur, sans hibernation, caches normaux",
    "brume-sans-hibernation": "Brume sans JIT + bloqueur + caches réduits, sans hibernation",
    "brume": "Brume complet : sans JIT + bloqueur + caches réduits + hibernation",
    "brume-sans-sw": "Brume complet, service workers désactivés",
}


def commande(variante: str, profil: Path, sites: Path, urls: list[str], hiberner: float) -> list[str]:
    if variante == "chrome":
        chrome = shutil.which("google-chrome") or shutil.which("chromium") or "google-chrome"
        return [chrome, f"--user-data-dir={profil}", "--no-first-run", "--no-default-browser-check",
                "--disable-sync", "--password-store=basic", *urls]
    base = [sys.executable, "-m", "brume", "--profil", str(profil), "--fichier-urls", str(sites)]
    if variante == "brume-moteur":
        return base + ["--jit", "--sans-bloqueur", "--hiberner-apres", "0", "--modele-cache", "web",
                       "--limite-memoire", "0"]
    if variante == "brume-sans-hibernation":
        return base + ["--hiberner-apres", "0"]
    if variante == "brume":
        return base + ["--hiberner-apres", str(hiberner)]
    if variante == "brume-sans-sw":
        return base + ["--hiberner-apres", str(hiberner), "--sans-service-workers"]
    raise SystemExit(f"variante inconnue : {variante}")


def lancer(variante, sites, urls, duree, intervalle, hiberner, journal: Path):
    profil = Path(tempfile.mkdtemp(prefix=f"bench-{variante}-"))
    cmd = commande(variante, profil, sites, urls, hiberner)
    print(f"\n▶ {variante} — {VARIANTES[variante]}", flush=True)
    journal.parent.mkdir(parents=True, exist_ok=True)
    with open(journal, "w") as sortie:
        proc = subprocess.Popen(cmd, cwd=RACINE, start_new_session=True,
                                stdout=sortie, stderr=subprocess.STDOUT)
    releves, debut = [], time.monotonic()
    try:
        while (t := time.monotonic() - debut) < duree:
            time.sleep(intervalle)
            if proc.poll() is not None:
                print("  le navigateur s'est arrêté prématurément", flush=True)
                break
            m = memoire.mesurer(proc.pid)
            releves.append({"t": round(t + intervalle), "total_mo": m["total_ko"] / 1024,
                            "par_categorie_mo": {k: v / 1024 for k, v in m["par_categorie"].items()},
                            "nb_processus": len(m["processus"]),
                            "nb_web": m["nb_par_categorie"].get("web", 0)})
            r = releves[-1]
            print(f"  t={r['t']:4d}s  {r['total_mo']:7.0f} Mo  ({r['nb_processus']} processus, "
                  f"{r['nb_web']} web)", flush=True)
    finally:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(10)
        except (ProcessLookupError, subprocess.TimeoutExpired):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        shutil.rmtree(profil, ignore_errors=True)
    fin = releves[-4:] or [{"total_mo": 0, "par_categorie_mo": {}, "nb_processus": 0, "nb_web": 0}]
    return {
        "variante": variante, "description": VARIANTES[variante],
        "final_mo": statistics.median(r["total_mo"] for r in fin),
        "pic_mo": max((r["total_mo"] for r in releves), default=0),
        "nb_processus_final": fin[-1]["nb_processus"], "nb_web_final": fin[-1]["nb_web"],
        "detail_final_mo": fin[-1]["par_categorie_mo"], "releves": releves,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sites", type=Path, default=RACINE / "bench" / "sites.txt")
    p.add_argument("--duree", type=float, default=150, help="secondes par variante")
    p.add_argument("--intervalle", type=float, default=5)
    p.add_argument("--hiberner-apres", type=float, default=30,
                   help="délai d'hibernation pour la variante « brume » (défaut 30 s, pour un banc court)")
    p.add_argument("--variantes", default=",".join(VARIANTES))
    p.add_argument("--sortie", type=Path, default=RACINE / "resultats" / f"bench-{time.strftime('%Y%m%d-%H%M%S')}.json")
    a = p.parse_args()

    urls = [l.strip() for l in a.sites.read_text().splitlines() if l.strip() and not l.startswith("#")]
    resultats = [lancer(v, a.sites, urls, a.duree, a.intervalle, a.hiberner_apres,
                        a.sortie.with_name(f"{a.sortie.stem}-{v}.log"))
                 for v in a.variantes.split(",")]

    reference = next((r["final_mo"] for r in resultats if r["variante"] == "chrome"), None)
    print(f"\n=== {len(urls)} onglets, RAM réelle (PSS) après {a.duree:.0f} s ===")
    print(f"{'variante':24s} {'final':>9s} {'pic':>9s} {'processus':>10s} {'vs Chrome':>10s}")
    for r in resultats:
        ecart = f"{(r['final_mo'] / reference - 1) * 100:+.0f} %" if reference else "—"
        print(f"{r['variante']:24s} {r['final_mo']:7.0f} Mo {r['pic_mo']:7.0f} Mo "
              f"{r['nb_processus_final']:10d} {ecart:>10s}")
    for r in resultats:
        detail = ", ".join(f"{k} {v:.0f}" for k, v in sorted(r["detail_final_mo"].items(), key=lambda kv: -kv[1]))
        print(f"  {r['variante']}: {detail}")

    a.sortie.parent.mkdir(parents=True, exist_ok=True)
    a.sortie.write_text(json.dumps({"date": time.strftime("%Y-%m-%d %H:%M"), "sites": urls,
                                    "duree_s": a.duree, "resultats": resultats}, ensure_ascii=False, indent=1))
    print(f"\nRésultats détaillés : {a.sortie}")


if __name__ == "__main__":
    main()
