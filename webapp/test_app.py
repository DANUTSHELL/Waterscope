import pytest

import core
from core import area_ha, parse, read_polygon, status


def test_le_jeton_est_reutilise_pendant_15_minutes(monkeypatch):
    appels = []

    class FausseReponse:
        def json(self):
            return {"access_token": f"jeton-{len(appels)}"}

    def faux_post(url, data):
        appels.append(url)
        return FausseReponse()

    monkeypatch.setattr(core.requests, "post", faux_post)
    monkeypatch.setattr(core, "token_expire_a", 0)

    assert core.get_token() == "jeton-1"
    assert core.get_token() == "jeton-1"  # pas de nouvel appel : le jeton est réutilisé
    assert len(appels) == 1

    monkeypatch.setattr(core, "token_expire_a", 0)  # on fait comme si les 15 minutes étaient passées
    assert core.get_token() == "jeton-2"
    assert len(appels) == 2


def test_status():
    values = [10, 20, 30]  # moyenne 20
    assert [status(v, values, 30) for v in values] == ["trop bas", "normal", "trop haut"]


def test_parse():
    def month(date, water, clear):
        bands = {"B0": {"stats": {"mean": water}}, "B1": {"stats": {"mean": clear}}}
        return {"interval": {"from": date}, "outputs": {"water": {"bands": bands}}}

    # janvier : 90 % visible dont 45 % d'eau ; février : 20 % visible -> ignoré
    results = {"data": [month("2025-01-01T00:00:00Z", 0.45, 0.9), month("2025-02-01T00:00:00Z", 0.1, 0.2)]}
    assert parse(results, 73) == [{"timestamp": "2025-01-01", "surface_area_hectares": 36.5}]


def test_area_of_creteil_rectangle_is_73_ha():
    ring = [[2.448, 48.772], [2.458, 48.772], [2.458, 48.781], [2.448, 48.781], [2.448, 48.772]]
    assert round(area_ha(ring)) == 73


def test_read_polygon():
    polygon = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}
    collection = {"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": polygon}]}
    assert read_polygon(str(collection).replace("'", '"')) == polygon
    with pytest.raises(ValueError):
        read_polygon('{"type": "Point", "coordinates": [2, 48]}')
