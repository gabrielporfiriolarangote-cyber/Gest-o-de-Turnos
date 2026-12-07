from django.urls import path
from django.views.generic.base import RedirectView

from . import portal, views
from .informativo_views import informativo_quadro
from .portal_importacao import importar_colaboradores


app_name = "operacao"

urlpatterns = [
    path(
        "favicon.ico",
        RedirectView.as_view(
            url="/static/operacao/favicon-32.png?v=2",
            permanent=False,
        ),
        name="favicon",
    ),
    path("", portal.inicio, name="inicio"),
    path("entrar/", portal.Entrar.as_view(), name="entrar"),
    path("sair/", portal.Sair.as_view(), name="sair"),
    path("operacao/", portal.coordenacao, name="coordenacao"),
    path("cadastro/colaboradores/", portal.colaboradores, name="colaboradores"),
    path("cadastro/colaboradores/novo/", portal.editar, name="novo_colaborador"),
    path("cadastro/colaboradores/<int:pk>/editar/", portal.editar, name="editar_colaborador"),
    path("quadros/<int:pk>/informativo/", informativo_quadro, name="informativo_quadro"),
    path(
        "lancamento-diario/",
        views.selecionar_quadro,
        name="selecionar_quadro",
    ),
    path(
        "quadros/<int:pk>/",
        views.detalhe_quadro,
        name="detalhe_quadro",
    ),
    path(
        "quadros/<int:pk>/enviar-email/",
        views.enviar_email_quadro,
        name="enviar_email_quadro",
    ),
    path(
    "cadastro/colaboradores/importar/",
    importar_colaboradores,
    name="importar_colaboradores",
),

]
