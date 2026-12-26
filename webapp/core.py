import json
import math
import os
import time

import requests

auth_url = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
stats_url = "https://sh.dataspace.copernicus.eu/api/v1/statistics"

# Bande 1 (B0) = eau visible, bande 2 (B1) = pixel visible (sans nuage).
# dataMask = 0 hors du polygone : seuls les pixels du lac comptent.
evalscript = """
//VERSION=3
function setup() {
    return {
        input: ["B03", "B08", "SCL", "dataMask"],
        output: [{ id: "water", bands: 2 }, { id: "dataMask", bands: 1 }]
    };
}
function evaluatePixel(sample) {
    let ndwi = (sample.B03 - sample.B08) / (sample.B03 + sample.B08);
    let validPixel = [4, 5, 6, 7].includes(sample.SCL);
    return { water: [validPixel && ndwi > 0.2 ? 1 : 0, validPixel ? 1 : 0], dataMask: [sample.dataMask] };
}
"""


def read_polygon(text):
    """GeoJSON collé (Polygon, Feature ou FeatureCollection de geojson.io) -> géométrie Polygon."""
    try:
        geometry = json.loads(text)
        if geometry["type"] == "FeatureCollection":
            geometry = geometry["features"][0]
        if geometry["type"] == "Feature":
            geometry = geometry["geometry"]
        if geometry["type"] == "Polygon" and len(geometry["coordinates"][0]) >= 4:
            return geometry
    except (ValueError, KeyError, IndexError, TypeError):
        pass
    raise ValueError("GeoJSON invalide : il faut un seul Polygon")


def area_ha(ring):
    """Surface d'un polygone [[lon, lat], ...] sur la Terre (sphère), en hectares."""
    total = 0
    for (lon1, lat1), (lon2, lat2) in zip(ring, ring[1:]):
        total += math.radians(lon2 - lon1) * (2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2)))
    return abs(total) * 6371008.8 ** 2 / 2 / 10000


token = None
token_expire_a = 0  # heure (en secondes) à laquelle on doit redemander un jeton


def get_token():
    """Renvoie le jeton gardé en mémoire, et n'en redemande un que toutes les 15 minutes."""
    global token, token_expire_a
    if time.time() < token_expire_a:
        return token
    auth_data = {
        "client_id": os.getenv("SENTINEL_CLIENT_ID"),
        "client_secret": os.getenv("SENTINEL_CLIENT_SECRET"),
        "grant_type": "client_credentials"
    }
    token = requests.post(auth_url, data=auth_data).json()["access_token"]
    token_expire_a = time.time() + 15 * 60
    return token


def fetch_statistics(geometry, start, end):
    token = get_token()

    ring = geometry["coordinates"][0]
    lons, lats = [p[0] for p in ring], [p[1] for p in ring]
    size = max(max(lons) - min(lons), max(lats) - min(lats))
    resolution = max(0.0001, size / 2000)  # 10 m, sauf grand lac (l'API limite à 2500 pixels)
    payload = {
        "input": {
            "bounds": {"geometry": geometry},
            "data": [{"type": "sentinel-2-l2a", "dataFilter": {"maxCloudCoverage": 20}}]
        },
        "aggregation": {
            "timeRange": {"from": f"{start}T00:00:00Z", "to": f"{end}T00:00:00Z"},
            "aggregationInterval": {"of": "P1W"},
            "evalscript": evalscript,
            "resx": resolution,
            "resy": resolution
        }
    }
    headers = {"Authorization": f"Bearer {token}"}
    response = requests.post(stats_url, headers=headers, json=payload)
    response.raise_for_status()
    return response.json()


def parse(results, area_ha):
    rows = []
    for item in results["data"]:
        water, clear = item["outputs"]["water"]["bands"]["B0"]["stats"], item["outputs"]["water"]["bands"]["B1"]["stats"]
        if clear["mean"] >= 0.5:  # au moins 50 % du lac visible (sans nuage)
            rows.append({"timestamp": item["interval"]["from"][:10],
                         "surface_area_hectares": round(water["mean"] / clear["mean"] * area_ha, 2)})
    return rows


def status(value, values, seuil):
    """« trop bas » / « trop haut » si la valeur s'écarte de plus de seuil % de la moyenne du lac."""
    mean = sum(values) / len(values)
    if value < mean * (1 - seuil / 100):
        return "trop bas"
    if value > mean * (1 + seuil / 100):
        return "trop haut"
    return "normal"
