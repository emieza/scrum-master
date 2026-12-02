"""Com es compta la feina d'un equip.

Les estadístiques i les insígnies fan servir aquestes regles, de manera que
sempre coincideixen:

  - cada tasca (spec) VAL les seves hores estimades. Una spec sense hores val
    la mitjana de les specs del projecte que sí que en tenen, i en un projecte
    sense cap hora estimada cada tasca val 1;
  - una tasca finalitzada COMPTA PER a la persona responsable. Si ja no és a
    l'equip compta per als exmembres, i si no en té (l'ha finalitzada el
    professorat) compta per al professorat;
  - HI HAN TREBALLAT la persona responsable i les col·laboradores que són a
    l'equip;
  - el que val una tasca finalitzada es reparteix a parts iguals entre les
    persones que hi han treballat. El que té cada persona és el seu CRÈDIT, i
    els crèdits d'un equip sumen el que valen les tasques que han finalitzat
    els seus membres;
  - la PART IGUAL és aquesta suma dividida entre les persones de l'equip. Les
    tasques són senceres i els equips petits, així que una persona està
    «equilibrada» dins d'un marge del 20% de la part igual i mai de menys del
    que val una tasca mitjana, i ningú amb menys de mitja tasca ho està.
    Ningú no es valora fins que hi ha, de mitjana, una tasca finalitzada per
    persona.
"""

from .models import TascaEquip

MARGE = 0.20
PROFESSORAT = "professorat"
EXMEMBRES = "exmembres"


def numero(valor):
    """Un número amb un decimal com a màxim, a la catalana (1,5)."""
    return "{:g}".format(round(valor, 1)).replace(".", ",")


class Pesos:
    """El que val cada spec d'un projecte."""

    def __init__(self, specs):
        """``specs``: parelles (id, hores estimades)."""
        hores = {spec_id: (valor or 0) for spec_id, valor in specs}
        estimades = [valor for valor in hores.values() if valor > 0]
        self.en_hores = bool(estimades)
        # El que val una tasca mitjana: la unitat del marge i dels mínims.
        self.tasca = sum(estimades) / len(estimades) if estimades else 1.0
        self._pes = {
            spec_id: (valor if valor > 0 else self.tasca)
            for spec_id, valor in hores.items()
        }

    @classmethod
    def del_projecte(cls, projecte):
        return cls(projecte.specs.values_list("id", "hores_estimades"))

    def de(self, spec_id):
        return self._pes.get(spec_id, self.tasca)

    def __len__(self):
        return len(self._pes)

    @property
    def total(self):
        return sum(self._pes.values())

    def text(self, valor):
        """Una quantitat de feina, amb la seva unitat."""
        if self.en_hores:
            return "{} h".format(numero(valor))
        return "{} {}".format(numero(valor), "tasca" if round(valor, 1) == 1 else "tasques")


class Feina:
    """Una tasca vista des del seu equip."""

    __slots__ = ("compta_per", "persones", "de_membre", "part", "pes")

    def __init__(self, tasca, membres, pes):
        responsable = tasca.responsable_id
        colaboradors = [persona.pk for persona in tasca.colaboradors.all()] if tasca.pk else []
        # Qui hi ha treballat, sense repetir ningú i només gent de l'equip.
        self.persones = [
            pk for pk in dict.fromkeys([responsable] + colaboradors) if pk in membres
        ]
        self.pes = pes
        self.compta_per = None
        if tasca.estat == TascaEquip.FINALITZAT:
            if responsable in membres:
                self.compta_per = responsable
            elif responsable is not None:
                self.compta_per = EXMEMBRES
            else:
                self.compta_per = PROFESSORAT
        self.de_membre = self.compta_per not in (None, EXMEMBRES, PROFESSORAT)
        self.part = pes / len(self.persones) if self.de_membre else 0.0


class PartIgual:
    """La part igual d'uns crèdits, el marge i on queda cada persona."""

    def __init__(self, credits, finalitzades, tasca):
        """``credits``: persona -> crèdit. ``finalitzades``: quantes tasques
        han finalitzat els membres. ``tasca``: el que val una tasca mitjana."""
        self.mida = len(credits)
        self.total = sum(credits.values())
        self.part = self.total / self.mida if self.mida else 0.0
        self.marge = max(tasca, self.part * MARGE)
        self.minim = max(self.part - self.marge, tasca / 2)
        self.maxim = self.part + self.marge
        self.valorat = self.mida > 0 and finalitzades >= self.mida
        self.finalitzades = finalitzades

    def estat(self, credit):
        """``None`` (encara no es valora), "sota", "equilibrat" o "sobre"."""
        if not self.valorat:
            return None
        if credit < self.minim:
            return "sota"
        return "sobre" if credit > self.maxim else "equilibrat"
