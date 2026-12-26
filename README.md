# WaterScope

WaterScope mesure la surface d'eau des lacs avec le satellite Sentinel-2, enregistre les mesures dans Elasticsearch et les analyse avec une API.

Projet réalisé en Bachelor 3 à l'IPSA.

**Documentation complète : [wiki du projet](https://github.com/DANUTSHELL/Waterscope/wiki)**

## Lancer le projet

Il faut Docker, un terminal Bash et des identifiants OAuth du [Copernicus Data Space](https://dataspace.copernicus.eu/).

1. Créer le fichier d'identifiants, puis y remplacer les deux valeurs :

   ```bash
   cp .env.example .env
   ```

2. Tout démarrer :

   ```bash
   bash setup_environment.sh
   ```

| Service | Adresse |
|---|---|
| Application (Streamlit) | http://localhost:8501 |
| API (FastAPI) | http://localhost:8000/docs |
| Kibana | http://localhost:5601 |
| Elasticsearch | http://localhost:9200 |

Pour tout arrêter en gardant les mesures : `docker compose down`.

## Utiliser l'application

1. Dessiner le contour d'un lac sur [geojson.io](https://geojson.io).
2. Coller le texte obtenu dans l'application, avec un nom et une période.
3. Lire le graphique de la surface d'eau et les alertes.

## Lancer les tests

Une fois le projet démarré :

```bash
docker compose exec api pytest
docker compose exec webapp pytest
```
