import math
import unicodedata
from pathlib import Path

from django.conf import settings
from django.contrib import admin
from django.contrib.staticfiles import finders
from django.template.loader import render_to_string
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_safe

from .models import Estacao, LancamentoDiario, QuadroDiario
from .reposicoes import obter_reposicoes
from .remanejamentos import lancamentos_operacionais, movimentacoes_quadro


METAS_FIXAS_ESTACAO_PADRAO = {
    "auto portante": 4,
    "autoportante": 4,
    "embarque": 1,
    "fracionado": 1,
    "gravacao": 8,
    "inversor": 1,
    "inversor de paletes": 1,
    "inversor de palete": 1,
    "lider": 5,
    "lideres": 5,
    "retratil": 4,
    "trilateral": 1,
}


def normalizar_chave_operacional(texto):
    texto = unicodedata.normalize("NFKD", str(texto or ""))
    sem_acentos = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(sem_acentos.lower().split())


def meta_padrao_inicial_estacao(nome_estacao):
    norm = normalizar_chave_operacional(nome_estacao)
    if norm in METAS_FIXAS_ESTACAO_PADRAO:
        return METAS_FIXAS_ESTACAO_PADRAO[norm]
    if norm.startswith("inversor"):
        return METAS_FIXAS_ESTACAO_PADRAO["inversor"]
    if norm.startswith("lider"):
        return METAS_FIXAS_ESTACAO_PADRAO["lider"]
    return None


def eh_motivo_banco_horas(motivo):
    norm = normalizar_chave_operacional(motivo)
    return (
        norm in {"banco de horas", "banco de hora", "banco horas", "bh"}
        or "banco de hora" in norm
        or "banco horas" in norm
    )


SEPARADORES_POR_CONFERENTE_PADRAO = 5
CHAVE_DIVISOR_CONFERENCIA = "__separadores_por_conferente__"


def obter_separadores_por_conferente():
    valor = getattr(
        settings,
        "GESTAO_TURNOS_SEPARADORES_POR_CONFERENTE",
        SEPARADORES_POR_CONFERENTE_PADRAO,
    )
    try:
        return max(int(valor), 1)
    except (TypeError, ValueError):
        return SEPARADORES_POR_CONFERENTE_PADRAO


def mapear_metas_atuais_estacoes():
    """Retorna {chave_normalizada: meta_fixa_ou_None} direto do cadastro de Estação."""
    mapa = {CHAVE_DIVISOR_CONFERENCIA: obter_separadores_por_conferente()}
    for nome, meta_fixa in Estacao.objects.values_list("nome", "meta_fixa"):
        mapa[normalizar_chave_operacional(nome)] = meta_fixa
    return mapa


def obter_mapa_metas_quadro(quadro):
    """Em quadros finalizados usa o snapshot salvo (se existir); em abertos lê do cadastro."""
    registradas = getattr(quadro, "metas_estacoes_registradas", None)
    if quadro.finalizado and isinstance(registradas, dict):
        mapa = {}
        for k, v in registradas.items():
            if k == CHAVE_DIVISOR_CONFERENCIA:
                mapa[CHAVE_DIVISOR_CONFERENCIA] = v
            else:
                mapa[normalizar_chave_operacional(k)] = v
        return mapa
    return mapear_metas_atuais_estacoes()


def obter_meta_estacao(nome_estacao, presentes_separacao, mapa_metas=None):
    norm = normalizar_chave_operacional(nome_estacao)
    if mapa_metas is None:
        mapa_metas = mapear_metas_atuais_estacoes()

    meta_cadastrada = mapa_metas.get(norm)
    if meta_cadastrada is not None:
        return int(meta_cadastrada), ""
    if norm.startswith("conferencia"):
        divisor_salvo = mapa_metas.get(CHAVE_DIVISOR_CONFERENCIA)
        try:
            divisor = max(int(divisor_salvo), 1) if divisor_salvo is not None else obter_separadores_por_conferente()
        except (TypeError, ValueError):
            divisor = obter_separadores_por_conferente()
        meta_conf = math.ceil(presentes_separacao / divisor) if presentes_separacao > 0 else 0
        return meta_conf, f"1 a cada {divisor} sep."
    return None, ""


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
    presentes_separacao = 0

    for linha in linhas:
        contagens[linha.situacao] = contagens.get(linha.situacao, 0) + 1
        if linha.situacao == situacoes.PRESENTE:
            nome = linha.estacao_registrada or (linha.estacao.nome if linha.estacao_id else "Sem estação")
            chave = nome.casefold()
            grupos.setdefault(chave, {"nome": nome, "pessoas": []})["pessoas"].append(linha)
            if normalizar_chave_operacional(nome).startswith("separacao"):
                presentes_separacao += 1
        elif linha.situacao == situacoes.AUSENTE:
            ausentes.append(linha)
        elif linha.situacao == situacoes.BANCO_HORAS:
            banco_horas.append(linha)
        elif linha.situacao == situacoes.PENDENTE:
            pendentes.append(linha)

    mapa_metas = obter_mapa_metas_quadro(quadro)
    estacoes_ordenadas = sorted(grupos.values(), key=lambda g: g["nome"].casefold())
    for grupo in estacoes_ordenadas:
        meta, regra = obter_meta_estacao(grupo["nome"], presentes_separacao, mapa_metas)
        grupo["meta"] = meta
        grupo["regra"] = regra

    total = len(linhas)
    indicadores = []
    for valor, rotulo in situacoes.choices:
        if valor == situacoes.BANCO_HORAS and contagens.get(valor, 0) == 0:
            continue
        if valor == situacoes.PENDENTE and quadro.finalizado:
            continue
        indicadores.append({
            "rotulo": rotulo,
            "quantidade": contagens[valor],
            "percentual": contagens[valor] * 100 / total if total else 0,
        })

    return {
        **admin.site.each_context(request),
        "is_nav_sidebar_enabled": False,
        "reposicoes": obter_reposicoes(quadro),
        "quadro": quadro,
        "total": total,
        "indicadores": indicadores,
        "estacoes": estacoes_ordenadas,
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
