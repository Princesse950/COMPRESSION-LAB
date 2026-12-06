# CompressLab

Interface graphique pour comparer **9 techniques de compression** :
Zstandard · zlib · lzip · AVIF · DjVu · WMA · DTS · E-AC-3 · VP8.

## Lancement
- **Windows** : double-clic sur `lancer.bat`
- **Linux / macOS** : `./lancer.sh`
- ou manuellement : `pip install -r requirements.txt` puis `python app.py`

Python 3.9+ avec Tkinter est requis (Linux : `sudo apt install python3-tk`).

## Utilisation
0. Pas de fichier sous la main ? Le bouton **Exemples** génère une image, un son, une vidéo ou un texte de test.
   Chaque technique ne s'applique qu'à certains types de fichiers : une technique grisée affiche le type attendu
   (→ image / audio / vidéo) et un clic dessus explique pourquoi.
1. **Choisir un fichier** (audio, vidéo, image ou n'importe quel fichier).
2. Sélectionner une technique (les techniques incompatibles sont grisées).
3. **Compresser**, puis **Décompresser** : l'original et le résultat s'affichent côte à côte
   Les cartes de taille affichent la taille originale, compressée et **après décompression**.
   Pour un audio ou une vidéo, un **lecteur intégré** (▶ / pause, barre de progression cliquable) permet
   d'écouter / regarder l'original et le résultat décompressé, pour comparer la qualité à l'oreille et à l'œil.
4. **Enregistrer .bin** écrit le fichier compressé (avec en-tête) ; **Ouvrir un .bin** le recharge.

## Curseur de qualité
Sous la liste des techniques, le curseur règle la compression des techniques **avec perte** :
AVIF (qualité), DjVu (tranches), WMA / DTS / E-AC-3 (débit en kbit/s), VP8 (CRF).
Baissez-le pour obtenir un fichier plus petit mais dégradé : la perte devient visible / audible
et les mesures (MSE, MAE, PSNR, SSIM) se dégradent en conséquence. Le DTS ne descend pas sous 320 kbit/s
(limite de l'encodeur). Pour Zstandard, zlib et lzip (sans perte), le curseur est désactivé.

## Techniques et métriques
| Technique | Fichiers acceptés | Type | Métriques |
|---|---|---|---|
| Zstandard, zlib, lzip | tous | sans perte | taille, temps, intégrité SHA-256 (+ métriques parfaites) |
| AVIF, DjVu | images | avec perte | SSIM, MSE, MAE, PSNR |
| WMA, DTS, E-AC-3 | audio | avec perte | MSE, MAE, PSNR (échelle 16 bits, retard d'encodeur compensé) |
| VP8 (WebM) | vidéo | avec perte | SSIM, MSE, PSNR |

Taille, ratio, temps de compression et de décompression sont affichés pour tous les types.

## Dépendances externes
- **FFmpeg** (WMA, DTS, E-AC-3, VP8) : trouvé dans le PATH, sinon fourni par `imageio-ffmpeg`.
- **DjVuLibre** (`c44`, `ddjvu`) pour DjVu : https://djvu.sourceforge.net
  (Linux `sudo apt install djvulibre-bin`, macOS `brew install djvulibre`).
- Zstandard : paquet `zstandard` (ou commande `zstd`).

## Remarques
- lzip est écrit au format `.lz` standard (en-tête LZIP, LZMA, CRC32) sans binaire externe.
- Le résultat vidéo décompressé est un `.mkv` (FFV1, sans perte supplémentaire), l'audio un `.wav`,
  l'image un `.png`.
- Test du moteur sans interface : `python selftest.py`.

## Lecteur intégré
- Aucune bibliothèque en plus : le décodage passe par FFmpeg, donc tous les formats se lisent
  (y compris le résultat WMA / DTS / E-AC-3 / VP8 décompressé).
- Son : Windows (winsound) et macOS (afplay) fonctionnent directement ; sous Linux il faut `paplay`, `aplay` ou `ffplay`.
- Les 20 premières minutes du son sont chargées en mémoire ; la lecture d'un des deux panneaux met l'autre en pause.
# COMPRESSION LAB

Logiciel de compression et de décompression multimédia.

## Code source

Les fichiers Python de l'application sont disponibles dans ce dépôt.

## Documentation PDF

[Consulter le rapport complet au format PDF](testcompression.pdf)

## Installation

Installer les dépendances :

pip install -r requirements.txt

## Lancement

python app.py
