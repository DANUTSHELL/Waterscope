import os

import altair as alt
import pandas as pd
import requests
import streamlit as st
from elasticsearch import Elasticsearch

from core import area_ha, fetch_statistics, parse, read_polygon, status


st.set_page_config(page_title="WaterScope", layout="wide")
es = Elasticsearch(os.getenv("ES_HOST", "http://localhost:9200"))
index = "waterbody_stats"

st.title("WaterScope", anchor= False)
st.caption("Surface d'eau des lacs mesurée par le satellite Sentinel-2. Graphiques avancés dans [Kibana](http://localhost:5601).")

# --- Ajouter un lac -------------------------------------------------------
with st.form("add_lake", border=True):
    st.subheader("Ajouter ou mettre à jour un lac")
    name = st.text_input("Nom du lac", placeholder="ex. Lac de Créteil")
    geojson = st.text_area("Contour du lac en GeoJSON",
                           help="Dessine le contour sur geojson.io, puis colle le texte affiché à droite.")
    left, right = st.columns(2)
    start = left.date_input("Du", value=pd.Timestamp("2015-01-01"), format="DD/MM/YYYY")
    end = right.date_input("Au", value=pd.Timestamp("2025-11-01"), format="DD/MM/YYYY")
    submitted = st.form_submit_button("Interroger le satellite et enregistrer")

if submitted:
    try:
        if not name:
            raise ValueError("Donne un nom au lac")
        geometry = read_polygon(geojson)
        with st.spinner("Le satellite calcule la surface d'eau..."):
            rows = parse(fetch_statistics(geometry, start, end), area_ha(geometry["coordinates"][0]))
    except ValueError as e:
        st.error(str(e))
    except (requests.RequestException, KeyError) as e:
        st.error(f"Sentinel Hub n'a pas répondu correctement (identifiants ou réseau) : {e}")
    else:
        if not es.indices.exists(index=index):
            es.indices.create(index=index, mappings={"properties": {
                "waterbody_id": {"type": "keyword"},
                "name": {"type": "text"},
                "timestamp": {"type": "date"},
                "surface_area_hectares": {"type": "float"},
                "geometry": {"type": "geo_shape"}
            }})
        waterbody_id = name.lower().replace(" ", "_")
        for row in rows:
            doc = {"waterbody_id": waterbody_id, "name": name, "geometry": geometry, **row}
            es.index(index=index, id=waterbody_id + "_" + row["timestamp"], document=doc)
        es.indices.refresh(index=index)  # rend les données visibles tout de suite
        st.success(f"{len(rows)} mois enregistrés pour {name}.")

# --- Afficher les données -------------------------------------------------
st.subheader("Évolution de la surface d'eau")
docs = []
if es.indices.exists(index=index):
    hits = es.search(index=index, size=1000, source_excludes=["geometry"],
                     sort=[{"timestamp": "asc"}])["hits"]["hits"]
    docs = [hit["_source"] for hit in hits]
if not docs:
    st.info("Aucune donnée pour l'instant : ajoute un lac ci-dessus.")
    st.stop()

df = pd.DataFrame(docs)
left, right = st.columns(2)
lac = left.selectbox("Lac", sorted(df["name"].unique()))
seuil = right.slider("Alerte si l'écart à la moyenne dépasse (%)", 0, 100, 30)

# Question 1 (US4.1) : les mesures des 5 dernières années viennent de l'API
waterbody_id = lac.lower().replace(" ", "_")
api = os.getenv("API_HOST", "http://localhost:8000")
reponse = requests.get(f"{api}/api/waterbodies/{waterbody_id}/surface-area")
if reponse.status_code != 200:
    st.error("L'API n'a pas renvoyé de mesures pour ce lac sur les 5 dernières années.")
    st.stop()
df = pd.DataFrame(reponse.json()["series"])
df["timestamp"] = pd.to_datetime(df["timestamp"])
values = list(df["surface_area_hectares"])
df["statut"] = [status(v, values, seuil) for v in values]

a, b, c = st.columns(3)
a.metric("Surface moyenne", f"{sum(values) / len(values):.1f} ha", border=True)
b.metric("Dernière mesure", f"{values[-1]:.1f} ha", border=True)
c.metric("Mois en alerte", int((df["statut"] != "normal").sum()), border=True)

colors = alt.Scale(domain=["normal", "trop bas", "trop haut"], range=["#12c202", "#c62828", "#1565c0"])
base = alt.Chart(df).encode(
    x=alt.X("timestamp:T", title="Mois"),
    y=alt.Y("surface_area_hectares:Q", title="Surface d'eau (ha)")
)
line = base.mark_line(color="#4a90c2")
points = base.mark_circle(size=100, opacity=1).encode(
    color=alt.Color("statut:N", scale=colors, title="Statut"),
    tooltip=[alt.Tooltip("timestamp:T", title="Mois", format="%B %Y"),
             alt.Tooltip("surface_area_hectares:Q", title="Surface (ha)"), "statut"]
)
st.altair_chart(line + points, alt=f"Surface d'eau de {lac} au fil des mois")


def color_row(row):
    background = {"trop bas": "#f8d0d0", "trop haut": "#cfe3f7"}.get(row["statut"])
    return [f"background-color: {background}; color: #1a1a1a" if background else ""] * len(row)


st.dataframe(
    df[["timestamp", "surface_area_hectares", "statut"]].style.apply(color_row, axis=1),
    hide_index=True,
    column_config={
        "timestamp": st.column_config.DateColumn("Mois", format="MMMM YYYY"),
        "surface_area_hectares": st.column_config.NumberColumn("Surface d'eau (ha)", format="%.1f"),
        "statut": "Statut",
    },
    alt=f"Mesures mensuelles de {lac}, alertes en rouge et en bleu",
)
