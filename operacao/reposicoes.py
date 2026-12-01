from django.db.models import Count
from .models import Colaborador, QuadroPrevisto


def calcular_reposicoes(quadro):
    # Saldo atual de cadastros; não reconstrói vínculos históricos.
    ativos = dict(Colaborador.objects.filter(
        ativo=True, turno_id=quadro.turno_id,
        data_admissao__lte=quadro.data,
    ).values("cargo_id").annotate(n=Count("pk")).values_list("cargo_id", "n"))
    linhas = []
    for previsto in QuadroPrevisto.objects.filter(turno_id=quadro.turno_id).select_related("cargo").order_by("cargo__nome"):
        preenchidos = ativos.get(previsto.cargo_id, 0)
        linhas.append({"cargo_id": previsto.cargo_id, "cargo": previsto.cargo.nome,
                       "previsto": previsto.quantidade, "ativos": preenchidos,
                       "quantidade": max(previsto.quantidade - preenchidos, 0)})
    return {"linhas": linhas, "total": sum(l["quantidade"] for l in linhas)}


def obter_reposicoes(quadro):
    if quadro.finalizado:
        return quadro.reposicoes_registradas
    return calcular_reposicoes(quadro)
