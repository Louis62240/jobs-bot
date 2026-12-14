import json

from jobbot import site_stages
from jobbot.models import Offer
from jobbot.storage import Store


def _offer(title, url, city="paris", source="indeed"):
    o = Offer(source=source, source_id=url, title=title, company="Asso", location="Paris", url=url)
    o.city_key = city
    return o


def _lire(path):
    txt = path.read_text(encoding="utf-8")
    return json.loads(txt[txt.index("{"):txt.rindex("}") + 1])


def test_export_offres_envoyees_du_profil(tmp_path):
    store = Store(":memory:")
    store.save("stage-asso", _offer("Stage chargé de mission RSE H/F", "https://a/1"), notified=True)
    store.save("stage-asso", _offer("Stage communication", "https://a/2", city="lille"), notified=True)
    store.save("stage-asso", _offer("Pas envoyée", "https://a/3"), notified=False)
    store.save("dev", _offer("Autre profil", "https://a/4"), notified=True)
    cfg = {"villes": {"paris": {"libelle": "Paris"}, "lille": {"libelle": "Lille"}},
           "site_stages": {"profil": "stage-asso", "fichier": str(tmp_path / "bot.js"), "jours": 60}}

    assert site_stages.export(store, cfg) == 2
    data = _lire(tmp_path / "bot.js")
    par_url = {o["url"]: o for o in data["offres"]}
    assert set(par_url) == {"https://a/1", "https://a/2"}
    assert par_url["https://a/1"]["etoile"] is True
    assert par_url["https://a/2"]["etoile"] is False
    assert par_url["https://a/2"]["lieu"] == "Lille"
    assert par_url["https://a/1"]["site"] == "Indeed"
    assert list(tmp_path.iterdir()) == [tmp_path / "bot.js"]  # pas de fichier temporaire oublié


def test_export_desactive_ou_dossier_absent(tmp_path):
    store = Store(":memory:")
    assert site_stages.export(store, {}) is None
    cfg = {"site_stages": {"fichier": str(tmp_path / "absent" / "bot.js")}}
    assert site_stages.export(store, cfg) is None
