from pathlib import Path

from django.contrib import admin
from django.contrib.staticfiles import finders
from django.template.loader import render_to_string
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from .models import LancamentoDiario, QuadroDiario
from .reposicoes import obter_reposicoes
from .remanejamentos import lancamentos_operacionais, movimentacoes_quadro


@staff_member_required
@require_safe
def informativo_quadro(request, pk):
    if not request.user.has_perms(["operacao.view_quadrodiario", "operacao.view_lancamentodiario"]):
        raise PermissionDenied
    quadro = get_object_or_404(QuadroDiario.objects.select_related("turno"), pk=pk)
    if getattr(quadro, "cancelado_em", None) or getattr(quadro, "cancelado", False):
        raise Http404("Quadro cancelado: informativo indisponível.")
    return render(request, "operacao/informativo_quadro.html", contexto_informativo(request, quadro))


def contexto_informativo(request, quadro):
    linhas = list(lancamentos_operacionais(quadro).select_related("estacao").order_by("nome_registrado", "pk"))
    situacoes = LancamentoDiario.Situacao
    contagens = {valor: 0 for valor in situacoes.values}
    grupos = {}
    ausentes, banco_horas, pendentes = [], [], []
    for linha in linhas:
        contagens[linha.situacao] = contagens.get(linha.situacao, 0) + 1
        if linha.situacao == situacoes.PRESENTE:
            nome = linha.estacao_registrada or (linha.estacao.nome if linha.estacao_id else "Sem estação")
            chave = (linha.estacao_id, nome)
            grupos.setdefault(chave, {"nome": nome, "pessoas": []})["pessoas"].append(linha)
        elif linha.situacao == situacoes.AUSENTE:
            ausentes.append(linha)
        elif linha.situacao == situacoes.BANCO_HORAS:
            banco_horas.append(linha)
        elif linha.situacao == situacoes.PENDENTE:
            pendentes.append(linha)
    total = len(linhas)
    indicadores = [
        {
            "rotulo": rotulo,
            "quantidade": contagens[valor],
            "percentual": contagens[valor] * 100 / total if total else 0,
        }
        for valor, rotulo in situacoes.choices
    ]
    return {
        **admin.site.each_context(request),
        "is_nav_sidebar_enabled": False,
        "reposicoes": obter_reposicoes(quadro),
        "quadro": quadro,
        "total": total,
        "indicadores": indicadores,
        "estacoes": sorted(grupos.values(), key=lambda g: g["nome"].casefold()),
        "ausentes": ausentes,
        "banco_horas": banco_horas,
        "pendentes": pendentes,
        "movimentacoes": movimentacoes_quadro(quadro),
    }


def gerar_pdf_informativo(request, quadro, destino):
    """Usa o template do informativo sem navegar no Django nem copiar cookies."""
    from playwright.sync_api import sync_playwright

    html = render_to_string(
        "operacao/informativo_quadro.html",
        contexto_informativo(request, quadro),
        request=request,
    )
    url_documento = "https://informativo.invalid/"

    def servir_localmente(route):
        req = route.request
        if req.resource_type == "document" and req.url == url_documento:
            route.fulfill(body=html, content_type="text/html; charset=utf-8")
            return
        if req.resource_type == "stylesheet":
            caminho = req.url.split("?", 1)[0]
            _, separador, nome = caminho.rpartition("/admin/css/")
            if separador and nome.endswith(".css") and "/" not in nome:
                css = finders.find(f"admin/css/{nome}")
                if css:
                    route.fulfill(path=css, content_type="text/css; charset=utf-8")
                    return
        route.abort()

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, timeout=15000)
        try:
            page = browser.new_page(java_script_enabled=False, service_workers="block")
            page.route("**/*", servir_localmente)
            page.goto(url_documento, wait_until="load", timeout=15000)
            page.pdf(path=str(destino), prefer_css_page_size=True, print_background=True)
        finally:
            browser.close()

    arquivo = Path(destino)
    with arquivo.open("rb") as pdf:
        if pdf.read(5) != b"%PDF-":
            raise ValueError("O Chromium não gerou um PDF válido.")
