# WaterScope : wiki du projet

WaterScope mesure la surface d'eau des lacs avec le satellite Sentinel-2, enregistre les mesures dans Elasticsearch et les analyse avec une API.

Projet réalisé en Bachelor 3 à l'IPSA.

## Sommaire

1. [Principe](#1-principe)
2. [Lancer le projet](#2-lancer-le-projet)
3. [Utiliser l'application](#3-utiliser-lapplication)
4. [Organisation des fichiers](#4-organisation-des-fichiers)
5. [De l'image satellite aux hectares](#5-de-limage-satellite-aux-hectares)
6. [Données enregistrées](#6-données-enregistrées)
7. [L'API](#7-lapi)
8. [Kibana](#8-kibana)
9. [Les tests](#9-les-tests)
10. [Limites connues](#10-limites-connues)
11. [Problèmes fréquents](#11-problèmes-fréquents)
12. [Glossaire](#12-glossaire)

## 1. Principe

On ne télécharge aucune image satellite. On envoie le calcul à Sentinel Hub, qui renvoie seulement des statistiques. On les convertit en hectares et on les enregistre.

```mermaid
flowchart LR
    U[Navigateur] --> W[webapp<br>Streamlit :8501]
    W -->|contour + dates| S[Sentinel Hub]
    S -->|statistiques| W
    W -->|enregistre les mesures| E[(Elasticsearch<br>:9200)]
    W -->|demande la série sur 5 ans| A[api<br>FastAPI :8000]
    A -->|lit les mesures| E
    K[Kibana :5601] --> E
```

| Service | Rôle | Adresse |
|---|---|---|
| `webapp` | Interroge le satellite, affiche les résultats | http://localhost:8501 |
| `api` | Répond aux questions d'analyse | http://localhost:8000/docs |
| `elasticsearch` | Stocke les mesures | http://localhost:9200 |
| `kibana` | Explore les données en graphiques | http://localhost:5601 |

L'API ne contacte jamais le satellite : elle lit uniquement Elasticsearch.

## 2. Lancer le projet

**Il faut :**

- Docker, démarré ;
- un terminal Bash (Linux, macOS, ou Git Bash / WSL sous Windows) ;
- un identifiant et un secret client OAuth du [Copernicus Data Space](https://dataspace.copernicus.eu/).

**Étape 1 : renseigner les identifiants**

```bash
cp .env.example .env
```

Puis remplacer les deux valeurs dans `.env` :

```
SENTINEL_CLIENT_ID=votre_identifiant
SENTINEL_CLIENT_SECRET=votre_secret
```

Le fichier `.env` est dans le `.gitignore` : il ne doit jamais être publié.

**Étape 2 : tout démarrer**

```bash
bash setup_environment.sh
```

Le script vérifie Docker et `.env`, reconstruit les images, démarre les quatre services et attend qu'Elasticsearch réponde.

**Commandes utiles**

| Commande | Effet |
|---|---|
| `docker compose ps` | Voir l'état des services |
| `docker compose logs webapp` | Lire les messages d'un service |
| `docker compose up -d --build` | Relancer après une modification du code |
| `docker compose down` | Tout arrêter, en gardant les mesures |

`docker compose down -v` supprime aussi le volume, donc **toutes les mesures enregistrées**.

## 3. Utiliser l'application

1. Ouvrir http://localhost:8501.
2. Donner un nom au lac.
3. Dessiner son contour sur [geojson.io](https://geojson.io) et coller le texte obtenu.
4. Choisir la période. La date de fin proposée est le 01/11/2025 : la changer pour obtenir des mesures récentes.
5. Cliquer sur « Interroger le satellite et enregistrer ».

Exemple de contour (rectangle autour du lac de Créteil) :

```json
{"type":"Polygon","coordinates":[[[2.448,48.772],[2.458,48.772],[2.458,48.781],[2.448,48.781],[2.448,48.772]]]}
```

La page affiche ensuite, pour le lac choisi et sur les 5 dernières années :

- la surface moyenne, la dernière mesure et le nombre de mesures en alerte ;
- le graphique de la surface d'eau ;
- le tableau des mesures.

Une mesure est « trop basse » (rouge) ou « trop haute » (bleu) si elle s'écarte de la moyenne de plus que le seuil choisi, 30 % par défaut.

## 4. Organisation des fichiers

| Fichier | Contenu |
|---|---|
| `setup_environment.sh` | Lance tout le projet |
| `docker-compose.yml` | Décrit les quatre services |
| `.env.example` | Modèle du fichier d'identifiants |
| `webapp/app.py` | L'interface : formulaire, graphique, tableau |
| `webapp/core.py` | Le satellite et les calculs |
| `webapp/test_app.py` | Les tests de `core.py` |
| `api/main_api.py` | Les routes des questions 1 à 5 |
| `api/test_main_api.py` | Les tests de l'API |
| `*/Dockerfile` | La recette de l'image du service |
| `*/requirements.txt` | Les bibliothèques Python du service |

## 5. De l'image satellite aux hectares

Tout se passe dans `webapp/core.py`.

**1. Lire le contour.** `read_polygon` vérifie que le texte collé contient un polygone. `area_ha` calcule sa surface en hectares.

**2. Obtenir un jeton.** `get_token` échange les identifiants contre un jeton d'accès (OAuth2). Il est valable 30 minutes ; on le garde en mémoire 15 minutes pour ne pas en redemander un à chaque requête.

**3. Reconnaître l'eau.** L'evalscript est exécuté par Sentinel Hub sur chaque pixel :

```
NDWI = (B03 - B08) / (B03 + B08)
```

B03 est le vert, B08 le proche infrarouge. L'eau absorbe l'infrarouge, donc son NDWI est élevé. Un pixel est compté comme eau si son NDWI dépasse 0,2.

La bande SCL sert à écarter les nuages, leurs ombres et la neige : on garde seulement les classes 4 (végétation), 5 (sol nu), 6 (eau) et 7 (non classé).

**4. Demander les statistiques.** `fetch_statistics` envoie le contour, la période, un maximum de 20 % de nuages par image et un regroupement par semaine (`P1W`).

**5. Convertir.** `parse` calcule, pour chaque semaine :

```
surface d'eau = (part d'eau visible / part visible) × surface du polygone
```

Exemple : 48 % d'eau visible et 80 % du lac visible donnent 0,48 / 0,80 = 60 % d'eau. Pour un polygone de 1 000 ha, la surface d'eau est de 600 ha.

Si moins de la moitié du lac est visible, la semaine est ignorée.

## 6. Données enregistrées

Les mesures sont dans l'index Elasticsearch `waterbody_stats`.

| Champ | Type | Contenu |
|---|---|---|
| `waterbody_id` | `keyword` | Identifiant du lac, ex. `lac_de_créteil` |
| `name` | `text` | Nom saisi |
| `timestamp` | `date` | Premier jour de la semaine mesurée |
| `surface_area_hectares` | `float` | Surface d'eau |
| `geometry` | `geo_shape` | Contour du lac |

L'identifiant du lac est son nom en minuscules, avec `_` à la place des espaces. Celui de chaque document est `identifiant du lac + date` : interroger deux fois le même lac remplace les mesures au lieu de les dupliquer.

## 7. L'API

La page http://localhost:8000/docs permet d'essayer chaque route.

| Question | Route | Paramètres (valeur par défaut) |
|---|---|---|
| 1. Évolution de la surface | `GET /api/waterbodies/{id}/surface-area` | `start` (`now-5y`), `end` (`now`) |
| 2. Comparaison au même mois sur 10 ans | `GET /api/waterbodies/{id}/comparison-status` | aucun |
| 3. Risque de sécheresse | `GET /api/analytics/drought-risk` | `seuil` (40 %), `mois` (12) |
| 4. Changement rapide | `GET /api/analytics/rapid-change` | `seuil` (25 %), `jours` (30) |
| 5. Cycle saisonnier | `GET /api/waterbodies/{id}/seasonal` | `annees` (5) |

**Comment chaque réponse est calculée**

- **Question 1 :** les mesures du lac entre les deux dates, triées.
- **Question 2 :** la dernière mesure, comparée à la moyenne du même mois les années précédentes.
- **Question 3 :** pour chaque lac, la première et la dernière mesure de la période. Le lac est signalé si la baisse atteint le seuil.
- **Question 4 :** chaque mesure est comparée à la suivante. Une alerte est levée si le changement dépasse le seuil et si les deux mesures sont assez proches.
- **Question 5 :** la moyenne des mesures de chaque mois de l'année.

**Exemple**

```
http://localhost:8000/api/waterbodies/lac_de_créteil/surface-area?start=2025-09-01&end=2025-09-30
```

```json
{
  "waterbody_id": "lac_de_créteil",
  "series": [
    {"timestamp": "2025-09-18", "surface_area_hectares": 19.35},
    {"timestamp": "2025-09-25", "surface_area_hectares": 23.52}
  ]
}
```

**Erreurs**

| Code | Signification |
|---|---|
| 400 | Date mal écrite (format attendu : `AAAA-MM-JJ`) |
| 404 | Aucune mesure pour ce lac ou cette période |

## 8. Kibana

1. Ouvrir http://localhost:5601.
2. Dans **Stack Management > Data Views**, créer une vue sur `waterbody_stats`, avec `timestamp` comme champ de date.
3. Dans **Discover**, élargir la période (en haut à droite) pour voir les mesures.
4. Dans **Visualize Library**, créer une courbe avec `timestamp` en abscisse et la moyenne de `surface_area_hectares` en ordonnée.

## 9. Les tests

Une fois le projet lancé :

```bash
docker compose exec api pytest
docker compose exec webapp pytest
```

- **API (9 tests) :** les cinq questions, le lac inconnu, la date invalide et les mesures à 0 ha. Elasticsearch est remplacé par une fausse fonction, donc aucune vraie donnée n'est utilisée.
- **Webapp (5 tests) :** la lecture du contour, le calcul de surface, la conversion en hectares, les statuts et la réutilisation du jeton.

L'interface (`app.py`) n'a pas de test automatique.

## 10. Limites connues

- **Mesures erronées :** certaines tombent presque à 0 ha sans raison réelle, surtout sur les petits lacs. Il faut regarder la tendance plutôt qu'un point isolé.
- **Fausses alertes :** la question 4 signale aussi ces erreurs de mesure.
- **Question 3 :** le calcul est fait en Python à partir de deux mesures seulement. Un lac sans mesure sur la période n'apparaît pas dans la liste.
- **Liste des lacs :** la webapp lit au maximum 1 000 mesures, les plus anciennes d'abord, pour remplir la liste déroulante. Avec beaucoup de lacs, un lac ajouté sur une période récente peut manquer.
- **Libellés :** l'interface parle de « mois », mais les mesures sont hebdomadaires.
- **Sécurité :** Elasticsearch n'a pas de mot de passe. Le projet est prévu pour un usage local uniquement.

## 11. Problèmes fréquents

| Problème | Solution |
|---|---|
| `failed to connect to the docker API` | Démarrer Docker Desktop |
| Une modification du code n'apparaît pas | Relancer avec `docker compose up -d --build` |
| Le port 8000 est refusé sous Windows | Il est peut-être réservé par le système : redémarrer le PC, ou remplacer `"8000:8000"` par `"8090:8000"` dans `docker-compose.yml` |
| « Sentinel Hub n'a pas répondu correctement » | Vérifier les identifiants dans `.env` et la connexion Internet |
| « L'API n'a pas renvoyé de mesures » | Le lac n'a pas de mesure sur les 5 dernières années : interroger le satellite sur une période plus récente |
| La liste de sécheresse est vide | Vérifier que des mesures existent sur les 12 derniers mois |

## 12. Glossaire

- **Conteneur :** un programme isolé, livré avec tout ce qu'il lui faut pour tourner.
- **Evalscript :** petit programme JavaScript que Sentinel Hub applique à chaque pixel.
- **GeoJSON :** format texte qui décrit une forme géographique.
- **Index :** l'équivalent d'une table dans Elasticsearch.
- **Jeton :** laissez-passer temporaire pour utiliser une API.
- **NDWI :** indice qui permet de repérer l'eau sur une image satellite.
- **Route :** une adresse de l'API, liée à une fonction Python.
- **SCL :** classification de chaque pixel (eau, nuage, végétation…) fournie avec les images Sentinel-2.
- **Volume :** espace où Docker garde les données, même si le conteneur est supprimé.
