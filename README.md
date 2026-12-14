# Brume

Prototype de navigateur pour Linux qui cherche à consommer **beaucoup moins de RAM que Chrome** sans sacrifier la sécurité. C'est une expérience : il sert à mesurer des idées, pas à remplacer votre navigateur.

Brume est une interface GTK4 en Python au-dessus du moteur **WebKitGTK 6** (celui de GNOME Web). Il combine quatre idées :

| Idée | Dans le prototype | Statut |
|---|---|---|
| **JavaScript sans JIT** | Les processus web tournent avec `JSC_useJIT=false` : le JavaScript est interprété, sans génération de code machine à l'exécution. | ✅ Implémenté, vérifié par `tests/test_jit.py` |
| **Blocage des pubs et traqueurs** | Les requêtes tierces vers ~90 domaines publicitaires (plus une liste téléchargeable) sont bloquées par un filtre que WebKit compile en automate natif. | ✅ Implémenté |
| **Hibernation des onglets** | Après une période d'inactivité, l'onglet est capturé (défilement, formulaires, sessionStorage, historique, capture d'écran) puis son processus web est **terminé**. Au réveil, la page est rechargée et son état réappliqué. | ✅ Implémenté (avec rechargement, voir limites), vérifié par `tests/test_hibernation.py` |
| **Réveil prédictif** | Le réveil commence dès le survol de l'onglet, avant le clic. | ✅ Implémenté |
| **Service workers** | Arrêtés rapidement quand ils sont inactifs ; désactivables (`--sans-service-workers`). |  ✅ Implémenté |
| **Isolation** | Un processus web par onglet, bac à sable `bubblewrap` + seccomp (fournis par WebKitGTK), processus distinct par site lors des navigations. Isolation des iframes inter-sites en option (`--isolation-sites`, expérimentale dans WebKit). | ✅ Fourni par le moteur |
| **Caches réduits et pression mémoire** | Modèle de cache « document », cache précédent/suivant désactivé, purge des caches et ramasse-miettes dès 30 % d'une limite par processus. | ✅ Implémenté |

## Lancer

Prérequis (déjà présents sur Pop!_OS 24.04 / Ubuntu 24.04 avec GNOME) : Python 3.10+, PyGObject, GTK 4, WebKitGTK 6.0 (`gir1.2-webkit-6.0`), `bubblewrap`.

```sh
python3 -m brume                                  # navigateur normal
python3 -m brume --hiberner-apres 20 lemonde.fr   # hibernation rapide, pour voir le mécanisme
python3 -m brume --help                           # toutes les options
```

La barre d'état affiche en continu la **RAM réelle (PSS)** de tout le navigateur, détaillée par type de processus, ainsi que le nombre d'onglets vivants et hibernés et la durée du dernier réveil. Survolez un onglet pour savoir pourquoi il est gardé actif.

Raccourcis : Ctrl+T, Ctrl+W, Ctrl+L, Ctrl+R, Ctrl+Tab, Ctrl+Maj+H (hiberner tout l'arrière-plan maintenant).

Liste de blocage étendue (facultatif) : `python3 tools/maj_liste_blocage.py`.

## Règles d'hibernation

Un onglet en arrière-plan est hiberné après `--hiberner-apres` secondes (300 par défaut), **sauf** s'il :
- joue du son ;
- utilise la caméra, le micro ou le partage d'écran ;
- a une connexion temps réel ouverte (WebSocket, WebRTC, EventSource), comptée par un script injecté avant ceux de la page ;
- est en cours de chargement.

Ce qui est conservé pendant l'hibernation, **uniquement en RAM et jamais sur disque** : l'historique de l'onglet, la position de défilement, les champs de formulaire modifiés, le sessionStorage (1 Mo au plus) et une capture d'écran PNG. Les **mots de passe et les champs de carte bancaire ne sont jamais conservés**. Les fonctions de capture tournent dans un monde JavaScript isolé : la page ne peut ni les voir ni les modifier.

## Mesurer

```sh
python3 tests/test_hibernation.py   # cycle complet hibernation → réveil (ouvre une fenêtre)
python3 tests/test_jit.py           # prouve que le JIT est coupé
python3 bench/mesurer.py            # Chrome contre les variantes de Brume, sur bench/sites.txt
```

Le banc lance chaque navigateur avec un profil vierge, ouvre les mêmes sites (un onglet chacun) et relève la **PSS** de tout l'arbre de processus. La PSS répartit chaque page mémoire partagée entre les processus qui la partagent : l'addition donne donc la consommation réelle, sans double comptage. Les résultats détaillés sont enregistrés dans `resultats/`.

### Premiers résultats (14 décembre 2026)

Machine : Pop!_OS 24.04, 12 cœurs, 14 Go de RAM, WebKitGTK 2.52.6. 10 onglets (`bench/sites.txt`), relevé après 150 s, hibernation après 30 s pour la variante complète.

| Variante | RAM réelle (PSS) | Écart avec Chrome |
|---|---|---|
| Google Chrome, réglages par défaut | **1 003 Mo** | — |
| Moteur WebKitGTK seul (JIT, sans bloqueur ni hibernation) | 2 158 Mo | +115 % |
| Brume sans hibernation (sans JIT, bloqueur, caches réduits) | 1 527 Mo | +52 % |
| **Brume complet** | **392 à 445 Mo** selon les essais | **−56 à −61 %** |

Ce que ces chiffres montrent :

1. **Le moteur WebKitGTK consomme deux fois plus que Chromium** à onglets égaux : un processus web vide pèse déjà ~87 Mo de PSS.
2. **Sans JIT, avec bloqueur et caches réduits, on gagne ~30 %** sur ce moteur, mais cela ne suffit pas à rattraper Chrome.
3. **L'hibernation fait l'essentiel du gain.** Après hibernation, il reste ~110 Mo d'interface Python, ~55 Mo de processus réseau et ~225 Mo de processus web : l'onglet visible et deux processus résiduels.
4. **Avant hibernation, le pic est comparable** : ~1 000 à 1 100 Mo pour Brume, ~1 250 Mo pour Chrome.

Chrome, avec son économiseur de mémoire, finit lui aussi par décharger les onglets inactifs, mais au bout d'un délai bien plus long et en perdant leur état. La comparaison montre donc un régime établi après quelques minutes, pas le coût d'une page isolée.

**Problème ouvert :** dans la session à 10 onglets, deux processus web d'environ 43 Mo chacun, créés au démarrage, survivent à l'hibernation de tous les onglets d'arrière-plan. Ce ne sont ni des service workers ni des SharedWorkers (testé), et ils n'apparaissent pas avec des sites simples. Les éliminer ferait passer Brume sous les 310 Mo.

**Pour viser −90 %**, les prochaines étapes sont, dans l'ordre de rendement :
1. identifier et supprimer les processus résiduels ;
2. une interface native (C ou Rust) au lieu de Python, soit environ −80 Mo ;
3. un moteur dont le coût de base par processus est réduit, ce qui demande de modifier le moteur (voir ci-dessous).

## Limites du prototype

- **Le réveil recharge la page.** WebKit ne sait pas sérialiser le tas JavaScript d'une page. Ce qui est en mémoire dans le JavaScript (un brouillon non enregistré dans un éditeur riche, l'état d'une application monopage) est donc perdu. Seul ce qui est dans le DOM (formulaires), le défilement et le sessionStorage est restauré. Une page obtenue par un formulaire POST peut demander une nouvelle soumission.
- **Les connexions temps réel ne sont détectées que dans le cadre principal**, pas dans les iframes.
- **L'interface est en Python** : son processus pèse plusieurs dizaines de Mo, qu'une interface en C ou en Rust réduirait.
- **Sans JIT, le calcul JavaScript intensif est bien plus lent** (×27 sur une boucle arithmétique pure, ×2 environ sur du code manipulant des objets, d'après `tests/test_jit.py`). La navigation courante y est peu sensible, mais les applications lourdes le sont.
- **Prototype non audité** : ne l'utilisez pas pour des usages sensibles.

## Ce qui demanderait de modifier le moteur

Ces briques de l'architecture visée ne peuvent pas être réalisées au-dessus de WebKitGTK sans le forker :

1. **Un vrai instantané du tas JavaScript** sur disque, chiffré, restauré page par page à la demande (`userfaultfd`), pour réveiller sans recharger.
2. **Un compilateur optimisant hors processus** : compilation guidée par les profils dans un processus séparé, code chargé en lecture seule et partagé, à la place du JIT.
3. **Un cache de code partagé** pour les bibliothèques JavaScript populaires précompilées.
4. **Un coût de base des processus web réduit**, en partageant en lecture seule tout ce qui n'est pas secret (données Unicode, polices, fonctions intégrées).
5. **Des parseurs en Rust** (HTML, CSS, images, polices) et l'isolation des bibliothèques C restantes (façon RLBox).

## Licence

GPL-3.0 ou ultérieure : voir [LICENSE](LICENSE).
