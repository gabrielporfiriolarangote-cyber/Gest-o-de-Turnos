from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.views import LoginView, LogoutView
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_safe

from .models import Colaborador, QuadroDiario
from .views import selecionar_quadro

LOGIN = "operacao:entrar"
QUADRO = ("operacao.view_quadrodiario", "operacao.view_lancamentodiario")
CADASTRO = "operacao.view_colaborador"


class Entrar(LoginView):
    redirect_authenticated_user = True
    template_name = "operacao/portal_entrar.html"
    next_page = reverse_lazy("operacao:inicio")


class Sair(LogoutView):
    next_page = reverse_lazy(LOGIN)


class ColaboradorForm(forms.ModelForm):
    class Meta:
        model = Colaborador
        fields = ("matricula", "nome", "data_admissao", "gestor", "cargo", "turno", "perfil_sap",
                  "cpf", "data_nascimento", "rota", "endereco", "telefone", "telefone2",
                  "tamanho_uniforme", "tamanho_sapato", "data_desligamento", "ativo")
        widgets = {campo: forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"})
                   for campo in ("data_admissao", "data_nascimento", "data_desligamento")}


@never_cache
@login_required(login_url=LOGIN)
@require_safe
def inicio(request):
    if request.user.has_perms(QUADRO):
        if request.user.has_perm("operacao.change_quadrodiario"):
            return redirect("operacao:coordenacao")
        quadros = list(QuadroDiario.objects.filter(
            data=timezone.localdate(), cancelado_em__isnull=True
        ).order_by("pk").values_list("pk", flat=True)[:2])
        if len(quadros) == 1:
            return redirect("operacao:detalhe_quadro", pk=quadros[0])
        return redirect("operacao:selecionar_quadro")
    if request.user.has_perms((CADASTRO, "operacao.add_colaborador")):
        return redirect("operacao:novo_colaborador")
    if request.user.has_perm(CADASTRO):
        return redirect("operacao:colaboradores")
    return render(request, "operacao/portal_sem_perfil.html", status=403)


@login_required(login_url=LOGIN)
@permission_required((*QUADRO, "operacao.change_quadrodiario"), raise_exception=True)
@require_http_methods(["GET", "HEAD", "POST"])
def coordenacao(request):
    return selecionar_quadro(request)


@never_cache
@login_required(login_url=LOGIN)
@permission_required(CADASTRO, raise_exception=True)
@require_safe
def colaboradores(request):
    q = request.GET.get("q", "").strip()[:150]
    qs = Colaborador.objects.select_related("cargo", "turno").order_by("nome", "pk")
    if q:
        qs = qs.filter(Q(nome__icontains=q) | Q(matricula__icontains=q) | Q(perfil_sap__icontains=q))
    return render(request, "operacao/portal_colaboradores.html", {
        "pagina": Paginator(qs, 25).get_page(request.GET.get("pagina")), "q": q,
    })


@never_cache
@login_required(login_url=LOGIN)
@require_http_methods(["GET", "HEAD", "POST"])
def editar(request, pk=None):
    acao = "operacao.add_colaborador" if pk is None else "operacao.change_colaborador"
    if not request.user.has_perms((CADASTRO, acao)):
        raise PermissionDenied
    pessoa = get_object_or_404(Colaborador, pk=pk) if pk is not None else None
    form = ColaboradorForm(request.POST if request.method == "POST" else None, instance=pessoa)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Cadastro salvo com sucesso.")
        return redirect("operacao:colaboradores")
    return render(request, "operacao/portal_editar.html", {"form": form, "pessoa": pessoa})
