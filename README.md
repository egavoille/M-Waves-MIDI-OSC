<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo/logo-dark-bg.svg">
    <img src="docs/logo/logo-light-bg.svg" alt="M-Waves MIDI → OSC" width="420">
  </picture>
</p>

# M-Waves MIDI→OSC — v0.5

Convertit le MIDI des contrôleurs **M-VAVE SMC-Mixer**, **SMC-PAD** et **SMC-PAD Pocket** en messages **OSC** (UDP).
Tout se règle dans une page web : schéma du contrôleur, MIDI learn, message OSC par contrôle.
Fonctionne sur **Windows** et **macOS**. Interface en 10 langues, au choix dans le menu en haut à droite : français, anglais, espagnol, italien, allemand, portugais, néerlandais, polonais, tchèque, suédois.

## Lancer

1. Installer Python 3 si besoin : <https://www.python.org/downloads/> (sous Windows, cocher *Add python.exe to PATH*).
2. Brancher les contrôleurs en **USB** (plus fiable que le Bluetooth, surtout sous Windows).
3. Double-cliquer :
   - Windows : `Lancer_Windows.bat`
   - Mac : `Lancer_Mac.command` (si macOS refuse : clic droit > Ouvrir ; si le fichier n'est pas exécutable : `chmod +x Lancer_Mac.command` dans le Terminal)

Au premier lancement, les dépendances sont installées (connexion internet nécessaire, une seule fois).
La page **http://localhost:8765** s'ouvre ensuite dans le navigateur. La fenêtre de terminal doit rester ouverte : la fermer arrête l'appli.

## Utilisation

1. **Cible OSC** (en haut) : IP et port du logiciel qui reçoit, puis *Appliquer*.
   Exemple Eos : IP de la console, port *OSC UDP RX* réglé dans le Shell (Settings > Network).
2. Chaque contrôleur est reconnu automatiquement par le nom de son port MIDI. S'il reste « Non connecté », clique **Identifier par appui** puis appuie sur un pad ou bouge un contrôle : le port qui envoie le message lui est attribué et mémorisé. La liste des ports vus par le système s'affiche aussi sous la barre.
3. **Clique un contrôle** sur le schéma, puis **Apprendre** (ou double-clic, ou touche `L`) et bouge le vrai contrôle.
   Pour un encodeur, tourne-le **de plusieurs crans dans le même sens** : l'appli détecte son format (absolu ou relatif).
4. Choisis un **modèle** (Eos, QLab, générique) ou saisis l'**adresse OSC** et les **arguments**.
5. *Tester l'envoi* envoie le message sans toucher au contrôleur.

Tout est enregistré automatiquement. *Exporter* / *Importer* permettent de sauvegarder ou copier une configuration.

### Arguments

| Jeton | Valeur envoyée |
|---|---|
| `$v` | valeur calculée (entre Min et Max, ou crans × pas pour un encodeur) |
| `$n` | valeur normalisée 0–1 |
| `$raw` | valeur MIDI brute (0–127, ou 0–16383 en pitch bend) |
| `$d` | nombre de crans de l'encodeur (+/-) |
| `"texte"` | chaîne ; `$v` etc. y sont remplacés, ex. `"Chan 1 At $v#"` |
| `1` / `1.0` | entier / float |

Plusieurs arguments sont séparés par des espaces. Laisser vide pour n'envoyer aucun argument.

### Comportements

- **Valeur continue** : faders, potards, vélocité des pads.
- **Appui**, **Appui / relâché**, **Relâché**, **Bascule** : boutons et pads (Eos `/eos/key/...` attend 1 à l'appui et 0 au relâché).
- **Encodeur relatif** (3 formats) : envoie `crans × pas` à chaque mouvement (idéal pour `/eos/wheel/...`) ou, avec *Accumuler*, une valeur qui monte et descend entre Min et Max.

### Messages non affectés

Tout message MIDI qui ne correspond à aucun contrôle apparaît sous le schéma. Tu peux l'**affecter au contrôle sélectionné** ou **créer un contrôle supplémentaire**. C'est utile si un bouton du schéma ne correspond pas exactement à l'appareil.

## Retour LED

L'appli peut allumer les LED des boutons et des pads. Ça se règle dans la section **Retour LED** de chaque contrôle :

- **Rien** : le contrôleur gère ses LED seul (comportement d'origine).
- **L'état local** : la LED suit la bascule (allumée / éteinte à chaque appui) ou reste allumée tant que tu appuies.
- **Un message OSC reçu** : la LED suit ce que renvoie le logiciel piloté.
  1. Règle **Écoute retours** (en haut, 8001 par défaut).
  2. Côté Eos (Shell > Settings > Network) : active *UDP Strings & OSC*, mets *OSC UDP TX IP* = IP de cet ordinateur et *OSC UDP TX port* = 8001.
  3. Les messages reçus s'affichent en bleu (**← …**) dans le journal OSC. Sélectionne un contrôle, puis clique une ligne pour en faire son retour LED.
  4. La LED s'allume si le 1ᵉʳ argument est **> seuil** (ou **= valeur**). `*` sert de joker, ex. `/eos/out/sub/*`.

**Valeurs allumée / éteinte** : M-VAVE ne documente pas ce que ses contrôleurs attendent. Par défaut, l'appli renvoie le même message que celui appris, avec 127 pour allumer et 0 pour éteindre. Utilise **Allumer (test)** et **Éteindre (test)** pour trouver ce qui marche. Sur les pads RGB, la valeur choisit souvent la couleur. Si le contrôleur attend un autre message, coche **Message LED différent du message appris**.

La **Sortie LED** (barre du contrôleur) est trouvée automatiquement d'après le nom du port d'entrée, ou se choisit à la main. À chaque reconnexion, l'appli renvoie l'état de toutes les LED.

L'Eos n'envoie un retour que lorsqu'une valeur change vraiment. Un VPN actif est une cause classique de « l'envoi marche, mais rien ne revient ».

## Bon à savoir

- **Windows** : un port MIDI ne peut être ouvert que par une seule appli à la fois. Ferme ton DAW ou tout autre logiciel qui utilise le contrôleur.
- **Mac** : au premier envoi, macOS peut demander l'autorisation d'accès au **réseau local** : accepte-la, sinon aucun OSC ne part.
- Le schéma est indicatif : les noms (M, S, R, F1…) servent de repères, c'est le MIDI learn qui fait foi.
- Configuration enregistrée dans :
  - Windows : `%APPDATA%\MWavesMidiOSC\config.json`
  - Mac : `~/Library/Application Support/MWavesMidiOSC/config.json`

## Options

```
python mwaves_midi_osc.py [--http-port 8765] [--lan] [--no-browser] [--config fichier.json] [--demo]
```
- `--lan` : page accessible depuis un autre appareil du réseau (tablette, téléphone).
- `--demo` : ports MIDI fictifs et simulateur, pour essayer sans matériel.

## Exécutable autonome (facultatif)

Après un premier lancement, `build/Construire_exe_Windows.bat` ou `build/Construire_app_Mac.command` produit un exécutable unique dans `dist/`. Il se lance sur une autre machine sans installer Python. Chaque système doit être construit sur lui-même : l'exe Windows sur un PC, l'app Mac sur un Mac.

## Licence

MIT — voir [LICENSE](LICENSE).
