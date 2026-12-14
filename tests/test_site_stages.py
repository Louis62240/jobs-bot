import json

from jobbot import site_stages
from jobbot.models import Offer
from jobbot.storage import Store


def _offer(title, url, city="paris", source="indeed"):
    o = Offer(source=source, source_id=url, title=title, company="Association X", location="Paris", url=url)
    o.city_key = city
    return o


def _lire(path):
    txt = path.read_text(encoding="utf-8")
    return json.loads(txt[txt.index("{"):txt.rindex("}") + 1])


def test_export_offres_envoyees_du_profil(tmp_path):
    store = Store(":memory:")
    store.save("stage-asso", _offer("Stage chargé de mission RSE H/F", "https://a/1"), notified=True)
    store.save("stage-asso", _offer("Stage chargé de communication", "https://a/2", city="lille"), notified=True)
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


# Cas réels reçus par le bot (novembre-décembre 2026), triés comme la liste faite à la main
CAS = [
    # à la une : thème au cœur de sa cible
    ("Chargé·e de Mission RSE Stage H/F", "Promod", "hellowork", "une"),
    ("Stage - Assistant Chargé de missions mécénat Fondation BNP Paribas H/F", "BNP Paribas", "indeed", "une"),
    ("Stage - Chargé de Projet Événementiel Diversité & Inclusion F/H", "Orange SA", "indeed", "une"),
    ("Stage Chargé de Mission HSDVT (harcèlement- sexisme - discrimination)", "Orange SA", "indeed", "une"),
    ("Chargé·e de plaidoyer en stage", "Cop1 Solidarités Etudiantes", "makesense", "une"),
    ("Stage - Suivi des entreprises de l’économie sociale et solidaire accompagnées et/ou financées",
     "France Active", "makesense", "une"),
    ("Stage - Chargé de mission fundraising F/H", "France terre d'asile", "linkedin", "une"),
    # autres : plausible, à regarder
    ("Stage - ESG Reporting & Data F/H", "BNP Paribas", "indeed", "autre"),
    ("Chargé de Mission Reporting Extra-Financiers ESG - F/H - Stage", "FDJ UNITED", "indeed", "autre"),
    ("Stage – Chargé de mission RH f/h", "Saint Gobain", "indeed", "autre"),
    ("Stage fin d'étude - Chargé de missions RH (Bac +5)", "RATP EPIC", "indeed", "autre"),
    ("Stage - Chargé·e de communication 360°", "Cop1 Solidarités Etudiantes", "makesense", "autre"),
    ("Stage - Chargé Partenariats culturels & Mécénat - Mars 2027", "GIE AXA", "indeed", "autre"),
    # pas proposées : hors cible, trop vague, durée ou début incompatibles
    ("STAGIAIRE CHARGE D'ETUDES ACTUARIELLES (F/H)", "Generali France", "indeed", None),
    ("Stage - Chargé de Mission Sustainable Finance H/F", "BNP Paribas", "indeed", None),
    ("Stage - Chargé(e) de projet marketing digital H/F", "Saint Gobain", "indeed", None),
    ("Stagiaire – Chargé de projets Solutions IA & Data H/F", "Groupama", "indeed", None),
    ("Business Developer (SDR) H/F/X - Stage", "each One", "makesense", None),
    ("Stage - Chef de projet H/F", "Caisse d'Epargne Ile de France", "indeed", None),
    ("STAGE - Ingénieur d'études Environnement – eaux H/F", "TotalEnergies", "indeed", None),
    ("Chargé / Chargée de missions Transition écologique - Stage", "Capgemini", "indeed", None),
    ("Stagiaire Chargée - Chargé d'Études Prospectives H/F", "Commission Nationale de L'informatique",
     "hellowork", None),
    ("Corporate Sustainability & ESG Data Analyst Intern (6-Month Internship)", "Graitec", "indeed", None),
    ("Stage – Assistant(e) Chef de Projet RSE – Horlogerie Joaillerie – Novembre 2026", "CHANEL",
     "linkedin", None),
]


def test_tri_comme_la_liste_faite_a_la_main():
    from jobbot.site_stages import tri
    faux = [(t, attendu, tri(t, e, s)[0]) for t, e, s, attendu in CAS if tri(t, e, s)[0] != attendu]
    assert not faux


def test_tri_lit_duree_et_debut_dans_le_titre():
    from jobbot.site_stages import tri
    niveau, d = tri("Coordinateur·rice de projets humanitaires (stage rémunéré de 2 à 4 mois)", "La Chorba",
                    "makesense")
    assert niveau == "une" and d["infos"] == ["Durée : 2 à 4 mois"]
    niveau, d = tri("Stage – Assistant(e) Chef de projet RSE & Inclusion (F/H) – Mars 2027", "LVMH", "linkedin")
    assert niveau == "autre" and d["note"] == "Début annoncé : mars 2027"
