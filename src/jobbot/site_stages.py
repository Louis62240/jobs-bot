"""Export des offres d'un profil vers la page /stages du portfolio (louishanquiez.fr/stages/).

À chaque passage, le bot réécrit un petit fichier JS (`window.STAGES_BOT = {…}`) avec les
offres envoyées sur Discord ces derniers jours. La page l'ajoute à sa liste triée à la main.
Le fichier est écrit d'un coup (fichier temporaire puis renommage) : la page ne lit jamais
un fichier à moitié écrit.
"""

import json
import logging
import os
import re
import tempfile
from datetime import date
from pathlib import Path

from jobbot.notifiers.discord import source_label
from jobbot.storage import Store

log = logging.getLogger(__name__)


def _rx(*parts: str) -> re.Pattern:
    return re.compile("|".join(parts), re.IGNORECASE)


# Le tri reprend celui de la liste faite à la main (2026-11-15) pour une étudiante du master
# « Politiques d'entreprises » : stage de 2 à 4 mois, début avril 2027, gratifié, Paris/Lille ;
# RSE / développement durable en priorité, puis diversité-inclusion, mécénat, relations
# sociales / QVT, associations, ESS, secteur public. Pas de conseil, d'études ni de finance.
# Le bot n'a que le titre et l'entreprise : on ne garde donc que ce que le titre rend sûr.

# Thème au cœur de la cible : l'offre est mise en avant (« ★ RSE »)
RX_COEUR = _rx(
    r"\bRSE\b", r"\bESG\b", r"\bCSR\b", r"responsabilit[ée] soci[ée]tale", r"extra[- ]financi",
    r"d[ée]veloppement durable", r"durabilit", r"sustainab", r"environnement", r"[ée]cologi",
    r"transition (?:[ée]nerg|bas[- ]carbone)", r"climat", r"carbone", r"[ée]conomie circulaire",
    r"biodiversit", r"anti[- ]?gaspi", r"agro[ée]colog", r"for[eê]t\b", r"impact",
    r"diversit[ée]", r"inclusi", r"handicap", r"[ée]galit[ée]", r"m[ée]c[ée]nat", r"fondation",
    r"philanthrop", r"engagement (?:d'entreprise|soci[ée]tal|des collaborateurs)",
    r"relations sociales", r"\bQVT\b", r"qualit[ée] de vie", r"solidai?r", r"\bESS\b",
    r"discrimination", r"harc[eè]lement", r"sexisme", r"fundraising", r"collecte de fonds",
    r"\bdons? de\b",
    r"[ée]conomie sociale", r"insertion", r"plaidoyer", r"humanitaire",
)
# Une mission plausible pour elle, sans être au cœur : « autres offres »
RX_MISSION = _rx(
    r"charg[ée]", r"mission", r"chef(?:fe)?\b", r"projet", r"coordinat", r"partenariat",
    r"d[ée]veloppement (?:territorial|associatif)", r"relations institutionnelles",
    r"communication", r"animation", r"programme", r"sensibilisation", r"[ée]ducati",
    r"reporting",
)
RX_RH = _rx(r"\bRH\b", r"ressources humaines", r"talent", r"pr[ée]vention", r"\bQSE\b", r"\bHSE\b")
# Hors cible, même avec un mot du thème (le profil exclut conseil, études et finance)
RX_HORS = _rx(
    r"actuari", r"\bIFRS", r"\bfinance\b", r"(?<!extra-)(?<!extra )financi[eè]r", r"audit", r"contr[ôo]le de gestion",
    r"comptab", r"tr[ée]sorerie", r"fraude", r"conformit[ée]", r"protection de donn[ée]es",
    r"juriste", r"juridique", r"data ?scien", r"\bIA\b", r"\bAI\b", r"intelligence artificielle",
    r"ing[ée]nieur d.[ée]tudes",
    r"r&d", r"recherche et d[ée]veloppement", r"informatique", r"\bIT\b", r"d[ée]veloppeur",
    r"e-?commerce", r"\bCRM\b", r"commercial", r"business dev",
    r"\bSDR\b", r"vente", r"achats?\b", r"grands comptes", r"key account", r"seller",
    r"exp[ée]rience client", r"relation client", r"parcours client", r"clinique",
    r"pharmac", r"th[ée]rapie", r"banquet", r"direction artistique",
    r"[ée]tudes? de prix", r"appels? d'offres", r"immobili", r"chief of staff",
    r"strat[ée]gi", r"transformation", r"performance", r"am[ée]lioration continue",
    r"conseil", r"consultant",
)
# « Chargé d'études » : écarté sauf sur un sujet RSE (elle ne veut pas des métiers d'études)
RX_ETUDES = _rx(r"(?<!fin d')(?<!fin d’)[ée]tudes?\b")
# Métiers éloignés : écartés dans une entreprise classique, « autres » dans une asso / l'ESS
# (le marketing ou la com digitale d'une ONG, c'est souvent de la collecte de fonds)
RX_ELOIGNE = _rx(r"digital", r"marketing", r"graphis", r"community management", r"influence")
# Données, reporting, études : dans les « autres » si le sujet est la RSE, sinon écartés
RX_DONNEES = _rx(r"\bdata\b", r"donn[ée]es", r"analyste", r"reporting",
                 RX_ETUDES.pattern)
# Employeur associatif, ESS ou public (comme la page, qui en fait un filtre)
RX_EMPLOYEUR = _rx(
    r"associati", r"fondation", r"f[ée]d[ée]ration", r"\bONG\b", r"collectif", r"r[ée]seau",
    r"secours", r"emma[üu]s", r"groupe sos", r"unicef", r"m[ée]decins", r"ligue", r"solidar",
    r"croix[- ]rouge", r"minist", r"mairie", r"ville de ", r"r[ée]gion", r"d[ée]partement",
    r"universit", r"ademe", r"commission nationale", r"\bGHU\b", r"h[ôo]pital", r"\bANS",
    r"s.engagent", r"terre d.asile", r"emmaus",
)
# Conseil / ESN que le profil laisse encore passer (le profil exclut déjà les grands cabinets)
RX_EMPLOYEUR_HORS = _rx(r"capgemini", r"\bsopra", r"accenture", r"datawords", r"artefact")
SOURCES_ENGAGEES = {"makesense", "coordinationsud"}  # sites d'emploi « à impact »

# Ce que le titre dit de la durée et du début
RX_DUREE_LONGUE = _rx(r"\b(?:5|6)\s*(?:-\s*)?(?:mois|months?)\b", r"\bsix mois\b")
RX_DUREE_OK = re.compile(r"\b([2-4])\s*(?:à|a|-)\s*([2-4])\s*mois\b|\b([2-4])\s*mois\b", re.IGNORECASE)
MOIS = ("janvier", "f[ée]vrier", "mars", "avril", "mai", "juin", "juillet", "ao[uû]t",
        "septembre", "octobre", "novembre", "d[ée]cembre")
RX_DEBUT = re.compile(r"\b(" + "|".join(MOIS) + r")\s*(20\d\d)\b", re.IGNORECASE)


def tri(titre: str, entreprise: str, source: str) -> tuple[str | None, dict]:
    """("une" | "autre" | None, détails) : None = pas proposée sur la page."""
    t = titre or ""
    details: dict = {"infos": [], "note": None}
    if RX_DUREE_LONGUE.search(t):
        return None, details
    debut = RX_DEBUT.search(t)
    if debut and not re.match(r"avril", debut.group(1), re.IGNORECASE):
        mois, an = debut.group(1).lower(), debut.group(2)
        if an != "2027" or mois not in ("mars", "mai"):
            return None, details  # trop tôt ou trop tard : elle commence en avril 2027
        details["note"] = f"Début annoncé : {mois} {an}"
    m = RX_DUREE_OK.search(t)
    if m:
        details["infos"].append("Durée : " + (f"{m.group(1)} à {m.group(2)} mois" if m.group(1)
                                               else f"{m.group(3)} mois"))

    coeur = bool(RX_COEUR.search(t))
    if RX_HORS.search(t) or RX_EMPLOYEUR_HORS.search(entreprise or ""):
        return None, details
    engage = source in SOURCES_ENGAGEES or bool(RX_EMPLOYEUR.search(entreprise or ""))
    donnees, eloigne = bool(RX_DONNEES.search(t)), bool(RX_ELOIGNE.search(t))
    if RX_ETUDES.search(t) and not coeur:  # elle ne veut pas des « études »
        return None, details
    if (donnees or eloigne) and not (coeur or engage):
        return None, details
    if coeur and not (donnees or eloigne):
        niveau = "une"
    elif coeur or (engage and RX_MISSION.search(t)) or RX_RH.search(t):
        niveau = "autre"
    else:
        return None, details  # titre générique dans une entreprise classique : trop vague
    if details["note"] and niveau == "une":
        niveau = "autre"  # bon thème, mais début décalé : à regarder, pas à la une
    return niveau, details


ENTETE = "/* Généré par le bot d'offres (jobbot/site_stages.py) à chaque passage — ne pas modifier. */\n"


def offres(store: Store, profil: str, jours: int, villes: dict) -> list[dict]:
    rows = store.db.execute(
        "SELECT title, company, city, url, source, first_seen FROM offers"
        " WHERE profile=? AND notified=1 AND url IS NOT NULL AND url != ''"
        " AND first_seen >= datetime('now', ?) ORDER BY first_seen DESC",
        (profil, f"-{jours} days"),
    ).fetchall()
    out = []
    for title, company, city, url, source, first_seen in rows:
        titre, entreprise = " ".join((title or "").split()), " ".join((company or "").split())
        niveau, details = tri(titre, entreprise, source)
        if niveau is None:
            continue
        out.append({
            "titre": titre,
            "entreprise": entreprise,
            "lieu": (villes.get(city) or {}).get("libelle") or (city or "").capitalize(),
            "url": url,
            "site": source_label(source),
            "etoile": niveau == "une",
            "proche": niveau == "une",
            "infos": details["infos"],
            "note": details["note"],
            "vu": (first_seen or "")[:10],
        })
    return out


def export(store: Store, cfg: dict) -> int | None:
    """Écrit le fichier si `site_stages` est configuré. Rend le nombre d'offres exportées."""
    sc = cfg.get("site_stages") or {}
    if not sc.get("fichier"):
        return None
    data = {
        "date": date.today().isoformat(),
        "offres": offres(store, sc.get("profil", "stage-asso"), int(sc.get("jours", 60)),
                         cfg.get("villes") or {}),
    }
    path = Path(sc["fichier"])
    if not path.parent.is_dir():
        log.warning("site_stages : dossier %s absent, export ignoré", path.parent)
        return None
    contenu = ENTETE + "window.STAGES_BOT = " + json.dumps(data, ensure_ascii=False, indent=0) + ";\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".stages-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(contenu)
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return len(data["offres"])
