from .models import LancamentoDiario


def consultar_lancamentos(dados):
    """
    Retorna os lançamentos do período e as ausências filtradas.
    Não altera nenhum registro.
    """
    lancamentos = LancamentoDiario.objects.filter(
        quadro__finalizado_em__isnull=False,
        quadro__cancelado_em__isnull=True,
        quadro__data__gte=dados["data_inicial"],
        quadro__data__lte=dados["data_final"],
    )

    turno = dados.get("turno")
    colaborador = dados.get("colaborador")
    cargo = dados.get("cargo")
    motivo = dados.get("motivo")

    if turno:
        lancamentos = lancamentos.filter(quadro__turno=turno)

    if colaborador:
        lancamentos = lancamentos.filter(colaborador=colaborador)

    if cargo:
        lancamentos = lancamentos.filter(
            cargo_registrado__icontains=cargo,
        )

    ausencias = lancamentos.filter(
        situacao=LancamentoDiario.Situacao.AUSENTE,
    )

    if motivo:
        ausencias = ausencias.filter(
            motivo_ausencia__icontains=motivo,
        )

    return lancamentos, ausencias
