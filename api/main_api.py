import os
from datetime import date

from elasticsearch import BadRequestError, Elasticsearch
from fastapi import FastAPI, HTTPException

app = FastAPI(title="WaterScope API")
es = Elasticsearch(os.getenv("ES_HOST", "http://localhost:9200"))
index = "waterbody_stats"


def series(waterbody_id, start="2015-01-01", end="now"):
    query = {"bool": {"must": [
        {"term": {"waterbody_id": waterbody_id}},
        {"range": {"timestamp": {"gte": start, "lte": end}}}
    ]}}
    try:
        hits = es.search(index=index, query=query, sort=[{"timestamp": "asc"}], size=1000,
                         source=["timestamp", "surface_area_hectares"])["hits"]["hits"]
    except BadRequestError:  # Elasticsearch refuse la requête : ici, une date qu'il ne sait pas lire
        raise HTTPException(400, f"Date invalide : {start} ou {end} (format attendu AAAA-MM-JJ)")
    if not hits:
        raise HTTPException(404, f"Aucune donnée pour {waterbody_id}")
    return [hit["_source"] for hit in hits]


# Question 1 (US3.1) : évolution de la surface d'un lac
@app.get("/api/waterbodies/{waterbody_id}/surface-area")
def surface_area(waterbody_id: str, start: str = "now-5y", end: str = "now"):
    return {"waterbody_id": waterbody_id, "series": series(waterbody_id, start, end)}

# Question 2 : surface actuelle comparée à la moyenne des 10 dernières années, pour le même mois
@app.get("/api/waterbodies/{waterbody_id}/comparison-status")
def comparison_status(waterbody_id: str):
    mesures = series(waterbody_id, "now-10y", "now")
    actuelle = mesures[-1]  # la mesure la plus récente
    annee, mois = actuelle["timestamp"][:4], actuelle["timestamp"][5:7]  # "2025-03-08" -> "2025", "03"
    # Le même mois, les années précédentes
    historique = [m["surface_area_hectares"] for m in mesures
                  if m["timestamp"][5:7] == mois and m["timestamp"][:4] < annee]
    if not historique:
        raise HTTPException(404, f"Pas de mesure des années précédentes pour le mois {mois}")
    moyenne = sum(historique) / len(historique)
    ecart = (actuelle["surface_area_hectares"] - moyenne) / moyenne * 100
    return {
        "waterbody_id": waterbody_id,
        "date": actuelle["timestamp"],
        "surface_actuelle_ha": actuelle["surface_area_hectares"],
        "moyenne_10_ans_ha": round(moyenne, 2),
        "nombre_mesures_historiques": len(historique),
        "ecart_pourcent": round(ecart, 1),
    }

def lacs():
    """Identifiants de tous les lacs enregistrés (agrégation terms d'Elasticsearch)."""
    reponse = es.search(index=index, size=0, aggs={"lacs": {"terms": {"field": "waterbody_id", "size": 1000}}})
    return [lac["key"] for lac in reponse["aggregations"]["lacs"]["buckets"]]


def variation(avant, apres):
    """Variation en % entre deux mesures."""
    return (apres["surface_area_hectares"] - avant["surface_area_hectares"]) / avant["surface_area_hectares"] * 100


# Question 3 (US3.2) : lacs dont la surface a baissé de plus de `seuil` % sur les `mois` derniers mois
@app.get("/api/analytics/drought-risk")
def drought_risk(seuil: float = 40, mois: int = 12):
    resultats = []
    for lac in lacs():
        try:
            mesures = series(lac, f"now-{mois}M", "now")
        except HTTPException:  # pas de mesure sur la période : on passe au lac suivant
            continue
        if mesures[0]["surface_area_hectares"] == 0:  # pas de pourcentage possible à partir de 0 ha
            continue
        baisse = variation(mesures[0], mesures[-1])  # première mesure de la période -> dernière
        if baisse <= -seuil:
            resultats.append({"waterbody_id": lac, "du": mesures[0]["timestamp"], "au": mesures[-1]["timestamp"],
                              "variation_pourcent": round(baisse, 1)})
    return {"seuil_pourcent": seuil, "mois": mois, "lacs_a_risque": resultats}


# Question 4 : alerte si la surface d'un lac change de plus de `seuil` % en moins de `jours` jours
@app.get("/api/analytics/rapid-change")
def rapid_change(seuil: float = 25, jours: int = 30):
    alertes = []
    for lac in lacs():
        mesures = series(lac)
        for avant, apres in zip(mesures, mesures[1:]):  # chaque mesure avec la suivante
            if avant["surface_area_hectares"] == 0:  # pas de pourcentage possible à partir de 0 ha
                continue
            ecart_jours = (date.fromisoformat(apres["timestamp"][:10]) - date.fromisoformat(avant["timestamp"][:10])).days
            changement = variation(avant, apres)
            if ecart_jours <= jours and abs(changement) > seuil:
                alertes.append({"waterbody_id": lac, "du": avant["timestamp"], "au": apres["timestamp"],
                                "variation_pourcent": round(changement, 1)})
    return {"seuil_pourcent": seuil, "jours": jours, "alertes": alertes}


# Question 5 : cycle annuel d'un lac = surface moyenne de chaque mois sur les `annees` dernières années
@app.get("/api/waterbodies/{waterbody_id}/seasonal")
def seasonal(waterbody_id: str, annees: int = 5):
    par_mois = {}  # "01" -> [surfaces de janvier], "02" -> [surfaces de février], ...
    for m in series(waterbody_id, f"now-{annees}y", "now"):
        par_mois.setdefault(m["timestamp"][5:7], []).append(m["surface_area_hectares"])
    moyennes = [{"mois": mois, "surface_moyenne_ha": round(sum(s) / len(s), 2), "nombre_mesures": len(s)}
                for mois, s in sorted(par_mois.items())]
    return {"waterbody_id": waterbody_id, "annees": annees, "moyennes_mensuelles": moyennes}