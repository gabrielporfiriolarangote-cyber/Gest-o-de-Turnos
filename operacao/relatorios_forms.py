from django import forms
from django.utils import timezone

from .models import Colaborador, Turno


class FiltroAusenciasForm(forms.Form):
    data_inicial = forms.DateField(
        label="Data inicial",
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date"},
        ),
    )

    data_final = forms.DateField(
        label="Data final",
        input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(
            format="%Y-%m-%d",
            attrs={"type": "date"},
        ),
    )

    turno = forms.ModelChoiceField(
        label="Turno",
        queryset=Turno.objects.all(),
        required=False,
        empty_label="Todos os turnos",
    )

    colaborador = forms.ModelChoiceField(
        label="Colaborador",
        queryset=Colaborador.objects.all().order_by("nome", "pk"),
        required=False,
        empty_label="Todos os colaboradores",
    )

    cargo = forms.CharField(
        label="Cargo registrado contém",
        required=False,
        max_length=100,
    )

    motivo = forms.CharField(
        label="Motivo registrado contém",
        required=False,
        max_length=100,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        hoje = timezone.localdate()
        self.initial.setdefault("data_inicial", hoje.replace(day=1))
        self.initial.setdefault("data_final", hoje)

    def clean(self):
        dados = super().clean()

        inicio = dados.get("data_inicial")
        fim = dados.get("data_final")

        if inicio and fim and inicio > fim:
            self.add_error(
                "data_final",
                "A data final não pode ser anterior à data inicial.",
            )

        return dados
