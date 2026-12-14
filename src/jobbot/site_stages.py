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

# Titre clairement RSE / transition : l'offre est mise en avant (« ★ RSE ») sur la page
RX_ETOILE = re.compile(
    r"\bRSE\b|\bESG\b|\bCSR\b|d[ée]veloppement durable|durabilit|sustainab|climat|"
    r"environnement|transition [ée]cologique|impact|biodiversit|\bESS\b|solidari",
    re.IGNORECASE,
)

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
        out.append({
            "titre": " ".join((title or "").split()),
            "entreprise": " ".join((company or "").split()),
            "lieu": (villes.get(city) or {}).get("libelle") or (city or "").capitalize(),
            "url": url,
            "site": source_label(source),
            "etoile": bool(RX_ETOILE.search(title or "")),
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
