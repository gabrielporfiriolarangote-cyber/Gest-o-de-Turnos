from django.db.models import Q

from .models import LancamentoDiario, RemanejamentoDiario


PERMISSOES_REMANEJAR = (
    "operacao.change_quadrodiario",
    "operacao.change_lancamentodiario",
    "operacao.add_lancamentodiario",
)


def lancamentos_operacionais(quadro):
    return quadro.lancamentos.exclude(
        colaborador_id__in=quadro.remanejamentos_enviados.values("colaborador_id")
    )


def movimentacoes_quadro(quadro):
    return RemanejamentoDiario.objects.filter(Q(origem=quadro) | Q(destino=quadro)).select_related(
        "origem__turno", "destino__turno", "colaborador"
    ).order_by("nome_registrado", "pk")


def candidatos_remanejamento(quadro):
    return LancamentoDiario.objects.filter(
        quadro__data=quadro.data, quadro__cancelado_em__isnull=True,
        quadro__finalizado_em__isnull=True, colaborador__ativo=True,
        colaborador__data_admissao__lte=quadro.data,
    ).exclude(quadro__turno_id=quadro.turno_id).exclude(
        colaborador_id__in=quadro.lancamentos.values("colaborador_id")
    ).exclude(
        colaborador_id__in=RemanejamentoDiario.objects.filter(data=quadro.data).values("colaborador_id")
    )
