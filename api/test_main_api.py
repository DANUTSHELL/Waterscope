# Tests de la question 1 (US3.1, tâche T3.1.4).
# Elasticsearch est remplacé par une fausse fonction : les tests tournent sans base de données.
from elasticsearch import BadRequestError
from fastapi.testclient import TestClient

import main_api

client = TestClient(main_api.app)

# Deux mesures au format renvoyé par es.search
DEUX_MESURES = {"hits": {"hits": [
    {"_source": {"timestamp": "2025-01-01", "surface_area_hectares": 23.1}},
    {"_source": {"timestamp": "2025-02-01", "surface_area_hectares": 14.9}},
]}}
AUCUNE_MESURE = {"hits": {"hits": []}}


def test_renvoie_la_serie_du_lac(monkeypatch):
    monkeypatch.setattr(main_api.es, "search", lambda **kwargs: DEUX_MESURES)

    reponse = client.get("/api/waterbodies/lac_de_creteil/surface-area")

    assert reponse.status_code == 200
    assert reponse.json() == {
        "waterbody_id": "lac_de_creteil",
        "series": [
            {"timestamp": "2025-01-01", "surface_area_hectares": 23.1},
            {"timestamp": "2025-02-01", "surface_area_hectares": 14.9},
        ],
    }


def test_lac_inconnu_renvoie_404(monkeypatch):
    monkeypatch.setattr(main_api.es, "search", lambda **kwargs: AUCUNE_MESURE)

    reponse = client.get("/api/waterbodies/inconnu/surface-area")

    assert reponse.status_code == 404


def test_date_invalide_renvoie_400(monkeypatch):
    def faux_search(**kwargs):  # Elasticsearch refuse une date qu'il ne sait pas lire
        raise BadRequestError("date invalide", meta=None, body=None)

    monkeypatch.setattr(main_api.es, "search", faux_search)

    reponse = client.get("/api/waterbodies/lac_de_creteil/surface-area?start=pas-une-date")

    assert reponse.status_code == 400


def test_requete_envoyee_a_elasticsearch(monkeypatch):
    requetes = []  # on garde ce que l'API envoie à Elasticsearch pour le vérifier

    def faux_search(**kwargs):
        requetes.append(kwargs)
        return DEUX_MESURES

    monkeypatch.setattr(main_api.es, "search", faux_search)

    client.get("/api/waterbodies/lac_de_creteil/surface-area")  # sans dates : 5 dernières années
    client.get("/api/waterbodies/lac_de_creteil/surface-area?start=2025-01-01&end=2025-03-31")

    defaut, avec_dates = requetes[0]["query"]["bool"]["must"], requetes[1]["query"]["bool"]["must"]
    assert defaut[0] == {"term": {"waterbody_id": "lac_de_creteil"}}
    assert defaut[1] == {"range": {"timestamp": {"gte": "now-5y", "lte": "now"}}}
    assert avec_dates[1] == {"range": {"timestamp": {"gte": "2025-01-01", "lte": "2025-03-31"}}}
    assert requetes[0]["sort"] == [{"timestamp": "asc"}]


# ---- Question 2 : comparaison avec la moyenne des 10 dernières années ----

def mesures(*couples):
    """("2025-03-01", 200) ... -> réponse au format de es.search, triée par date."""
    return {"hits": {"hits": [{"_source": {"timestamp": t, "surface_area_hectares": s}} for t, s in couples]}}


def test_comparaison_avec_le_meme_mois_des_annees_precedentes(monkeypatch):
    historique = mesures(
        ("2024-03-01", 100),  # mars 2024 : compté
        ("2025-03-01", 200),  # mars 2025 : compté
        ("2025-04-01", 999),  # avril : autre mois, ignoré
        ("2026-03-01", 500),  # mars 2026 : année en cours, ignoré
        ("2026-03-08", 165),  # mesure actuelle
    )
    monkeypatch.setattr(main_api.es, "search", lambda **kwargs: historique)

    reponse = client.get("/api/waterbodies/lac_de_creteil/comparison-status")

    assert reponse.status_code == 200
    assert reponse.json() == {
        "waterbody_id": "lac_de_creteil",
        "date": "2026-03-08",
        "surface_actuelle_ha": 165,
        "moyenne_10_ans_ha": 150.0,  # (100 + 200) / 2
        "nombre_mesures_historiques": 2,
        "ecart_pourcent": 10.0,  # (165 - 150) / 150 * 100
    }


def test_comparaison_sans_historique_renvoie_404(monkeypatch):
    seulement_cette_annee = mesures(("2026-03-01", 500), ("2026-03-08", 165))
    monkeypatch.setattr(main_api.es, "search", lambda **kwargs: seulement_cette_annee)

    reponse = client.get("/api/waterbodies/lac_de_creteil/comparison-status")

    assert reponse.status_code == 404


# ---- Questions 3 et 4 : elles parcourent tous les lacs ----

def faux_elasticsearch(donnees):
    """donnees = {"lac": [("2026-01-01", 100), ...]} -> fausse fonction es.search qui répond pour chaque lac."""
    def search(**kwargs):
        if "aggs" in kwargs:  # appel de lacs() : la liste des lacs
            return {"aggregations": {"lacs": {"buckets": [{"key": lac} for lac in donnees]}}}
        lac = kwargs["query"]["bool"]["must"][0]["term"]["waterbody_id"]  # appel de series(lac)
        return mesures(*donnees[lac])
    return search


def test_secheresse_liste_les_lacs_en_forte_baisse(monkeypatch):
    monkeypatch.setattr(main_api.es, "search", faux_elasticsearch({
        "lac_sec": [("2025-12-01", 100), ("2026-06-01", 90), ("2026-12-01", 50)],  # -50 % : à risque
        "lac_stable": [("2025-12-01", 100), ("2026-12-01", 95)],                  # -5 % : normal
        "lac_sans_mesure": [],                                                    # ignoré
        "lac_a_zero": [("2025-12-01", 0), ("2026-12-01", 50)],                    # départ à 0 ha : ignoré
    }))

    reponse = client.get("/api/analytics/drought-risk?seuil=40&mois=12")

    assert reponse.status_code == 200
    assert reponse.json()["lacs_a_risque"] == [
        {"waterbody_id": "lac_sec", "du": "2025-12-01", "au": "2026-12-01", "variation_pourcent": -50.0}
    ]


def test_changement_rapide_seulement_si_les_mesures_sont_proches(monkeypatch):
    monkeypatch.setattr(main_api.es, "search", faux_elasticsearch({
        "lac_a": [("2026-01-01", 100),
                  ("2026-01-08", 60),    # -40 % en 7 jours : alerte
                  ("2026-03-01", 100)],  # +67 % mais en 52 jours : pas d'alerte
        "lac_b": [("2026-01-01", 100), ("2026-01-08", 95)],  # -5 % : pas d'alerte
        "lac_c": [("2026-01-01", 0), ("2026-01-08", 50)],    # départ à 0 ha : pas de % possible, ignoré
    }))

    reponse = client.get("/api/analytics/rapid-change?seuil=25&jours=30")

    assert reponse.status_code == 200
    assert reponse.json()["alertes"] == [
        {"waterbody_id": "lac_a", "du": "2026-01-01", "au": "2026-01-08", "variation_pourcent": -40.0}
    ]


# ---- Question 5 : moyenne de chaque mois ----

def test_cycle_saisonnier(monkeypatch):
    historique = mesures(("2025-01-01", 100), ("2025-07-01", 50), ("2026-01-01", 200))
    monkeypatch.setattr(main_api.es, "search", lambda **kwargs: historique)

    reponse = client.get("/api/waterbodies/lac_de_creteil/seasonal")

    assert reponse.status_code == 200
    assert reponse.json()["moyennes_mensuelles"] == [
        {"mois": "01", "surface_moyenne_ha": 150.0, "nombre_mesures": 2},  # (100 + 200) / 2
        {"mois": "07", "surface_moyenne_ha": 50.0, "nombre_mesures": 1},
    ]
