from pathlib import Path
from tempfile import TemporaryDirectory

from datetime import timedelta
from .reposicoes import calcular_reposicoes, obter_reposicoes
from django.conf import settings
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.forms import modelformset_factory
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.contrib import admin
from django.template.loader import render_to_string
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from .informativo_views import (
    eh_motivo_banco_horas,
    gerar_pdf_informativo,
    normalizar_chave_operacional,
    obter_meta_estacao,
)



from .forms import (
    LancamentoDiarioForm,
    SelecionarQuadroForm,
)
from .models import (
    Colaborador,
    Estacao,
    LancamentoDiario,
    MotivoAusencia,
    QuadroDiario,
    RemanejamentoDiario,
)
from .remanejamentos import (
    PERMISSOES_REMANEJAR, candidatos_remanejamento, lancamentos_operacionais, movimentacoes_quadro,
)


LancamentoFormSet = modelformset_factory(
    LancamentoDiario,
    form=LancamentoDiarioForm,
    extra=0,
    can_delete=False,
    edit_only=True,
)


def verificar_consulta(user):
    if not user.has_perms([
        "operacao.view_quadrodiario",
        "operacao.view_lancamentodiario",
    ]):
        raise PermissionDenied


def sincronizar_dados_cadastrais(quadro):
    """
    Sincroniza os dados cadastrais (nome, matrícula, cargo) dos lançamentos
    com o cadastro do colaborador se o quadro ainda estiver em aberto.
    """
    if quadro.finalizado or quadro.cancelado:
        return

    for lanc in quadro.lancamentos.select_related("colaborador__cargo"):
        colab = lanc.colaborador
        novo_cargo = colab.cargo.nome if colab.cargo_id else ""
        if (
            lanc.nome_registrado != colab.nome
            or lanc.matricula_registrada != colab.matricula
            or lanc.cargo_registrado != novo_cargo
        ):
            lanc.nome_registrado = colab.nome
            lanc.matricula_registrada = colab.matricula
            lanc.cargo_registrado = novo_cargo
            lanc.save(update_fields=[
                "nome_registrado",
                "matricula_registrada",
                "cargo_registrado",
                "atualizado_em",
            ])


def replicar_quadro_ontem(request, data, turno):
    if not request.user.has_perms([
        "operacao.add_quadrodiario",
        "operacao.add_lancamentodiario",
        "operacao.change_lancamentodiario",
    ]):
        raise PermissionDenied

    ontem = data - timedelta(days=1)
    copiados = 0
    pendentes = 0
    with transaction.atomic():
        origem = (
            QuadroDiario.objects.select_for_update()
            .filter(data=ontem, turno=turno, cancelado_em__isnull=True)
            .first()
        )
        if origem is None:
            messages.warning(request, f"Não há quadro de {ontem:%d/%m/%Y} para este turno. Nenhuma cópia foi realizada.")
            return redirect("operacao:selecionar_quadro")

        anteriores = {
            lanc.colaborador_id: lanc
            for lanc in lancamentos_operacionais(origem).exclude(
                colaborador_id__in=origem.remanejamentos_recebidos.values("colaborador_id")
            ).select_related("estacao")
        }
        if not origem.lancamentos.exists():
            messages.warning(request, "O quadro de ontem não tem lançamentos para copiar.")
            return redirect("operacao:selecionar_quadro")

        quadro, _ = QuadroDiario.objects.get_or_create(
            data=data, turno=turno, cancelado_em__isnull=True,
            defaults={"criado_por": request.user},
        )
        quadro = QuadroDiario.objects.select_for_update().get(pk=quadro.pk)
        if quadro.finalizado or quadro.cancelado or quadro.lancamentos.exists():
            messages.warning(request, "A cópia foi bloqueada: o quadro da data selecionada já tem lançamentos ou está encerrado. Nenhum lançamento foi alterado.")
            return redirect("operacao:detalhe_quadro", pk=quadro.pk)

        pessoas = Colaborador.objects.filter(
            ativo=True, turno=turno, data_admissao__lte=data,
        ).exclude(
            pk__in=RemanejamentoDiario.objects.filter(data=data).values("colaborador_id")
        ).select_related("cargo")
        motivo_bh_padrao = next(
            (
                nome
                for nome in MotivoAusencia.objects.filter(ativo=True).values_list("nome", flat=True)
                if eh_motivo_banco_horas(nome)
            ),
            "",
        )
        for pessoa in pessoas:
            anterior = anteriores.get(pessoa.pk)
            dados = {
                "matricula_registrada": pessoa.matricula,
                "nome_registrado": pessoa.nome,
                "cargo_registrado": pessoa.cargo.nome if pessoa.cargo_id else "",
            }
            if anterior is not None:
                if anterior.situacao == LancamentoDiario.Situacao.PRESENTE and (
                    anterior.estacao_id is not None and anterior.estacao.ativa
                ):
                    dados.update(
                        situacao=LancamentoDiario.Situacao.PRESENTE,
                        estacao_id=anterior.estacao_id,
                        estacao_registrada=anterior.estacao.nome,
                        motivo_ausencia="",
                    )
                    copiados += 1
                elif anterior.situacao == LancamentoDiario.Situacao.AUSENTE and anterior.motivo_ausencia:
                    dados.update(
                        situacao=LancamentoDiario.Situacao.AUSENTE,
                        estacao_id=None,
                        estacao_registrada="",
                        motivo_ausencia=anterior.motivo_ausencia,
                    )
                    copiados += 1
                elif anterior.situacao == LancamentoDiario.Situacao.BANCO_HORAS and motivo_bh_padrao:
                    dados.update(
                        situacao=LancamentoDiario.Situacao.AUSENTE,
                        estacao_id=None,
                        estacao_registrada="",
                        motivo_ausencia=motivo_bh_padrao,
                    )
                    copiados += 1
                else:
                    pendentes += 1
            else:
                pendentes += 1
            LancamentoDiario.objects.create(quadro=quadro, colaborador=pessoa, **dados)

    messages.success(request, f"Quadro de {ontem:%d/%m/%Y} replicado para {data:%d/%m/%Y}: {copiados} lançamento(s) copiado(s). Confira os dados de hoje antes de finalizar.")
    if pendentes:
        messages.warning(request, f"{pendentes} colaborador(es) ficaram como Não informado: não estavam no quadro de ontem ou usavam estação desativada.")
    return redirect("operacao:detalhe_quadro", pk=quadro.pk)


@staff_member_required
def selecionar_quadro(request):
    verificar_consulta(request.user)

    pode_escolher_data = (
        request.user.is_superuser
        or request.user.groups.filter(name="Coordenadores").exists()
    )
    form = SelecionarQuadroForm(
        request.POST if request.method == "POST" else None,
        initial={"data": timezone.localdate()},
        pode_escolher_data=pode_escolher_data,
    )

    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data["data"]
        turno = form.cleaned_data["turno"]
        if request.POST.get("acao") == "replicar_ontem":
            return replicar_quadro_ontem(request, data, turno)
        adicionados = 0

        with transaction.atomic():
            quadro = (
                QuadroDiario.objects
                .select_for_update()
                .filter(data=data, turno=turno, cancelado_em__isnull=True)
                .first()
            )

            if quadro is None:
                if not request.user.has_perms([
                    "operacao.add_quadrodiario",
                    "operacao.add_lancamentodiario",
                ]):
                    raise PermissionDenied

                quadro, _ = QuadroDiario.objects.get_or_create(
                    data=data,
                    turno=turno,
                    cancelado_em__isnull=True,
                    defaults={"criado_por": request.user},
                )

                # Também bloqueia o quadro caso outra requisição
                # tenha acabado de criá-lo.
                quadro = (
                    QuadroDiario.objects
                    .select_for_update()
                    .get(pk=quadro.pk)
                )

            # Quadros finalizados permanecem intactos.
            if (
                not quadro.finalizado
                and not quadro.cancelado
                and request.user.has_perm(
                    "operacao.add_lancamentodiario"
                )
            ):
                sincronizar_dados_cadastrais(quadro)

                colaboradores = (
                    Colaborador.objects
                    .filter(
                        ativo=True,
                        turno=turno,
                        data_admissao__lte=data,
                    )
                    .exclude(
                        pk__in=quadro.lancamentos.values(
                            "colaborador_id"
                        )
                    )
                    .exclude(pk__in=RemanejamentoDiario.objects.filter(data=data).values("colaborador_id"))
                    .select_related("cargo")
                )

                for pessoa in colaboradores:
                    _, criado = (
                        LancamentoDiario.objects.get_or_create(
                            quadro=quadro,
                            colaborador=pessoa,
                            defaults={
                                "matricula_registrada": pessoa.matricula,
                                "nome_registrado": pessoa.nome,
                                "cargo_registrado": (
                                    pessoa.cargo.nome
                                    if pessoa.cargo_id
                                    else ""
                                ),
                            },
                        )
                    )

                    if criado:
                        adicionados += 1

        if adicionados:
            messages.success(
                request,
                f"{adicionados} colaborador(es) "
                "adicionado(s) ao quadro.",
            )

        return redirect(
            "operacao:detalhe_quadro",
            pk=quadro.pk,
        )

    return render(
        request,
        "operacao/selecionar_quadro.html",
        {
            **admin.site.each_context(request),
            "is_nav_sidebar_enabled": False,

            "form": form,
            "pode_escolher_data": pode_escolher_data,
            "ontem": (
                form.cleaned_data["data"] - timedelta(days=1)
                if form.is_bound and form.is_valid()
                else timezone.localdate() - timedelta(days=1)
            ),
            "pode_replicar": request.user.has_perms([
                "operacao.add_quadrodiario",
                "operacao.add_lancamentodiario",
                "operacao.change_lancamentodiario",
            ]),
        },
    )




def calcular_resumo_quadro(quadro):
    # Consulta independente dos formulários: nunca inclui alterações não salvas.
    linhas = list(lancamentos_operacionais(quadro).values(
        "situacao",
        "estacao_id",
        "estacao_registrada",
        "estacao__nome",
        "motivo_ausencia",
        "nome_registrado",
        "colaborador__nome",
    ))
    situacoes = LancamentoDiario.Situacao
    total = len(linhas)
    contagens = {valor: 0 for valor in situacoes.values}

    estacoes = {}
    for est in Estacao.objects.filter(ativa=True).order_by("nome"):
        chave_est = est.nome.casefold()
        estacoes[chave_est] = {
            "nome": est.nome,
            "presentes": 0,
        }

    motivos_ausencia = {}
    banco_horas_por_motivo = 0
    lista_ausentes = []
    lista_banco_horas = []

    for linha in linhas:
        situacao = linha["situacao"]
        contagens[situacao] = contagens.get(situacao, 0) + 1
        nome_pessoa = (linha["nome_registrado"] or linha["colaborador__nome"] or "Colaborador").strip()
        if situacao == situacoes.PRESENTE:
            nome = (linha["estacao_registrada"] or linha["estacao__nome"] or "Sem estação").strip()
            chave_est = nome.casefold()
            if chave_est not in estacoes:
                estacoes[chave_est] = {
                    "nome": nome,
                    "presentes": 0,
                }
            estacoes[chave_est]["presentes"] += 1
        elif situacao == situacoes.AUSENTE:
            motivo = (linha["motivo_ausencia"] or "").strip() or "Não informado"
            motivos_ausencia[motivo] = motivos_ausencia.get(motivo, 0) + 1
            lista_ausentes.append({"nome": nome_pessoa, "motivo": motivo})
            if eh_motivo_banco_horas(motivo):
                banco_horas_por_motivo += 1
                lista_banco_horas.append({"nome": nome_pessoa, "motivo": motivo})
        elif situacao == situacoes.BANCO_HORAS:
            lista_banco_horas.append({"nome": nome_pessoa, "motivo": "Banco de horas"})

    presentes_separacao = sum(
        grupo["presentes"]
        for grupo in estacoes.values()
        if normalizar_chave_operacional(grupo["nome"]).startswith("separacao")
    )

    presentes = contagens[situacoes.PRESENTE]
    for grupo in estacoes.values():
        meta, regra = obter_meta_estacao(grupo["nome"], presentes_separacao)
        grupo["meta"] = meta
        grupo["regra"] = regra
        if meta is None:
            grupo["saldo"] = None
            grupo["status_rotulo"] = "—"
            grupo["status_tipo"] = "sem_meta"
        else:
            saldo = grupo["presentes"] - meta
            grupo["saldo"] = saldo
            if saldo == 0:
                grupo["status_rotulo"] = "OK"
                grupo["status_tipo"] = "ok"
            elif saldo < 0:
                faltam = abs(saldo)
                grupo["status_rotulo"] = (
                    f"{saldo} (Falta 1)" if faltam == 1 else f"{saldo} (Faltam {faltam})"
                )
                grupo["status_tipo"] = "falta"
            else:
                grupo["status_rotulo"] = f"+{saldo}"
                grupo["status_tipo"] = "acima"
        grupo["percentual_presentes"] = (
            grupo["presentes"] * 100 / presentes if presentes else 0
        )

    indicadores = []
    for valor, rotulo in situacoes.choices:
        quantidade = contagens[valor]
        if valor == situacoes.BANCO_HORAS and quantidade == 0:
            continue
        indicadores.append({
            "rotulo": rotulo, "quantidade": quantidade,
            "percentual": quantidade * 100 / total if total else 0,
        })

    por_motivo = [
        {"motivo": m, "quantidade": q}
        for m, q in sorted(motivos_ausencia.items(), key=lambda item: (-item[1], item[0].casefold()))
    ]
    banco_horas_total = banco_horas_por_motivo + contagens.get(situacoes.BANCO_HORAS, 0)

    return {
        "total": total,
        "indicadores": indicadores,
        "reposicoes": obter_reposicoes(quadro),
        "estacoes": sorted(estacoes.values(), key=lambda item: item["nome"].casefold()),
        "ausentes_resumo": {
            "total": contagens[situacoes.AUSENTE],
            "por_motivo": por_motivo,
            "colaboradores": sorted(lista_ausentes, key=lambda item: item["nome"].casefold()),
        },
        "banco_horas_resumo": {
            "total": banco_horas_total,
            "colaboradores": sorted(lista_banco_horas, key=lambda item: item["nome"].casefold()),
        },
    }


def contexto_remanejamento(request, quadro, permitido):
    if not permitido or quadro.finalizado or quadro.cancelado:
        return {}
    busca = request.GET.get("buscar_remanejamento", "").strip()[:150]
    candidatos = []
    if busca:
        candidatos = list(candidatos_remanejamento(quadro).filter(
            Q(colaborador__nome__icontains=busca) | Q(colaborador__matricula__icontains=busca)
        ).select_related("quadro__turno", "colaborador").order_by("colaborador__nome", "pk")[:31])
    return {
        "pode_remanejar": True, "busca_remanejamento": busca,
        "candidatos_remanejamento": candidatos[:30], "mais_candidatos": len(candidatos) > 30,
        "estacoes_remanejamento": Estacao.objects.filter(ativa=True) if candidatos else (),
    }


def salvar_remanejamento(request, pk):
    quadro_ref = get_object_or_404(QuadroDiario, pk=pk)
    resposta = redirect("operacao:detalhe_quadro", pk=pk)
    resposta["Location"] += "#remanejamentos"
    desfazer = request.POST.get("acao") == "desfazer_remanejamento"
    try:
        with transaction.atomic():
            quadros = {q.pk: q for q in QuadroDiario.objects.select_for_update().filter(
                data=quadro_ref.data, cancelado_em__isnull=True,
            ).order_by("pk")}
            destino = quadros.get(pk)
            if not destino or destino.finalizado:
                raise ValidationError("O quadro de destino deve estar em aberto. Se estiver finalizado, solicite a reabertura.")

            if desfazer:
                movimento = destino.remanejamentos_recebidos.filter(pk=ler_id_remanejamento(request, "movimento")).first()
                if not movimento:
                    raise ValidationError("Não há remanejamento para desfazer neste quadro.")
                origem = quadros.get(movimento.origem_id)
                if not origem or origem.finalizado:
                    raise ValidationError("Reabra o quadro de origem antes de desfazer o remanejamento.")
                origem.lancamentos.filter(colaborador_id=movimento.colaborador_id).update(
                    **movimento.lancamento_anterior, atualizado_em=timezone.now(),
                )
                destino.lancamentos.filter(colaborador_id=movimento.colaborador_id).delete()
                movimento.delete()
            else:
                anterior = LancamentoDiario.objects.filter(
                    pk=ler_id_remanejamento(request, "lancamento_origem"), quadro__data=destino.data,
                ).first()
                if not anterior:
                    raise ValidationError("Lançamento de origem indisponível nesta data.")
                origem = quadros.get(anterior.quadro_id)
                if not origem or origem.finalizado:
                    raise ValidationError("Abra ou reabra o quadro de origem antes de remanejar.")
                pessoa = Colaborador.objects.select_for_update().get(pk=anterior.colaborador_id)
                if not candidatos_remanejamento(destino).filter(pk=anterior.pk).exists():
                    raise ValidationError("O colaborador não está disponível ou já foi remanejado nesta data.")
                if LancamentoDiario.objects.filter(quadro_id__in=quadros, colaborador=pessoa).exclude(
                    quadro=origem
                ).exists():
                    raise ValidationError("O colaborador já consta em outro quadro desta data. Confira os lançamentos antes da troca.")
                estacao = Estacao.objects.filter(pk=ler_id_remanejamento(request, "estacao"), ativa=True).first()
                if not estacao:
                    raise ValidationError("Escolha uma estação ativa no turno de destino.")
                RemanejamentoDiario.objects.create(
                    data=destino.data, origem=origem, destino=destino, colaborador=pessoa,
                    nome_registrado=pessoa.nome, criado_por=request.user,
                    lancamento_anterior={
                        "situacao": anterior.situacao, "estacao_id": anterior.estacao_id,
                        "estacao_registrada": anterior.estacao_registrada, "motivo_ausencia": anterior.motivo_ausencia,
                    },
                )
                # Não deixar presença ou falta na origem para relatórios que consultam o lançamento bruto.
                anterior.situacao = LancamentoDiario.Situacao.PENDENTE
                anterior.estacao = None
                anterior.estacao_registrada = anterior.motivo_ausencia = ""
                anterior.save(update_fields=["situacao", "estacao", "estacao_registrada", "motivo_ausencia", "atualizado_em"])
                LancamentoDiario.objects.create(
                    quadro=destino, colaborador=pessoa, matricula_registrada=pessoa.matricula,
                    nome_registrado=pessoa.nome, cargo_registrado=pessoa.cargo.nome if pessoa.cargo_id else "",
                    situacao=LancamentoDiario.Situacao.PRESENTE, estacao=estacao, estacao_registrada=estacao.nome,
                )
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    except IntegrityError:
        messages.error(request, "Não foi possível registrar a alteração. Recarregue os quadros e tente novamente.")
    else:
        messages.success(request, "Remanejamento desfeito." if desfazer else "Colaborador remanejado apenas nesta data.")
    return resposta


def ler_id_remanejamento(request, campo):
    valor = request.POST.get(campo, "")
    if not (valor.isascii() and valor.isdecimal() and 0 < len(valor) <= 18 and int(valor) > 0):
        raise ValidationError("Selecione uma opção válida para continuar.")
    return int(valor)


@staff_member_required
def detalhe_quadro(request, pk):
    verificar_consulta(request.user)

    pode_remanejar = request.user.has_perms(PERMISSOES_REMANEJAR)
    if request.method == "POST" and request.POST.get("acao") in {"remanejar", "desfazer_remanejamento"}:
        if not pode_remanejar:
            raise PermissionDenied
        return salvar_remanejamento(request, pk)

    pode_editar = request.user.has_perm(
        "operacao.change_lancamentodiario"
    )

    if request.method == "POST" and not pode_editar:
        raise PermissionDenied

    finalizar = (
        request.method == "POST"
        and request.POST.get("acao") == "finalizar"
    )
    pode_finalizar = pode_editar and (
        request.user.has_perm("operacao.finalizar_quadrodiario")
        or request.user.has_perm("operacao.change_quadrodiario")
    )
    if finalizar and not pode_finalizar:
        raise PermissionDenied

    with transaction.atomic():
        quadros = QuadroDiario.objects.all()

        # Serializa as gravações feitas por esta tela.
        if request.method == "POST":
            quadros = quadros.select_for_update()

        quadro = get_object_or_404(quadros, pk=pk)

        if request.method == "POST" and (quadro.finalizado or quadro.cancelado):
            messages.error(
                request,
                "Este quadro está finalizado ou cancelado e não pode ser editado.",
            )
            return redirect(
                "operacao:detalhe_quadro",
                pk=quadro.pk,
            )

        if (
            request.method == "GET"
            and not quadro.finalizado
            and not quadro.cancelado
            and pode_editar
        ):
            sincronizar_dados_cadastrais(quadro)

        lancamentos = (
            lancamentos_operacionais(quadro)
            .select_related("estacao")
            .order_by("nome_registrado")
        )

        formset = LancamentoFormSet(
            request.POST if request.method == "POST" else None,
            queryset=lancamentos,
            prefix="equipe",
        )

        if request.method == "POST":
            valido = formset.is_valid()
            # Exige todas as linhas do quadro, sem IDs repetidos ou externos.
            ids_esperados = set(lancamentos.values_list("pk", flat=True))
            ids_recebidos = [
                f.cleaned_data.get("id").pk
                for f in formset.forms
                if f.cleaned_data.get("id") is not None
            ]
            completo = (
                len(ids_recebidos) == len(ids_esperados)
                and set(ids_recebidos) == ids_esperados
                and formset.total_form_count() == len(ids_esperados)
                and formset.initial_form_count() == len(ids_esperados)
            )
            if not completo:
                valido = False
                messages.error(request, "A lista de colaboradores mudou ou está incompleta. Recarregue o quadro.")

            if finalizar and valido:
                if not ids_esperados and not quadro.remanejamentos_enviados.exists():
                    valido = False
                    messages.error(request, "Não é possível finalizar um quadro vazio.")
                for formulario in formset.forms:
                    dados = formulario.cleaned_data
                    sit = dados.get("situacao")
                    if sit == LancamentoDiario.Situacao.PENDENTE:
                        formulario.add_error("situacao", "Defina a situação antes de finalizar.")
                        valido = False
                    elif sit == LancamentoDiario.Situacao.BANCO_HORAS:
                        formulario.add_error(
                            "situacao",
                            "Marque Ausente e informe Banco de horas no motivo da ausência.",
                        )
                        valido = False
                    elif sit == LancamentoDiario.Situacao.PRESENTE and not dados.get("estacao"):
                        formulario.add_error("estacao", "Informe a estação do colaborador presente.")
                        valido = False
                    elif sit == LancamentoDiario.Situacao.AUSENTE and not dados.get("motivo_ausencia"):
                        formulario.add_error("motivo_ausencia", "Informe o motivo da ausência.")
                        valido = False

            if valido:
                formset.save()
                if finalizar:
                    quadro.reposicoes_registradas = calcular_reposicoes(quadro)
                    quadro.finalizado_em = timezone.now()
                    quadro.finalizado_por = request.user
                    quadro.save(update_fields=["finalizado_em", "finalizado_por", "reposicoes_registradas"])
                messages.success(
                    request,
                    "Quadro finalizado com sucesso. Disponível somente para consulta."
                    if finalizar else "Alterações salvas com sucesso.",
                )
                resposta = redirect("operacao:detalhe_quadro", pk=quadro.pk)
                if not finalizar:
                    resposta["Location"] += "?filtros=1#form-quadro"
                return resposta

            messages.error(
                request,
                "Não foi possível finalizar. Confira os campos indicados. Nenhuma alteração foi salva."
                if finalizar else "Não foi possível salvar. Confira os campos indicados.",
            )

        return render(
            request,
            "operacao/detalhe_quadro.html",
            {
                **admin.site.each_context(request),
                "is_nav_sidebar_enabled": False,
                "quadro": quadro,

                "resumo": calcular_resumo_quadro(quadro),
                "reposicoes": obter_reposicoes(quadro),
                "pode_finalizar": pode_finalizar and not quadro.finalizado and not quadro.cancelado,
                "formset": formset,
                "movimentacoes": movimentacoes_quadro(quadro),
                **contexto_remanejamento(request, quadro, pode_remanejar),
                "mostrar_filtros": True,
                "pode_editar": (
                    pode_editar and not quadro.finalizado and not quadro.cancelado
                ),
            },
        )
    
@never_cache
@staff_member_required
@require_POST
def enviar_email_quadro(request, pk):
    verificar_consulta(request.user)
    if not (
        request.user.has_perm("operacao.enviar_informativo_quadro")
        or request.user.has_perm("operacao.change_quadrodiario")
    ):
        raise PermissionDenied

    quadro = get_object_or_404(QuadroDiario, pk=pk)
    rota = (
        "operacao:informativo_quadro"
        if request.POST.get("origem") == "informativo" and not quadro.cancelado
        else "operacao:detalhe_quadro"
    )
    destino = redirect(rota, pk=pk)
    if quadro.cancelado or not quadro.finalizado:
        messages.error(request, "O envio exige um quadro finalizado e não cancelado.")
        return destino

    modo = request.POST.get("modo")
    if modo not in {"enviar", "rascunho"}:
        messages.error(request, "Escolha entre enviar agora e abrir um rascunho.")
        return destino

    def ler_destinatarios(campo):
        partes = request.POST.get(campo, "").replace(",", ";").split(";")
        enderecos = [parte.strip() for parte in partes if parte.strip()]
        for endereco in enderecos:
            validate_email(endereco)
        return "; ".join(enderecos)

    try:
        para = ler_destinatarios("para")
        cc = ler_destinatarios("cc")
    except ValidationError:
        messages.error(request, "Confira os endereços em Para e CC.")
        return destino
    if not para:
        messages.error(request, "Informe pelo menos um e-mail no campo Para.")
        return destino

    remetente = (
        getattr(settings, "GESTAO_TURNOS_OUTLOOK_REMETENTE", "")
        or "indicadores.log@hypera.com.br"
    ).strip()
    try:
        validate_email(remetente)
    except ValidationError:
        messages.error(
            request,
            "Configure um remetente válido para o Outlook. Nenhum e-mail foi enviado ou salvo.",
        )
        return destino

    try:
        import pythoncom
        import win32com.client
    except ImportError:
        messages.error(request, "Não foi possível importar o pywin32 nesta .venv.")
        return destino

    html_corpo = render_to_string(
        "operacao/email_resumo_quadro.html",
        {"quadro": quadro, "resumo": calcular_resumo_quadro(quadro), "reposicoes": obter_reposicoes(quadro),
         "movimentacoes": movimentacoes_quadro(quadro)},
        request=request,
    )
    assunto = f"Resumo do Turno - {quadro.data:%d/%m/%Y} - {quadro.turno}"
    nome_pdf = f"Informativo_Turno_{quadro.data:%Y-%m-%d}_Quadro_{quadro.pk}.pdf"

    with TemporaryDirectory(prefix="gestao_turnos_") as pasta:
        pdf = Path(pasta) / nome_pdf
        try:
            gerar_pdf_informativo(request, quadro, pdf)
        except ImportError:
            messages.error(request, "PDF não gerado: instale o Playwright na .venv. Nada foi enviado.")
            return destino
        except Exception:
            import traceback
            traceback.print_exc()

            messages.error(
                request,
                "Não foi possível gerar o PDF. Confira a instalação do Chromium do Playwright. Nada foi enviado.",
            )
            return destino

        atual = get_object_or_404(QuadroDiario, pk=pk)
        if atual.cancelado or not atual.finalizado or atual.finalizado_em != quadro.finalizado_em:
            messages.error(request, "O quadro mudou durante a geração do PDF. Nada foi enviado.")
            return destino

        inicializado = rascunho_salvo = envio_iniciado = False
        outlook = mail = None
        try:
            pythoncom.CoInitializeEx(pythoncom.COINIT_APARTMENTTHREADED)
            inicializado = True
            outlook = win32com.client.Dispatch("Outlook.Application")
            mail = outlook.CreateItem(0)
            try:
                mail.SentOnBehalfOfName = remetente
            except pythoncom.com_error:
                messages.error(
                    request,
                    "O Outlook não aceitou o remetente configurado. Nenhum e-mail foi enviado ou salvo.",
                )
                return destino
            mail.To = para
            if cc:
                mail.CC = cc
            mail.Subject = assunto
            mail.HTMLBody = html_corpo
            anexo = mail.Attachments.Add(str(pdf), 1)  # olByValue
            if anexo is None or mail.Attachments.Count < 1:
                messages.error(request, "O Outlook não confirmou o anexo PDF. Nada foi enviado.")
                return destino
            anexo = None

            if modo == "rascunho":
                mail.Save()
                rascunho_salvo = True
                mail.Display(False)
                messages.success(request, "Rascunho com PDF salvo e aberto no Outlook.")
            else:
                envio_iniciado = True
                mail.Send()
                messages.success(request, "E-mail com PDF encaminhado ao Outlook para envio.")
        except pythoncom.com_error:
            if rascunho_salvo:
                messages.warning(request, "O rascunho com PDF foi salvo, mas não abriu. Confira em Rascunhos.")
            elif envio_iniciado:
                messages.error(request, "Outlook não confirmou o envio. Confira Caixa de Saída e Itens Enviados antes de tentar novamente.")
            else:
                messages.error(request, "Não foi possível preparar o e-mail com PDF no Outlook. Nada foi enviado.")
        finally:
            mail = outlook = None
            if inicializado:
                pythoncom.CoUninitialize()

    return destino
