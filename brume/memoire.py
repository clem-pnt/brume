"""Mesure de la RAM réellement occupée par un arbre de processus.

On utilise la PSS (Proportional Set Size) : chaque page partagée entre N
processus compte pour 1/N dans chacun. Additionner les PSS donne donc la
consommation réelle de l'ensemble, sans compter deux fois les bibliothèques
partagées (contrairement à la RSS qu'affichent la plupart des moniteurs).
"""

import os
from collections import defaultdict


def _table_processus() -> dict[int, tuple[int, str]]:
    table = {}
    for nom in os.listdir("/proc"):
        if not nom.isdigit():
            continue
        try:
            with open(f"/proc/{nom}/stat") as f:
                brut = f.read()
        except OSError:
            continue
        fin_nom = brut.rfind(")")
        commande = brut[brut.find("(") + 1:fin_nom]
        champs = brut[fin_nom + 2:].split()
        table[int(nom)] = (int(champs[1]), commande)
    return table


def arbre(racine: int) -> list[tuple[int, str]]:
    """Le processus racine et tous ses descendants : [(pid, nom)]."""
    table = _table_processus()
    enfants = defaultdict(list)
    for pid, (ppid, _) in table.items():
        enfants[ppid].append(pid)
    resultat, a_voir = [], [racine]
    while a_voir:
        pid = a_voir.pop()
        if pid in table:
            resultat.append((pid, table[pid][1]))
        a_voir.extend(enfants.get(pid, ()))
    return resultat


def pss_ko(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/smaps_rollup") as f:
            for ligne in f:
                if ligne.startswith("Pss:"):
                    return int(ligne.split()[1])
    except OSError:
        pass
    return None


def _ligne_commande(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return f.read().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return ""


def categorie(pid: int, nom: str, racine: int) -> str:
    if pid == racine:
        return "interface"
    if nom.startswith("WebKitWebProces"):
        return "web"
    if nom.startswith("WebKitNetworkPr"):
        return "réseau"
    if nom.startswith("WebKitGPUProces"):
        return "gpu"
    if nom in ("bwrap", "xdg-dbus-proxy"):
        return "bac à sable"
    # Chrome : le rôle du processus est dans --type=
    ligne = _ligne_commande(pid)
    if "--type=renderer" in ligne:
        return "web"
    if "--type=gpu-process" in ligne:
        return "gpu"
    if "--utility-sub-type=network" in ligne:
        return "réseau"
    if "--type=zygote" in ligne:
        return "zygote"
    if "--type=" in ligne:
        return "autre"
    return "interface"


def mesurer(racine: int) -> dict:
    """Retourne {'total_ko', 'par_categorie': {cat: ko}, 'nb_par_categorie': {cat: n}, 'processus': [...]}."""
    par_cat, nb_cat, procs, total = defaultdict(int), defaultdict(int), [], 0
    for pid, nom in arbre(racine):
        ko = pss_ko(pid)
        if ko is None:
            continue
        cat = categorie(pid, nom, racine)
        par_cat[cat] += ko
        nb_cat[cat] += 1
        total += ko
        procs.append((pid, nom, cat, ko))
    return {"total_ko": total, "par_categorie": dict(par_cat),
            "nb_par_categorie": dict(nb_cat), "processus": procs}
