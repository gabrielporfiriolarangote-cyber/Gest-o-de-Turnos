from django.utils import timezone
from django import forms
from django.contrib import admin
from django.db.models import Count, IntegerField, OuterRef, Subquery
from django.db.models.functions import Coalesce
from django.db import models
from django import forms
from .models import Colaborador
from .relatorios_views import relatorio_ausencias
from .exportar_colaboradores import ExportarColaboradoresMixin

from .models import (
    Cargo,
    Colaborador,
    Estacao,
    MotivoAusencia,
    QuadroPrevisto,
    Turno,
)


@admin.register(Turno)
class TurnoAdmin(admin.ModelAdmin):
    list_display = ("nome", "entrada", "saida", "ativo")
    list_filter = ("ativo",)
    search_fields = ("nome",)


class CargoAdminForm(forms.ModelForm):
    class Meta:
        model = Cargo
        fields = "__all__"
        widgets = {
            "turnos": forms.CheckboxSelectMultiple(),
        }


@admin.register(MotivoAusencia)
class MotivoAusenciaAdmin(admin.ModelAdmin):
    list_display = ("nome", "sigla", "ativo")
    list_filter = ("ativo",)
    search_fields = ("nome", "sigla")

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Cargo)
class CargoAdmin(admin.ModelAdmin):
    form = CargoAdminForm
    list_display = ("nome", "turnos_disponiveis", "ativo")
    list_filter = ("ativo", "turnos")
    search_fields = ("nome",)

    def get_queryset(self, request):
        return super().get_queryset(request).prefetch_related("turnos")

    @admin.display(description="Turnos")
    def turnos_disponiveis(self, obj):
        return ", ".join(turno.nome for turno in obj.turnos.all()) or "—"

@admin.register(Estacao)
class EstacaoAdmin(admin.ModelAdmin):
    list_display = ("nome", "sigla", "ativa")
    list_filter = ("ativa",)
    search_fields = ("nome", "sigla")


admin.site.site_header = "Gestão de Turnos"
admin.site.site_title = "Gestão de Turnos"
admin.site.index_title = "Administração do sistema"

class ColaboradorAdminForm(forms.ModelForm):
    class Meta:
        model = Colaborador
        fields = "__all__"
        widgets = {
            "matricula": forms.TextInput(attrs={"style": "width: 160px;"}),
            "nome": forms.TextInput(attrs={"style": "width: 380px;"}),
            "gestor": forms.TextInput(attrs={"style": "width: 260px;"}),
            "cpf": forms.TextInput(attrs={
                "style": "width: 160px;",
                "placeholder": "000.000.000-00",
                "maxlength": "14",
            }),
            "telefone": forms.TextInput(attrs={
                "style": "width: 160px;",
                "placeholder": "(62) 99999-9999",
            }),
            "telefone2": forms.TextInput(attrs={
                "style": "width: 160px;",
                "placeholder": "(62) 99999-9999",
            }),
            "tamanho_uniforme": forms.TextInput(attrs={"style": "width: 90px;"}),
            "tamanho_sapato": forms.TextInput(attrs={"style": "width: 90px;"}),
            "endereco": forms.Textarea(attrs={
                "rows": 2,
                "style": "width: 100%; max-width: 560px; min-height: 0; resize: vertical;",
                "placeholder": "Rua, número, bairro, cidade",
            }),
        }


@admin.register(Colaborador)
class ColaboradorAdmin(ExportarColaboradoresMixin, admin.ModelAdmin):
    form = ColaboradorAdminForm
    # change_list_template removido para não exigir template extra e evitar TemplateDoesNotExist:
    # change_list_template = "admin/operacao/colaborador/change_list.html"

    formfield_overrides = {
        models.TextField: {
            "widget": forms.Textarea(attrs={
                "rows": 2,
                "cols": 45,
            }),
        },
    }
    list_display = (
        "matricula_linha",
        "nome_linha",
        "cargo",
        "gestor_linha",
        "turno_linha",
                )
    list_display_links = ("matricula_linha", "nome_linha")
    ordering = ("nome",)
    list_per_page = 50
    list_filter = ("ativo", "cargo", "turno", "gestor", "rota")
    search_fields = ("matricula", "nome", "gestor", "cpf", "perfil_sap")
    list_select_related = ("cargo", "turno")

    @staticmethod
    def _l(txt):
        return format_html('<span style="white-space:nowrap;">{}</span>', txt or "—")

    @admin.display(description="Matrícula", ordering="matricula")
    def matricula_linha(self, obj):
        return self._l(obj.matricula)

    @admin.display(description="Nome", ordering="nome")
    def nome_linha(self, obj):
        return self._l(obj.nome)
    

    @admin.display(description="Gestor", ordering="gestor")
    def gestor_linha(self, obj):
        return self._l(obj.gestor)

    @admin.display(description="Turno", ordering="turno__nome")
    def turno_linha(self, obj):
        return self._l(str(obj.turno) if obj.turno_id else "")

    @admin.display(description="Data de admissão", ordering="data_admissao")
    def admissao_linha(self, obj):
        return self._l(obj.data_admissao.strftime("%d/%m/%Y") if obj.data_admissao else "")

    fieldsets = (
        ("Identificação", {
            "fields": (
                ("matricula", "nome"),
                ("cpf", "data_nascimento"),
            ),
        }),
        ("Vínculo", {
            "fields": (
                ("cargo", "turno"),
                ("gestor", "rota"),
                ("data_admissao", "data_desligamento"),
                "ativo",
            ),
        }),
        ("Acesso SAP", {"fields": ("perfil_sap",)}),
        ("Contato", {
            "fields": (
                ("telefone", "telefone2"),
                "endereco",
            ),
        }),
        ("Uniforme e EPI", {
            "fields": (("tamanho_uniforme", "tamanho_sapato"),),
        }),
    )

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(QuadroPrevisto)
class QuadroPrevistoAdmin(admin.ModelAdmin):
    list_display = (
        "cargo",
        "turno",
        "quantidade",
        "preenchidos",
        "vagas",
        "excedente",
    )
    list_filter = ("turno", "cargo")
    search_fields = ("cargo__nome", "turno__nome")
    list_select_related = ("cargo", "turno")

    def get_queryset(self, request):
        colaboradores = (
            Colaborador.objects.filter(
                ativo=True,
                cargo_id=OuterRef("cargo_id"),
                turno_id=OuterRef("turno_id"),
            )
            .order_by()
            .values("cargo_id", "turno_id")
            .annotate(total=Count("pk"))
            .values("total")
        )

        return super().get_queryset(request).annotate(
            total_preenchidos=Coalesce(
                Subquery(
                    colaboradores,
                    output_field=IntegerField(),
                ),
                0,
                output_field=IntegerField(),
            )
        )

    @admin.display(
        description="Preenchidos",
        ordering="total_preenchidos",
    )
    def preenchidos(self, obj):
        return obj.total_preenchidos

    @admin.display(description="Vagas")
    def vagas(self, obj):
        return max(obj.quantidade - obj.total_preenchidos, 0)

    @admin.display(description="Excedente")
    def excedente(self, obj):
        return max(obj.total_preenchidos - obj.quantidade, 0)

    def has_delete_permission(self, request, obj=None):
        return False


# Reabertura controlada: os dados operacionais não são editados no Admin.
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils.html import format_html
from .models import QuadroDiario, ReaberturaQuadro


class ReabrirQuadroForm(forms.Form):
    motivo = forms.CharField(label="Motivo da correção", min_length=10, max_length=2000, widget=forms.Textarea(attrs={"rows": 4}))


class ReaberturaInline(admin.TabularInline):
    model = ReaberturaQuadro
    extra = 0
    can_delete = False
    fields = ("reaberto_em", "reaberto_por", "motivo", "finalizado_em_anterior", "finalizado_por_anterior", "lancamentos_anteriores")
    readonly_fields = fields

    def has_add_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(QuadroDiario)
class QuadroDiarioAdmin(admin.ModelAdmin):
    def _bloqueado_lider(self, request):
        user = request.user
        return (
            not user.is_superuser
            and user.groups.filter(name="Líderes").exists()
            and not user.groups.filter(name="Coordenadores").exists()
        )

    def has_module_permission(self, request):
        if self._bloqueado_lider(request):
            return False
        return super().has_module_permission(request)

    def has_view_permission(self, request, obj=None):
        if self._bloqueado_lider(request):
            return False
        return super().has_view_permission(request, obj)

    def has_change_permission(self, request, obj=None):
        if self._bloqueado_lider(request):
            return False
        return super().has_change_permission(request, obj)

    # Descomente caso tenha criado o template em templates/admin/operacao/quadrodiario/:
    # change_list_template = "admin/operacao/quadrodiario/change_list.html"

    list_display = ("data_fmt", "turno", "finalizado_em_fmt", "finalizado_por", "abrir_operacao", "correcao_cancelamento", "cancelado_em_fmt", "cancelado_por", "motivo_cancelamento")
    list_filter = ("turno", "finalizado_em", "cancelado_em")
    date_hierarchy = "data"
    list_select_related = ("turno", "criado_por", "finalizado_por")
    fields = ("data", "turno", "criado_em", "criado_por", "finalizado_em", "finalizado_por", "abrir_operacao", "reabrir_link", "cancelado", "cancelado_em", "cancelado_por", "motivo_cancelamento", "cancelar_link")
    readonly_fields = fields
    inlines = (ReaberturaInline,)

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Data do turno", ordering="data")
    def data_fmt(self, obj):
        return obj.data.strftime("%d/%m/%Y") if obj.data else "—"

    @admin.display(description="Finalizado em", ordering="finalizado_em")
    def finalizado_em_fmt(self, obj):
        return timezone.localtime(obj.finalizado_em).strftime("%d/%m/%Y") if obj.finalizado_em else "—"

    @admin.display(description="Cancelado em", ordering="cancelado_em")
    def cancelado_em_fmt(self, obj):
        return timezone.localtime(obj.cancelado_em).strftime("%d/%m/%Y") if obj.cancelado_em else "—"

    @admin.display(description="Tela operacional")
    def abrir_operacao(self, obj):
        return format_html('<a href="{}" style="white-space: nowrap;">Abrir quadro</a>', reverse("operacao:detalhe_quadro", args=[obj.pk]))

    @admin.display(description="Correção / Cancelamento")
    def correcao_cancelamento(self, obj):
        if obj.cancelado:
            return format_html('<span style="white-space: nowrap;">Cancelado</span>')
        url_cancelar = reverse(f"{self.admin_site.name}:operacao_quadrodiario_cancelar", args=[obj.pk])
        if not obj.finalizado:
            return format_html('<span style="white-space: nowrap;">Em aberto · <a href="{}">Cancelar</a></span>', url_cancelar)
        url_reabrir = reverse(f"{self.admin_site.name}:operacao_quadrodiario_reabrir", args=[obj.pk])
        return format_html('<span style="white-space: nowrap;"><a href="{}">Reabrir</a> · <a href="{}">Cancelar</a></span>', url_reabrir, url_cancelar)

    @admin.display(description="Correção")
    def reabrir_link(self, obj):
        if obj.cancelado:
            return "Cancelado"
        if not obj.finalizado:
            return "Em aberto"
        return format_html('<a href="{}">Reabrir para correção</a>', reverse(f"{self.admin_site.name}:operacao_quadrodiario_reabrir", args=[obj.pk]))

    def get_urls(self):
        urls_personalizadas = [
            path(
                "relatorio-ausencias/",
                self.admin_site.admin_view(self.relatorio_ausencias_view),
                name="operacao_quadrodiario_relatorio_ausencias",
            ),
            path(
                "<int:pk>/cancelar/",
                self.admin_site.admin_view(self.cancelar_view),
                name="operacao_quadrodiario_cancelar",
            ),
            path(
                "<int:pk>/reabrir/",
                self.admin_site.admin_view(self.reabrir_view),
                name="operacao_quadrodiario_reabrir",
            ),
        ]

        return urls_personalizadas + super().get_urls()

    def relatorio_ausencias_view(self, request):
        if self._bloqueado_lider(request):
            raise PermissionDenied
        return relatorio_ausencias(request)

    def reabrir_view(self, request, pk):
        if self._bloqueado_lider(request):
            raise PermissionDenied
        if not request.user.has_perm("operacao.reabrir_quadrodiario"):
            raise PermissionDenied
        form = ReabrirQuadroForm(request.POST if request.method == "POST" else None)
        with transaction.atomic():
            quadro = get_object_or_404(QuadroDiario.objects.select_for_update(), pk=pk)
            if not self.has_view_or_change_permission(request, quadro):
                raise PermissionDenied
            if request.method == "POST" and form.is_valid():
                if quadro.cancelado:
                    form.add_error(None, "Quadros cancelados não podem ser reabertos.")
                elif not quadro.finalizado:
                    form.add_error(None, "Este quadro já está em aberto. Nenhuma alteração foi feita.")
                else:
                    registro = ReaberturaQuadro.objects.create(
                        quadro=quadro, motivo=form.cleaned_data["motivo"], reaberto_por=request.user,
                        finalizado_em_anterior=quadro.finalizado_em,
                        finalizado_por_anterior=str(quadro.finalizado_por or "Usuário indisponível"),
                        lancamentos_anteriores=list(quadro.lancamentos.values("id", "matricula_registrada", "nome_registrado", "cargo_registrado", "situacao", "estacao_id", "estacao_registrada", "motivo_ausencia")),
                    )
                    quadro.finalizado_em = None
                    quadro.finalizado_por = None
                    quadro.save(update_fields=["finalizado_em", "finalizado_por"])
                    self.log_change(request, quadro, f"Reaberto para correção. Histórico #{registro.pk}. Motivo: {registro.motivo}")
                    self.message_user(request, "Quadro reaberto. Corrija na tela operacional e finalize novamente.")
                    return redirect(f"{self.admin_site.name}:operacao_quadrodiario_change", quadro.pk)
            context = {**self.admin_site.each_context(request), "title": "Reabrir quadro para correção", "opts": self.model._meta, "quadro": quadro, "form": form}
            return TemplateResponse(request, "admin/operacao/quadrodiario/reabrir.html", context)


    @admin.display(description="Cancelamento")
    def cancelar_link(self, obj):
        if obj.cancelado:
            return "Cancelado"
        return format_html('<a href="{}">Cancelar quadro</a>', reverse(f"{self.admin_site.name}:operacao_quadrodiario_cancelar", args=[obj.pk]))

    def cancelar_view(self, request, pk):
        if self._bloqueado_lider(request):
            raise PermissionDenied
        if not request.user.has_perm("operacao.cancelar_quadrodiario"):
            raise PermissionDenied
        form = CancelarQuadroForm(request.POST if request.method == "POST" else None)
        with transaction.atomic():
            quadro = get_object_or_404(QuadroDiario.objects.select_for_update(), pk=pk)
            if not self.has_view_or_change_permission(request, quadro):
                raise PermissionDenied
            if request.method == "POST" and form.is_valid():
                if quadro.cancelado:
                    form.add_error(None, "Este quadro já foi cancelado. Nenhuma alteração foi feita.")
                elif quadro.remanejamentos_enviados.exists() or quadro.remanejamentos_recebidos.exists():
                    form.add_error(None, "Desfaça os remanejamentos vinculados antes de cancelar este quadro.")
                else:
                    quadro.cancelado_em = timezone.now()
                    quadro.cancelado_por = request.user
                    quadro.motivo_cancelamento = form.cleaned_data["motivo"]
                    quadro.save(update_fields=["cancelado_em", "cancelado_por", "motivo_cancelamento"])
                    self.log_change(request, quadro, f"Quadro cancelado. Motivo: {quadro.motivo_cancelamento}")
                    self.message_user(request, "Quadro cancelado. O histórico foi preservado. Você pode criar outro para a mesma data e turno na tela operacional.")
                    return redirect(f"{self.admin_site.name}:operacao_quadrodiario_change", quadro.pk)
            context = {**self.admin_site.each_context(request), "title": "Cancelar quadro diário", "opts": self.model._meta, "quadro": quadro, "form": form}
            return TemplateResponse(request, "admin/operacao/quadrodiario/cancelar.html", context)


class CancelarQuadroForm(forms.Form):
    motivo = forms.CharField(label="Motivo do cancelamento", strip=True, max_length=2000, widget=forms.Textarea(attrs={"rows": 4, "cols": 70}))
