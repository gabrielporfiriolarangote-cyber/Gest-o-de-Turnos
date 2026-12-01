from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("operacao.urls")),
]

#admin.site.index_template = "admin/painel_admin.html"
