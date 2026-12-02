"""Estadístiques d'un projecte, de cada equip i de cada persona.

Es calculen amb els mateixos fets que mostren els taulers i amb les regles de
``repartiment.py`` (les mateixes de les insígnies): la feina es mesura pel que
val cada tasca, i el que val una tasca finalitzada es reparteix entre qui hi
ha treballat.

Aquí hi ha dues parts: ``Fets`` i ``resum`` llegeixen i compten, i
``pagina_equip`` / ``pagina_projecte`` ho deixen a punt per a les plantilles
(textos, amplades i colors ja calculats), que només pinten.
"""

import datetime
import math

from django.utils import timezone

from . import kanban
from .models import TascaEquip
from .repartiment import EXMEMBRES, PROFESSORAT, Feina, PartIgual, Pesos, numero

SENSE_MODUL = 0
ACTIUS = (kanban.EN_CURS, kanban.TEST, kanban.BLOQUEJAT)
FORA = "fora"  # Finalitzada fora de les dates de qualsevol sprint.
ALTRES = "altres"  # Professorat i exmembres, plegats, en un gràfic.
MAX_SETMANES = 16
COLORS = 6  # Classes who-0 … who-5.
ESTATS_REPARTIMENT = {"sota": "Per sota", "equilibrat": "Equilibrat", "sobre": "Per sobre"}


class Fets:
    """Tot el que cal d'un projecte, llegit una sola vegada."""

    def __init__(self, projecte, equip=None):
        self.projecte = projecte
        self.specs = list(
            projecte.specs.order_by("ordre", "id").prefetch_related("mp", "sprints")
        )
        self.pesos = Pesos((spec.id, spec.hores_estimades) for spec in self.specs)
        self.sprints = list(projecte.sprints.order_by("inici", "id"))

        moduls = {}
        for spec in self.specs:
            for modul in spec.mp.all():
                moduls[modul.pk] = modul
        self.moduls = [
            {"id": modul.pk, "nom": str(modul), "curt": "{:04d}".format(modul.numero)}
            for modul in sorted(moduls.values(), key=lambda m: (m.numero, m.nom))
        ]
        # Les specs sense mòdul tenen una fila pròpia, perquè totes surtin.
        if any(not spec.mp.all() for spec in self.specs):
            self.moduls.append({"id": SENSE_MODUL, "nom": "Sense mòdul", "curt": "—"})

        tasques = TascaEquip.objects.filter(
            spec__projecte=projecte, equip__projecte=projecte
        ).prefetch_related("colaboradors")
        if equip is not None:
            tasques = tasques.filter(equip=equip)
        self.per_equip = {}
        for tasca in tasques:
            self.per_equip.setdefault(tasca.equip_id, {})[tasca.spec_id] = tasca

    def quan(self, moment):
        """On cau una tasca finalitzada: un sprint, FORA o, sense sprints, la setmana."""
        dia = timezone.localtime(moment).date()
        if not self.sprints:
            return dia - datetime.timedelta(days=dia.weekday())
        for sprint in self.sprints:
            if sprint.inici <= dia <= sprint.final:
                return sprint.id
        return FORA


def resum(fets, equip_id, membres):
    """Tot el d'un equip: tasques per estat, el crèdit de cada persona (en
    total, per mòdul i al llarg del temps) i el que no compta per a cap membre."""
    ids = {membre.pk for membre in membres}
    seves = fets.per_equip.get(equip_id, {})
    estats = {estat: {"n": 0, "pes": 0.0} for estat in kanban.ESTATS}
    persones = {
        pk: {"credit": 0.0, "actives": 0, "validades": 0, "finalitzades": 0} for pk in ids
    }
    altres = {PROFESSORAT: 0.0, EXMEMBRES: 0.0}
    moduls = {
        modul["id"]: {
            "total": 0.0,
            "credit": {pk: 0.0 for pk in ids},
            "altres": 0.0,
            "actiu": 0.0,
            "pendent": 0.0,
        }
        for modul in fets.moduls
    }
    temps = {}
    feines = []  # Les finalitzades, per a les regles que les miren una a una.
    finalitzades = 0

    for spec in fets.specs:
        # Una spec que l'equip encara no ha tocat és una tasca pendent.
        tasca = seves.get(spec.id) or TascaEquip(equip_id=equip_id, spec=spec)
        pes = fets.pesos.de(spec.id)
        feina = Feina(tasca, ids, pes)
        estats[tasca.estat]["n"] += 1
        estats[tasca.estat]["pes"] += pes

        if feina.de_membre:
            finalitzades += 1
            for pk in feina.persones:
                persones[pk]["credit"] += feina.part
                persones[pk]["finalitzades"] += 1
        elif feina.compta_per:
            altres[feina.compta_per] += pes
        elif tasca.estat in ACTIUS:
            for pk in feina.persones:
                persones[pk]["actives"] += 1
        if tasca.estat == kanban.FINALITZAT:
            feines.append((spec, tasca, feina))
            if tasca.validada_per_id in ids:
                persones[tasca.validada_per_id]["validades"] += 1

        # Una spec de dos mòduls compta a tots dos.
        for modul_id in [modul.pk for modul in spec.mp.all()] or [SENSE_MODUL]:
            modul = moduls[modul_id]
            modul["total"] += pes
            if feina.de_membre:
                for pk in feina.persones:
                    modul["credit"][pk] += feina.part
            elif feina.compta_per:
                modul["altres"] += pes
            elif tasca.estat == kanban.PENDENT:
                modul["pendent"] += pes
            else:
                modul["actiu"] += pes

        if tasca.estat == kanban.FINALITZAT and tasca.finalitzada_el:
            columna = temps.setdefault(fets.quan(tasca.finalitzada_el), {})
            if feina.de_membre:
                for pk in feina.persones:
                    columna[pk] = columna.get(pk, 0.0) + feina.part
            else:
                columna[ALTRES] = columna.get(ALTRES, 0.0) + pes

    return {
        "total": sum(estat["pes"] for estat in estats.values()),
        "tasques": len(fets.specs),
        "estats": estats,
        "persones": persones,
        "altres": altres,
        "moduls": moduls,
        "temps": temps,
        "feines": feines,
        "finalitzades": finalitzades,
        # La part igual no té sentit en un equip d'una sola persona.
        "igual": (
            PartIgual(
                {pk: dades["credit"] for pk, dades in persones.items()},
                finalitzades,
                fets.pesos.tasca,
            )
            if len(ids) >= 2
            else None
        ),
    }


def fora_del_marge(dades):
    """Quantes persones no estan equilibrades (``None`` si no es pot dir)."""
    igual = dades["igual"]
    if igual is None or not igual.valorat:
        return None
    return sum(
        1
        for persona in dades["persones"].values()
        if igual.estat(persona["credit"]) != "equilibrat"
    )


# ---- A punt per pintar --------------------------------------------------------


def _percent(part, total):
    return round(part * 100 / total) if total else 0


def _nom(persona):
    return persona.nom_complert or persona.email


def _segment(classe, nom, valor, text, curt=""):
    return {"classe": classe, "nom": nom, "valor": round(valor, 4), "text": text, "curt": curt}


def _anell(segments, total):
    """Arcs d'un anell: cada segment, amb el tros de circumferència que li toca."""
    radi = 40
    volta = 2 * math.pi * radi
    separacio = 2  # Entre dos segments, perquè no es toquin.
    arcs = []
    inici = 0.0
    for segment in segments:
        if segment["valor"] <= 0 or not total:
            continue
        llarg = segment["valor"] / total * volta
        arcs.append(
            {
                "classe": segment["classe"],
                "dash": "{:.2f} {:.2f}".format(max(llarg - separacio, 0.5), volta),
                "offset": "{:.2f}".format(-inici),
            }
        )
        inici += llarg
    return arcs


def _columnes_temps(fets, dades, mostrats, valor_de, text):
    """Una columna per sprint (o per setmana), partida per qui ha fet la feina."""
    temps = dades["temps"]
    if fets.sprints:
        planificat = {sprint.id: 0.0 for sprint in fets.sprints}
        for spec in fets.specs:
            for sprint in spec.sprints.all():
                if sprint.id in planificat:
                    planificat[sprint.id] += fets.pesos.de(spec.id)
        avui = timezone.localdate()
        columnes = [
            {
                "clau": sprint.id,
                "nom": sprint.nom,
                "dates": "{} – {}".format(
                    sprint.inici.strftime("%d/%m"), sprint.final.strftime("%d/%m")
                ),
                "planificat": planificat[sprint.id],
                "actual": sprint.inici <= avui <= sprint.final,
            }
            for sprint in fets.sprints
        ]
        if FORA in temps:
            columnes.append(
                {"clau": FORA, "nom": "Fora de sprint", "dates": "", "planificat": None, "actual": False}
            )
    else:
        if not temps:
            return []
        dilluns = min(temps)
        actual = timezone.localdate()
        actual -= datetime.timedelta(days=actual.weekday())
        columnes = []
        while dilluns <= actual:
            columnes.append(
                {
                    "clau": dilluns,
                    "nom": dilluns.strftime("%d/%m"),
                    "dates": "",
                    "planificat": None,
                    "actual": dilluns == actual,
                }
            )
            dilluns += datetime.timedelta(days=7)
        columnes = columnes[-MAX_SETMANES:]

    for columna in columnes:
        fet = temps.get(columna["clau"], {})
        parts = [
            _segment(persona["classe"], persona["nom"], valor_de(persona, fet), "")
            for persona in mostrats
        ]
        parts.append(_segment("who-staff", "Professorat i exmembres", fet.get(ALTRES, 0.0), ""))
        columna["parts"] = [part for part in parts if part["valor"] > 0]
        columna["fet"] = sum(part["valor"] for part in columna["parts"])
    escala = max(
        [columna["fet"] for columna in columnes]
        + [columna["planificat"] or 0 for columna in columnes]
        + [0.0001]
    )
    for columna in columnes:
        for part in columna["parts"]:
            part["alt"] = round(part["valor"] * 100 / escala, 2)
            part["text"] = numero(part["valor"])
        columna["text_fet"] = text(columna["fet"]) if columna["fet"] else ""
        columna["text_planificat"] = (
            text(columna["planificat"]) if columna["planificat"] is not None else ""
        )
        columna["marca"] = (
            round(columna["planificat"] * 100 / escala, 2) if columna["planificat"] else None
        )
        columna["resum"] = "{}: {} finalitzat{}".format(
            columna["nom"],
            text(columna["fet"]),
            ", {} planificat".format(columna["text_planificat"]) if columna["text_planificat"] else "",
        )
    return columnes


def pagina_equip(equip, usuari, es_profe):
    """Context de la pàgina d'un equip.

    El professorat hi veu cada membre, pel nom. Una persona de l'equip hi veu
    l'equip amb la seva part al costat de la de la resta, plegada, i a sota
    només ella.
    """
    fets = Fets(equip.projecte, equip)
    membres = sorted(equip.membres.all(), key=lambda m: (_nom(m).lower(), m.pk))
    dades = resum(fets, equip.pk, membres)
    text = fets.pesos.text
    igual = dades["igual"]
    total = dades["total"]
    credit = {pk: persona["credit"] for pk, persona in dades["persones"].items()}
    ids = [membre.pk for membre in membres]

    # La gent dels gràfics: tothom, o «tu» i «la resta de l'equip».
    if es_profe:
        mostrats = [
            {"pk": m.pk, "ids": [m.pk], "nom": _nom(m), "classe": "who-{}".format(i % COLORS), "jo": False}
            for i, m in enumerate(membres)
        ]
    else:
        mostrats = [{"pk": usuari.pk, "ids": [usuari.pk], "nom": "Tu", "classe": "who-0", "jo": True}]
        resta = [pk for pk in ids if pk != usuari.pk]
        if resta:
            mostrats.append(
                {"pk": None, "ids": resta, "nom": "Resta de l'equip", "classe": "who-rest", "jo": False}
            )

    def valor_de(persona, valors):
        return sum(valors.get(pk, 0.0) for pk in persona["ids"])

    altres = dades["altres"][PROFESSORAT] + dades["altres"][EXMEMBRES]
    fet_membres = sum(credit.values())
    finalitzat = dades["estats"][kanban.FINALITZAT]["pes"]

    # Targetes de dalt: les tasques per estat.
    targetes = [
        {
            "estat": estat,
            "nom": kanban.NOMS_ESTAT[estat],
            "n": dades["estats"][estat]["n"],
            "nota": text(dades["estats"][estat]["pes"]) if fets.pesos.en_hores else "",
        }
        for estat in kanban.ESTATS
    ]

    # Anell: la part de cada persona i el que queda per fer.
    segments = [
        _segment(p["classe"], p["nom"], valor_de(p, credit), text(valor_de(p, credit)))
        for p in mostrats
    ]
    if dades["altres"][PROFESSORAT]:
        segments.append(
            _segment("who-staff", "Finalitzat pel professorat", dades["altres"][PROFESSORAT], text(dades["altres"][PROFESSORAT]))
        )
    if dades["altres"][EXMEMBRES]:
        segments.append(
            _segment("who-staff", "De qui ja no és a l'equip", dades["altres"][EXMEMBRES], text(dades["altres"][EXMEMBRES]))
        )
    segments.append(_segment("seg-none", "Sense finalitzar", total - finalitzat, text(total - finalitzat)))
    for segment in segments:
        segment["percent"] = _percent(segment["valor"], total)

    # Repartiment de la feina: l'anell de tot el projecte i, si l'equip té
    # més d'una persona, una barra amb la feina finalitzada sobre les seves
    # parts iguals. A sota, cada persona amb paraules.
    valorat = igual is not None and igual.valorat
    files = []
    for persona in mostrats:
        propi = valor_de(persona, credit)
        fila = {
            "classe": persona["classe"],
            "nom": persona["nom"],
            "pk": persona["pk"] if es_profe else None,
            "xifres": "{} ({}%)".format(text(propi), _percent(propi, total)),
            "frase": "",
            "estat": None,
            "etiqueta": "",
        }
        if valorat and persona["pk"] is not None:
            diferencia = round(propi - igual.part, 1)
            ha, seva = ("has", "teva") if persona["jo"] else ("ha", "seva")
            if diferencia == 0:
                fila["frase"] = "{} fet just la {} part".format(ha, seva)
            else:
                fila["frase"] = "{} fet {} {} que la {} part".format(
                    ha, text(abs(diferencia)), "més" if diferencia > 0 else "menys", seva
                )
            fila["estat"] = igual.estat(propi)
            fila["etiqueta"] = ESTATS_REPARTIMENT.get(fila["estat"], "")
        files.append(fila)
    for segment in segments:
        if segment["classe"] in ("who-staff", "seg-none"):
            files.append(
                {
                    "classe": segment["classe"],
                    "nom": segment["nom"],
                    "pk": None,
                    "xifres": "{} ({}%)".format(segment["text"], segment["percent"]),
                    "frase": "",
                    "estat": None,
                    "etiqueta": "",
                }
            )
    repartiment = {
        "anell": {
            "arcs": _anell(segments, total),
            "xifra": "{}%".format(_percent(finalitzat, total)),
            "nota": "{} de {}".format(numero(finalitzat), text(total)),
            "resum": ", ".join(
                "{}: {}".format(s["nom"], s["text"]) for s in segments if s["valor"] > 0
            ),
        },
        "files": files,
        "igual": None,
        "aviat": igual is not None and not igual.valorat,
    }
    if igual is not None:
        barres = [
            _segment(p["classe"], p["nom"], valor_de(p, credit), numero(valor_de(p, credit)))
            for p in mostrats
            if valor_de(p, credit) > 0
        ]
        zones = igual.valorat and igual.total > 0
        abast = igual.marge / igual.total * 100 if zones else 0
        # Una persona de l'equip només té una divisió seva: on acaba el seu tros.
        divisions = [
            (i + 1) * 100 / igual.mida for i in range(1 if not es_profe else igual.mida - 1)
        ]
        repartiment["igual"] = {
            "titol": "{} entre {} persones (a parts iguals serien {})".format(
                "{} finalitzades".format(text(igual.total))
                if fets.pesos.en_hores
                else "{} tasques finalitzades".format(numero(igual.total)),
                igual.mida,
                text(igual.part),
            ),
            "barres": barres,
            "resum": ", ".join("{}: {}".format(b["nom"], b["text"]) for b in barres)
            or "Cap tasca finalitzada",
            "zones": [
                {
                    "left": round(max(0, at - abast), 2),
                    "width": round(min(100, at + abast) - max(0, at - abast), 2),
                }
                for at in divisions
            ]
            if zones
            else [],
            "divisions": [round((i + 1) * 100 / igual.mida, 2) for i in range(igual.mida - 1)],
            "ranures": [round((i + 0.5) * 100 / igual.mida, 2) for i in range(igual.mida)],
            "part": numero(igual.part),
            "marge": text(igual.marge),
        }

    # Per mòdul: les persones una al costat de l'altra, i el que queda.
    files_moduls = []
    for modul in fets.moduls:
        propi = dades["moduls"][modul["id"]]
        barres = [
            _segment(p["classe"], p["nom"], valor_de(p, propi["credit"]), numero(valor_de(p, propi["credit"])))
            for p in mostrats
        ]
        barres.append(_segment("who-staff", "Professorat i exmembres", propi["altres"], numero(propi["altres"])))
        barres.append(_segment("seg-part", "En curs", propi["actiu"], numero(propi["actiu"])))
        barres.append(_segment("seg-none", "Pendent", propi["pendent"], numero(propi["pendent"])))
        fet = propi["total"] - propi["actiu"] - propi["pendent"]
        files_moduls.append(
            {
                "modul": modul,
                "barres": [b for b in barres if b["valor"] > 0],
                "xifra": "{}%".format(_percent(fet, propi["total"])),
                "resum": "{} de {} finalitzat".format(text(fet), text(propi["total"])),
            }
        )

    # El que el professorat ha acceptat de la feina que l'equip dona per feta.
    acceptat = None
    qualificats = kanban.percentatges_qualificats(equip)
    valorada = sum(feina.pes for spec, _, feina in dades["feines"] if spec.id in qualificats)
    if valorada:
        acceptada = sum(
            feina.pes * min(max(qualificats[spec.id] or 0, 0), 100) / 100
            for spec, _, feina in dades["feines"]
            if spec.id in qualificats
        )
        acceptat = {
            "percent": _percent(acceptada, valorada),
            "text": "{} de {}".format(text(acceptada), text(valorada)),
        }

    # A sota, cada persona: tothom per al professorat, només una mateixa si no.
    persones = []
    for index, membre in enumerate(membres):
        if not es_profe and membre.pk != usuari.pk:
            continue
        propi = dades["persones"][membre.pk]
        classe = "who-{}".format(index % COLORS) if es_profe else "who-0"
        estat = igual.estat(propi["credit"]) if igual is not None else None
        per_modul = []
        for modul in fets.moduls:
            del_modul = dades["moduls"][modul["id"]]
            fet = del_modul["credit"][membre.pk]
            per_modul.append(
                {
                    "modul": modul,
                    "barres": [
                        b
                        for b in (
                            _segment(classe, "Feina finalitzada", fet, numero(fet)),
                            _segment("seg-none", "La resta del mòdul", del_modul["total"] - fet, numero(del_modul["total"] - fet)),
                        )
                        if b["valor"] > 0
                    ],
                    "xifra": text(fet),
                }
            )
        persones.append(
            {
                "pk": membre.pk,
                "nom": _nom(membre),
                "jo": membre.pk == usuari.pk,
                "classe": classe,
                "credit": text(propi["credit"]),
                "tasques": propi["finalitzades"],
                "actives": propi["actives"],
                "validades": propi["validades"],
                "part": "{}%".format(_percent(propi["credit"], fet_membres)),
                "part_igual": "{}%".format(round(100 / len(ids))) if len(ids) > 1 else "",
                "estat": estat,
                "etiqueta": ESTATS_REPARTIMENT.get(estat, ""),
                "moduls": per_modul,
                "res": propi["finalitzades"] + propi["actives"] == 0,
            }
        )

    return {
        "en_hores": fets.pesos.en_hores,
        "unitat": "hores estimades" if fets.pesos.en_hores else "tasques",
        "buit": not fets.specs,
        "targetes": targetes,
        "repartiment": repartiment,
        "temps": _columnes_temps(fets, dades, mostrats, valor_de, text),
        "per_sprints": bool(fets.sprints),
        "moduls": files_moduls,
        "mostrats": mostrats,
        "acceptat": acceptat,
        "persones": persones,
        "total_text": text(total),
        "altres": altres > 0,
    }


def pagina_projecte(projecte):
    """Context de la pàgina del projecte: cada equip, en total i per mòdul."""
    fets = Fets(projecte)
    files = []
    for equip in projecte.equips.order_by("nom", "id").prefetch_related("membres"):
        membres = sorted(equip.membres.all(), key=lambda m: (_nom(m).lower(), m.pk))
        dades = resum(fets, equip.pk, membres)
        finalitzat = dades["estats"][kanban.FINALITZAT]["pes"]
        fora = fora_del_marge(dades)
        if dades["igual"] is None:
            equilibri = {"classe": "", "text": "–", "titol": "Equip d'una sola persona"}
        elif fora is None:
            equilibri = {
                "classe": "",
                "text": "Aviat",
                "titol": "Cal, de mitjana, una tasca finalitzada per persona",
            }
        elif fora == 0:
            equilibri = {"classe": "equilibrat", "text": "Equilibrat", "titol": ""}
        else:
            equilibri = {"classe": "sota", "text": "{} fora del marge".format(fora), "titol": ""}
        celles = []
        for modul in fets.moduls:
            propi = dades["moduls"][modul["id"]]
            fet = propi["total"] - propi["actiu"] - propi["pendent"]
            percent = _percent(fet, propi["total"])
            calor = 0 if percent == 0 else 4 if percent >= 100 else 1 + min(2, percent * 3 // 100)
            celles.append(
                {
                    "percent": percent,
                    "calor": calor,
                    "titol": "{}: {} de {}".format(
                        modul["nom"], fets.pesos.text(fet), fets.pesos.text(propi["total"])
                    ),
                    "buit": propi["total"] == 0,
                }
            )
        files.append(
            {
                "equip": equip,
                "membres": ", ".join(_nom(m) for m in membres),
                "percent": _percent(finalitzat, dades["total"]),
                "text": "{} de {}".format(fets.pesos.text(finalitzat), fets.pesos.text(dades["total"])),
                "equilibri": equilibri,
                "celles": celles,
            }
        )
    return {
        "files": files,
        "moduls": fets.moduls,
        "en_hores": fets.pesos.en_hores,
        "buit": not fets.specs,
    }
