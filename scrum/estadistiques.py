"""Estadístiques d'un projecte, de cada equip i de cada persona.

Es calculen amb els mateixos fets que mostren els taulers i amb les regles de
``repartiment.py`` (les mateixes de les insígnies): la feina es mesura pel que
val cada tasca, i el que val una tasca finalitzada es reparteix entre qui hi
ha treballat.

Aquí hi ha dues parts: ``Fets`` i ``resum`` llegeixen i compten, i
``pagina_equip`` / ``pagina_projecte`` / ``pagina_matriu`` ho deixen a punt per a les plantilles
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
MAX_DIES = 28  # Quatre setmanes: el que cap al gràfic.
DIES = ("dilluns", "dimarts", "dimecres", "dijous", "divendres", "dissabte", "diumenge")
DIES_CURT = ("dl.", "dt.", "dc.", "dj.", "dv.", "ds.", "dg.")
MESOS = ("gen", "febr", "març", "abr", "maig", "juny", "jul", "ag", "set", "oct", "nov", "des")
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
    dies = {}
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
            # Al seu sprint (o setmana) i al seu dia, que és el del rellotge
            # del centre: una tasca tancada al vespre cau al dia que toca.
            dia = timezone.localtime(tasca.finalitzada_el).date()
            for columna in (
                temps.setdefault(fets.quan(tasca.finalitzada_el), {}),
                dies.setdefault(dia, {}),
            ):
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
        "dies": dies,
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


def _columnes_dies(dades, mostrats, valor_de, text):
    """Una columna per dia, del primer amb feina finalitzada fins avui (les
    últimes quatre setmanes), també els dies en què no es va finalitzar res."""
    dies = dades["dies"]
    if not dies:
        return []
    avui = timezone.localdate()
    dia = max(min(dies), avui - datetime.timedelta(days=MAX_DIES - 1))
    columnes = []
    while dia <= avui:
        fet = dies.get(dia, {})
        parts = [
            _segment(persona["classe"], persona["nom"], valor_de(persona, fet), "")
            for persona in mostrats
        ]
        parts.append(_segment("who-staff", "Professorat i exmembres", fet.get(ALTRES, 0.0), ""))
        parts = [part for part in parts if part["valor"] > 0]
        data = "{} {}".format(dia.day, MESOS[dia.month - 1])
        columnes.append(
            {
                # A sota, el dia de la setmana; el diumenge hi porta la data,
                # que situa tota la setmana.
                "nom": data if dia.weekday() == 6 else DIES_CURT[dia.weekday()],
                "datat": dia.weekday() == 6,
                "cap_de_setmana": dia.weekday() >= 5,
                "parts": parts,
                "fet": sum(part["valor"] for part in parts),
                "titol": "{} {}".format(DIES[dia.weekday()], data),
            }
        )
        dia += datetime.timedelta(days=1)
    escala = max([columna["fet"] for columna in columnes] + [0.0001])
    for columna in columnes:
        for part in columna["parts"]:
            part["alt"] = round(part["valor"] * 100 / escala, 2)
            # Una part massa baixa per al seu número no en porta.
            part["text"] = numero(part["valor"]) if part["alt"] >= 12 else ""
        columna["text_fet"] = numero(columna["fet"]) if columna["fet"] else ""
        columna["resum"] = "{}: {}".format(
            columna["titol"],
            ", ".join("{} {}".format(part["nom"], text(part["valor"])) for part in columna["parts"])
            or "res finalitzat",
        )
    return columnes


def pagina_equip(equip, usuari, es_profe):
    """Context de la pàgina d'un equip.

    L'equip es veu igual per a tothom que el pot veure, amb cada membre pel
    nom. A sota, el professorat hi té cada persona i l'alumnat només ell mateix.
    """
    fets = Fets(equip.projecte, equip)
    membres = sorted(equip.membres.all(), key=lambda m: (_nom(m).lower(), m.pk))
    dades = resum(fets, equip.pk, membres)
    text = fets.pesos.text
    igual = dades["igual"]
    total = dades["total"]
    credit = {pk: persona["credit"] for pk, persona in dades["persones"].items()}
    ids = [membre.pk for membre in membres]

    # La gent dels gràfics: l'equip es veu igual per a tothom que el pot
    # veure, amb cada membre pel nom i sempre amb el mateix color.
    mostrats = [
        {
            "pk": m.pk,
            "ids": [m.pk],
            "nom": "{} (tu)".format(_nom(m)) if m.pk == usuari.pk and not es_profe else _nom(m),
            "classe": "who-{}".format(i % COLORS),
            "jo": m.pk == usuari.pk,
        }
        for i, m in enumerate(membres)
    ]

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

    # Repartiment de la feina: una barra per persona, des de zero, amb el que
    # ha finalitzat. Darrere de totes, una sola vegada, la part igual (la línia
    # discontínua) i el marge al seu voltant (la banda): una barra que acaba
    # dins de la banda està equilibrada. Al costat, l'anell de tot el projecte.
    valorat = igual is not None and igual.valorat
    sostre = max(
        1,
        math.ceil(
            max(
                [igual.maxim if valorat else 0, igual.part if igual is not None else 0]
                + list(credit.values())
            )
        ),
    )

    def a(valor):
        return round(min(100.0, valor * 100 / sostre), 2)

    pas = max(1, math.ceil(sostre / 8))
    files = []
    for persona in mostrats:
        propi = credit[persona["pk"]]
        diferencia = round(propi - igual.part, 1) if igual is not None else 0
        estat = igual.estat(propi) if valorat else None
        paraules = "{} ({}%)".format(text(propi), _percent(propi, total))
        if diferencia:
            paraules += ", {} {}".format(
                text(abs(diferencia)), "per sobre" if diferencia > 0 else "per sota"
            )
        files.append(
            {
                "classe": persona["classe"],
                "nom": persona["nom"],
                "pk": persona["pk"] if es_profe else None,
                "amplada": a(propi),
                "text": numero(propi),
                "paraules": paraules,
                "diferencia": ("+" if diferencia > 0 else "−" if diferencia < 0 else "")
                + numero(abs(diferencia)),
                "estat": estat,
                "etiqueta": ESTATS_REPARTIMENT.get(estat, ""),
                "resum": "{}: {}".format(persona["nom"], paraules)
                + (", {}".format(ESTATS_REPARTIMENT[estat].lower()) if estat else ""),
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
        "ultima": len(files) + 2,  # La fila de l'eix, sota les barres.
        "marques": [{"left": a(valor), "text": valor} for valor in range(0, sostre + 1, pas)],
        # El que no té barra pròpia és una línia més de la llegenda.
        "llegenda": [
            {
                "classe": segment["classe"],
                "text": "{}: {} ({}%)".format(segment["nom"], segment["text"], segment["percent"]),
            }
            for segment in segments
            if segment["classe"] in ("who-staff", "seg-none")
        ],
        "igual": None,
        "valorat": valorat,
        "aviat": igual is not None and not igual.valorat,
    }
    if igual is not None:
        repartiment["igual"] = {
            "titol": "{} entre {} persones (a parts iguals serien {})".format(
                "{} finalitzades".format(text(igual.total))
                if fets.pesos.en_hores
                else "{} tasques finalitzades".format(numero(igual.total)),
                igual.mida,
                text(igual.part),
            ),
            "ideal": a(igual.part),
            "text": "Ideal: {}".format(text(igual.part)),
            "marge": "Marge ±{}".format(text(igual.marge)) if valorat else "",
            "banda": {
                # Des del mínim que es demana, que mai és menys de mitja tasca.
                "left": a(igual.minim),
                "width": round(a(igual.maxim) - a(igual.minim), 2),
            }
            if valorat
            else None,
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
        resta = propi["actiu"] + propi["pendent"]
        barres.append(_segment("seg-none", "Sense finalitzar", resta, numero(resta)))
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
        classe = "who-{}".format(index % COLORS)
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
        "dies": _columnes_dies(dades, mostrats, valor_de, text),
        "moduls": files_moduls,
        "mostrats": mostrats,
        "acceptat": acceptat,
        "persones": persones,
        "total_text": text(total),
        "altres": altres > 0,
    }


def xifres(fets, dades):
    """Un equip en dues xifres: quina part de la feina ha finalitzat i com la
    té repartida. Són les de la pàgina del projecte i les de la matriu."""
    finalitzat = dades["estats"][kanban.FINALITZAT]["pes"]
    fora = fora_del_marge(dades)
    if dades["igual"] is None:
        equilibri = {"classe": "", "text": "–", "curt": "–", "titol": "Equip d'una sola persona"}
    elif fora is None:
        equilibri = {
            "classe": "",
            "text": "Aviat",
            "curt": "Aviat",
            "titol": "Cal, de mitjana, una tasca finalitzada per persona",
        }
    elif fora == 0:
        equilibri = {"classe": "equilibrat", "text": "Equilibrat", "curt": "Equilibrat", "titol": ""}
    else:
        equilibri = {
            "classe": "sota",
            "text": "{} fora del marge".format(fora),
            "curt": "{} fora".format(fora),
            "titol": "{} fora del marge".format(
                "1 persona" if fora == 1 else "{} persones".format(fora)
            ),
        }
    return {
        "percent": _percent(finalitzat, dades["total"]),
        "text": "{} de {}".format(fets.pesos.text(finalitzat), fets.pesos.text(dades["total"])),
        "equilibri": equilibri,
    }


def pagina_projecte(projecte):
    """Context de la pàgina del projecte: cada equip, en total i per mòdul."""
    fets = Fets(projecte)
    files = []
    for equip in projecte.equips.order_by("nom", "id").prefetch_related("membres"):
        membres = sorted(equip.membres.all(), key=lambda m: (_nom(m).lower(), m.pk))
        dades = resum(fets, equip.pk, membres)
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
                **xifres(fets, dades),
                "celles": celles,
            }
        )
    return {
        "files": files,
        "moduls": fets.moduls,
        "en_hores": fets.pesos.en_hores,
        "buit": not fets.specs,
    }


# L'anell de la matriu: un cercle de radi 14 dins d'un quadre de 36.
RADI_ANELL = 14


def pagina_matriu(projecte):
    """Context de la matriu de progrés: de cada equip, les seves dues xifres
    i l'estat de cada tasca. El traç de l'anell ja ve calculat."""
    fets = Fets(projecte)
    volta = 2 * math.pi * RADI_ANELL
    files = []
    for equip in projecte.equips.order_by("nom", "id").prefetch_related("membres"):
        membres = sorted(equip.membres.all(), key=lambda m: (_nom(m).lower(), m.pk))
        dades = xifres(fets, resum(fets, equip.pk, membres))
        seves = fets.per_equip.get(equip.pk, {})
        celles = []
        for spec in fets.specs:
            estat = seves[spec.id].estat if spec.id in seves else kanban.PENDENT
            celles.append({"spec": spec, "estat": estat, "nom_estat": kanban.NOMS_ESTAT[estat]})
        files.append(
            {
                "equip": equip,
                "membres": ", ".join(_nom(m) for m in membres),
                # Com a text, perquè la plantilla no hi posi una coma decimal.
                "anell": "{:.2f} {:.2f}".format(dades["percent"] * volta / 100, volta),
                "celles": celles,
                **dades,
            }
        )
    return {"specs": fets.specs, "files": files, "radi": RADI_ANELL}
