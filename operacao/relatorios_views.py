from io import BytesIO

from django.contrib import admin
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count
from django.http import HttpResponse
from django.shortcuts import render
from django.utils import timezone

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from .relatorios import consultar_lancamentos
from .relatorios_forms import FiltroAusenciasForm


def exportar_ausencias(dados, ausencias, indicadores):
    workbook = Workbook()

    resumo = workbook.active
    resumo.title = "Resumo"

    linhas_resumo = [
        ["Relatório de ausências", "Valor"],
        ["Data inicial", dados["data_inicial"]],
        ["Data final", dados["data_final"]],
        ["Turno", str(dados.get("turno") or "Todos")],
        ["Colaborador", str(dados.get("colaborador") or "Todos")],
        ["Cargo contém", dados.get("cargo") or "Todos"],
        ["Motivo contém", dados.get("motivo") or "Todos"],
        ["Participações registradas", indicadores["participacoes"]],
        ["Ausências filtradas", indicadores["ausencias"]],
        ["Colaboradores com ausência", indicadores["colaboradores"]],
        ["Ausências / participações (%)", indicadores["percentual"]],
    ]

    for linha in linhas_resumo:
        resumo.append(linha)

    planilha = workbook.create_sheet("Ausências")
    planilha.append([
        "Data",
        "Turno",
        "Matrícula registrada",
        "Nome registrado",
        "Cargo registrado",
        "Estação registrada",
        "Motivo registrado",
    ])

    for registro in ausencias.iterator(chunk_size=1000):
        planilha.append([
            registro.quadro.data,
            registro.quadro.turno.nome,
            registro.matricula_registrada,
            registro.nome_registrado,
            registro.cargo_registrado,
            registro.estacao_registrada,
            registro.motivo_ausencia,
        ])

    for aba in workbook.worksheets:
        aba.freeze_panes = "A2"

        for celula in aba[1]:
            celula.font = Font(bold=True)

        for linha in aba.iter_rows():
            for celula in linha:
                # Mantém textos como texto, mesmo se começarem com "=".
                # Evita que dados cadastrados sejam tratados como fórmulas.
                if isinstance(celula.value, str):
                    celula.data_type = "s"

        for coluna in range(1, aba.max_column + 1):
            aba.column_dimensions[get_column_letter(coluna)].width = 26

    planilha.auto_filter.ref = planilha.dimensions

    for linha in planilha.iter_rows(min_row=2, max_col=1):
        linha[0].number_format = "dd/mm/yyyy"

    resumo["B2"].number_format = "dd/mm/yyyy"
    resumo["B3"].number_format = "dd/mm/yyyy"
    resumo["B11"].number_format = '0.00"%"'

    arquivo = BytesIO()
    workbook.save(arquivo)

    inicio = dados["data_inicial"].strftime("%Y%m%d")
    fim = dados["data_final"].strftime("%Y%m%d")

    response = HttpResponse(
        arquivo.getvalue(),
        content_type=(
            "application/vnd.openxmlformats-officedocument."
            "spreadsheetml.sheet"
        ),
    )
    response["Content-Disposition"] = (
        f'attachment; filename="ausencias_{inicio}_{fim}.xlsx"'
    )

    return response


@staff_member_required
def relatorio_ausencias(request):
    if not request.user.is_superuser:
        raise PermissionDenied(
            "Este relatório é exclusivo do administrador."
        )


    # Primeira abertura: consulta automaticamente o mês atual.
    parametros = request.GET.copy()

    if not parametros:
        hoje = timezone.localdate()
        parametros["data_inicial"] = hoje.replace(day=1).isoformat()
        parametros["data_final"] = hoje.isoformat()

    form = FiltroAusenciasForm(parametros)

    indicadores = None
    por_motivo = []
    pagina = None

    if form.is_valid():
        lancamentos, ausencias = consultar_lancamentos(
            form.cleaned_data
        )

        participacoes = lancamentos.count()
        total_ausencias = ausencias.count()

        indicadores = {
            "participacoes": participacoes,
            "ausencias": total_ausencias,
            "colaboradores": (
                ausencias.order_by()
                .values("colaborador_id")
                .distinct()
                .count()
            ),
            "percentual": (
                total_ausencias * 100 / participacoes
                if participacoes else 0
            ),
        }

        por_motivo = (
            ausencias.order_by()
            .values("motivo_ausencia")
            .annotate(total=Count("pk"))
            .order_by("-total", "motivo_ausencia")
        )

        detalhes = (
            ausencias.select_related("quadro__turno")
            .order_by(
                "-quadro__data",
                "quadro__turno__entrada",
                "nome_registrado",
                "pk",
            )
        )

        if request.GET.get("exportar") == "excel":
            return exportar_ausencias(
                form.cleaned_data,
                detalhes,
                indicadores,
            )

        pagina = Paginator(detalhes, 50).get_page(
            request.GET.get("page")
        )

    parametros_paginacao = parametros.copy()
    parametros_paginacao.pop("page", None)
    parametros_paginacao.pop("exportar", None)

    contexto = {
        **admin.site.each_context(request),
        "title": "Relatório de ausências",
        "form": form,
        "indicadores": indicadores,
        "por_motivo": por_motivo,
        "pagina": pagina,
        "querystring": parametros_paginacao.urlencode(),
    }

    return render(
        request,
        "operacao/relatorio_ausencias.html",
        contexto,
    )
