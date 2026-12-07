from django import forms
from django.db.models import Q
from django.utils import timezone


from .models import Estacao, LancamentoDiario, MotivoAusencia, Turno


class SelecionarQuadroForm(forms.Form):
    data = forms.DateField(
        label="Data",
        widget=forms.DateInput(
            attrs={"type": "date"},
            format="%Y-%m-%d",
        ),
        input_formats=["%Y-%m-%d"],
    )

    turno = forms.ModelChoiceField(
        label="Turno",
        queryset=Turno.objects.filter(ativo=True),
        empty_label="Selecione um turno",
    )

    def __init__(self, *args, pode_escolher_data=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["data"].disabled = not pode_escolher_data
        self.initial["data"] = timezone.localdate()

class SiglaRadioSelect(forms.RadioSelect):
    """Rádios que levam a sigla cadastrada no admin em data-sigla."""

    def __init__(self, *args, siglas=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.siglas = siglas or {}

    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        option = super().create_option(
            name, value, label, selected, index, subindex=subindex, attrs=attrs
        )
        chave = getattr(value, "value", value)
        sigla = self.siglas.get(chave)
        if sigla:
            option["attrs"]["data-sigla"] = sigla
        return option


class LancamentoDiarioForm(forms.ModelForm):
    motivo_ausencia = forms.ChoiceField(
        label="Motivo da ausência",
        required=False,
        choices=[],
        widget=forms.Select(attrs={
            "style": "max-width: 280px;",
        }),
    )

    class Meta:
        model = LancamentoDiario
        fields = [
            "situacao",
            "estacao",
            "motivo_ausencia",
        ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        # Situação apenas com Presente e Ausente (mantendo Pendente oculto e legado se já gravado).
        opcoes_situacao = [
            (valor, rotulo)
            for valor, rotulo in self.fields["situacao"].choices
            if valor != LancamentoDiario.Situacao.BANCO_HORAS
            or self.instance.situacao == LancamentoDiario.Situacao.BANCO_HORAS
        ]
        self.fields["situacao"].choices = opcoes_situacao
        self.fields["situacao"].widget = forms.RadioSelect(
            choices=opcoes_situacao
        )

        motivos = list(
            MotivoAusencia.objects
            .filter(ativo=True)
            .order_by("nome")
            .values_list("nome", "sigla")
        )
        nomes = [nome for nome, _ in motivos]
        siglas_motivo = {nome: sigla for nome, sigla in motivos if sigla}
        self.fields["motivo_ausencia"].widget = SiglaRadioSelect(
            siglas=siglas_motivo
        )

        motivo_registrado = self.instance.motivo_ausencia

        opcoes = [("", "Nenhum")]
        opcoes.extend((nome, nome) for nome in nomes)

        if motivo_registrado and motivo_registrado not in nomes:
            opcoes.append((
                motivo_registrado,
                f"{motivo_registrado} (já registrado)",
            ))

        self.fields["motivo_ausencia"].choices = opcoes

        # Mostra estações ativas e mantém disponível a estação
        # já utilizada neste lançamento, mesmo se foi desativada.
        self.fields["estacao"].queryset = (
            Estacao.objects.filter(
                Q(ativa=True)
                | Q(pk=self.instance.estacao_id)
            )
            .distinct()
            .order_by("nome")
        )
        self.fields["estacao"].empty_label = "Nenhuma"
        siglas_estacao = {
            pk: sigla
            for pk, sigla in (
                self.fields["estacao"].queryset.values_list("pk", "sigla")
            )
            if sigla
        }
        self.fields["estacao"].widget = SiglaRadioSelect(
            siglas=siglas_estacao
        )
        self.fields["estacao"].widget.choices = self.fields["estacao"].choices

    def clean(self):
        dados = super().clean()

        situacao = dados.get("situacao")
        estacao = dados.get("estacao")

        if situacao == LancamentoDiario.Situacao.PRESENTE:
            dados["motivo_ausencia"] = ""
            if not estacao:
                self.add_error(
                    "estacao",
                    "Selecione a estação do dia.",
                )
        elif situacao == LancamentoDiario.Situacao.AUSENTE:
            dados["estacao"] = None
            if not dados.get("motivo_ausencia"):
                self.add_error(
                    "motivo_ausencia",
                    "Selecione o motivo da ausência.",
                )
        else:
            dados["motivo_ausencia"] = ""
            dados["estacao"] = None

        return dados

    def save(self, commit=True):
        lancamento = super().save(commit=False)

        # Preserva o nome histórico se a estação não mudou.
        estacao_mudou = "estacao" in self.changed_data

        if not lancamento.estacao_id:
            lancamento.estacao_registrada = ""
        elif estacao_mudou or not lancamento.estacao_registrada:
            lancamento.estacao_registrada = (
                lancamento.estacao.nome
            )

        if commit:
            lancamento.save()

        return lancamento
