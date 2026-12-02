"""Insígnies de treball en equip del tauler Kanban.

Qualsevol equip pot aconseguir totes les insígnies: premien com es reparteix
la feina, no qui va més de pressa. Cada insígnia és una proporció sobre tot el
que l'equip ha finalitzat fins ara, de manera que es pot perdre si l'equip
deixa de treballar així.

La feina es compta com a ``repartiment.py``, igual que a les estadístiques:
el que val cada tasca finalitzada es reparteix entre qui hi ha treballat, i
només compten les persones que són a l'equip ara.
"""

import math

from .kanban import FINALITZAT
from .repartiment import MARGE, Feina, PartIgual, Pesos

MIN_COBERTURA_MODULS = 0.5  # dels mòduls que ha treballat l'equip
MIN_SOLITARI = 1 / 3  # de les tasques pròpies de cada persona
MIN_MODULS_PROJECTE = 2
MIN_MEMBRES_REVISIO = 3

DEFINICIONS = [
    {
        "clau": "tothom_tasques",
        "icona": "🙌",
        "nom": "Tothom treballa",
        "com": (
            "Ningú no ha fet menys feina de la que li tocaria a parts iguals, "
            "amb un marge del 20% (com a mínim, el d'una tasca). La feina "
            "d'una tasca feta entre diverses persones es reparteix entre elles."
        ),
    },
    {
        "clau": "repartida_tasques",
        "icona": "⚖️",
        "nom": "Feina ben repartida",
        "com": (
            "Ningú no ha fet més feina de la que li tocaria a parts iguals, "
            "amb un marge del 20% (com a mínim, el d'una tasca)."
        ),
    },
    {
        "clau": "polivalents",
        "icona": "🧩",
        "nom": "Polivalents",
        "com": (
            "Cada persona ha treballat en tasques finalitzades de, com a "
            "mínim, la meitat dels mòduls professionals que ha tocat l'equip."
        ),
    },
    {
        "clau": "autonomia",
        "icona": "🧭",
        "nom": "Autonomia",
        "com": (
            "Cada persona ha fet pel seu compte, sense col·laboradors, almenys "
            "un terç de les tasques finalitzades en què ha treballat."
        ),
    },
    {
        "clau": "tothom_revisa",
        "icona": "🔍",
        "nom": "Tothom revisa",
        "com": (
            "Cada persona ha validat (de «Test» a «Finalitzat») la part que li "
            "toca de les tasques dels companys, amb un marge del 20% (com a "
            "mínim, d'una tasca)."
        ),
    },
]

NO_DISPONIBLE = {
    "equip": "Només per a equips de dues persones o més.",
    "equip_revisio": "Només per a equips de tres persones o més.",
    "moduls": "El projecte necessita almenys dos mòduls professionals.",
}


def _percent(fraccio):
    return "{}%".format(round(fraccio * 100))


def calcula(membres, feines, moduls_projecte, pesos):
    """Insígnies d'un equip.

    ``membres``: ids de les persones que són a l'equip ara.
    ``feines``: una entrada per tasca finalitzada, amb ``feina`` (un
    ``repartiment.Feina``), ``responsable`` i ``validada_per`` (ids o None) i
    ``moduls`` (conjunt d'ids).
    ``pesos``: el que val cada tasca del projecte (``repartiment.Pesos``).
    """
    ids = list(membres)
    mida = len(ids)
    # Només compta la feina que compta per a algú que és a l'equip ara.
    propies = [t for t in feines if t["feina"].de_membre]

    per_persona = {
        pk: {"credit": 0.0, "tasques": 0, "soles": 0, "moduls": set(), "validades": 0, "validables": 0}
        for pk in ids
    }
    for tasca in propies:
        feina = tasca["feina"]
        for pk in feina.persones:
            dades = per_persona[pk]
            dades["credit"] += feina.part
            dades["tasques"] += 1
            dades["soles"] += 1 if len(feina.persones) == 1 else 0
            dades["moduls"] |= tasca["moduls"]
        # Validacions fetes per membres: les del professorat no compten.
        if tasca["validada_per"] in membres:
            per_persona[tasca["validada_per"]]["validades"] += 1
            for pk in ids:
                if pk != tasca["responsable"]:
                    per_persona[pk]["validables"] += 1

    igual = PartIgual(
        {pk: per_persona[pk]["credit"] for pk in ids}, len(propies), pesos.tasca
    )
    moduls_equip = set().union(*(d["moduls"] for d in per_persona.values())) if ids else set()

    # Tot es mesura quan hi ha, de mitjana, una tasca finalitzada per persona.
    espera = "Encara no compta: {} de {} tasques finalitzades".format(len(propies), mida)

    def mesura(aconseguida, progres):
        if not igual.valorat:
            return {"aconseguida": False, "progres": espera}
        return {"aconseguida": bool(aconseguida), "progres": progres}

    def minim(valors):
        return min(valors) if valors else 0

    def maxim(valors):
        return max(valors) if valors else 0

    credits = [per_persona[pk]["credit"] for pk in ids]
    cobertura = [
        len(per_persona[pk]["moduls"]) / len(moduls_equip) if moduls_equip else 0
        for pk in ids
    ]
    solitari = [
        per_persona[pk]["soles"] / per_persona[pk]["tasques"] if per_persona[pk]["tasques"] else 0
        for pk in ids
    ]

    # Revisions: cadascú, la part que li toca de les tasques que podia validar
    # (les dels altres), perquè ningú no pot validar les seves.
    revisio_ok = True
    pitjor = None
    for pk in ids:
        dades = per_persona[pk]
        toca = dades["validables"] / (mida - 1) if mida > 1 else 0
        cal = max(1, math.ceil(toca - max(1, toca * MARGE))) if dades["validables"] else 0
        if dades["validades"] < cal:
            revisio_ok = False
        if pitjor is None or dades["validades"] - cal < pitjor[0] - pitjor[1]:
            pitjor = (dades["validades"], cal)
    pitjor = pitjor or (0, 0)

    # La comparació tolera l'arrodoniment de sumar parts de tasques.
    resultats = {
        "tothom_tasques": mesura(
            minim(credits) >= igual.minim - 1e-9,
            "Qui menys: {} (mínim {})".format(
                pesos.text(minim(credits)), pesos.text(igual.minim)
            ),
        ),
        "repartida_tasques": mesura(
            maxim(credits) <= igual.maxim + 1e-9,
            "Qui més: {} (màxim {})".format(
                pesos.text(maxim(credits)), pesos.text(igual.maxim)
            ),
        ),
        "polivalents": mesura(
            bool(moduls_equip) and minim(cobertura) >= MIN_COBERTURA_MODULS,
            "Qui menys: {} dels mòduls (cal {})".format(
                _percent(minim(cobertura)), _percent(MIN_COBERTURA_MODULS)
            ),
        ),
        "autonomia": mesura(
            minim(solitari) >= MIN_SOLITARI - 1e-9,
            "Qui menys: {} en solitari (cal {})".format(
                _percent(minim(solitari)), _percent(MIN_SOLITARI)
            ),
        ),
        "tothom_revisa": mesura(
            revisio_ok,
            "Qui menys: {} (mínim {})".format(
                "{} {}".format(pitjor[0], "validació" if pitjor[0] == 1 else "validacions"),
                pitjor[1],
            ),
        ),
    }

    no_disponible = {}
    if mida < 2:
        no_disponible["repartida_tasques"] = "equip"
    if mida < MIN_MEMBRES_REVISIO:
        no_disponible["tothom_revisa"] = "equip_revisio" if mida >= 2 else "equip"
    if moduls_projecte < MIN_MODULS_PROJECTE:
        no_disponible["polivalents"] = "moduls"
    llista = []
    for definicio in DEFINICIONS:
        insignia = dict(definicio)
        motiu = no_disponible.get(definicio["clau"])
        if motiu:
            insignia.update(
                aconseguida=False, progres="", no_disponible=NO_DISPONIBLE[motiu]
            )
        else:
            insignia.update(resultats[definicio["clau"]], no_disponible="")
        llista.append(insignia)
    return llista


def de_tasques(membres, tasques, moduls_projecte, pesos):
    """Insígnies a partir de tasques finalitzades ja llegides.

    ``tasques`` han de portar precarregats ``spec__mp`` i ``colaboradors``.
    """
    feines = [
        {
            "feina": Feina(tasca, membres, pesos.de(tasca.spec_id)),
            "responsable": tasca.responsable_id,
            "validada_per": tasca.validada_per_id,
            "moduls": {mp.pk for mp in tasca.spec.mp.all()},
        }
        for tasca in tasques
    ]
    return calcula(membres, feines, moduls_projecte, pesos)


def de_l_equip(equip, moduls_projecte=None, pesos=None):
    """Llegeix de la base de dades el que cal i calcula les insígnies."""
    if moduls_projecte is None:
        moduls_projecte = len(equip.projecte.mps())
    if pesos is None:
        pesos = Pesos.del_projecte(equip.projecte)
    membres = set(equip.membres.values_list("pk", flat=True))
    tasques = (
        equip.tasques.filter(estat=FINALITZAT, spec__projecte=equip.projecte_id)
        .select_related("spec")
        .prefetch_related("spec__mp", "colaboradors")
    )
    return de_tasques(membres, tasques, moduls_projecte, pesos)
