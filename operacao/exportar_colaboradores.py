from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.urls import path
from openpyxl import Workbook
from openpyxl.styles import Font

COLUNAS = [
    ('Matrícula', 'matricula', 16), ('Nome', 'nome', 42), ('CPF', 'cpf', 16),
    ('Data de nascimento', 'data_nascimento', 18), ('Cargo', 'cargo', 28),
    ('Turno', 'turno', 18), ('Perfil SAP', 'perfil_sap', 40), ('Gestor', 'gestor', 28),
    ('Data de admissão', 'data_admissao', 18), ('Data de desligamento', 'data_desligamento', 20),
    ('Ativo', 'ativo', 8), ('Rota', 'rota', 8), ('1º telefone', 'telefone', 18),
    ('2º telefone', 'telefone2', 18), ('Endereço', 'endereco', 50),
    ('Tamanho do uniforme', 'tamanho_uniforme', 20), ('Tamanho do sapato', 'tamanho_sapato', 18),
]


class ExportarColaboradoresMixin:
    def get_urls(self):
        return [path('exportar-excel/', self.admin_site.admin_view(self.exportar_excel),
                     name='operacao_colaborador_exportar_excel')] + super().get_urls()

    def exportar_excel(self, request):
        if not self.has_view_permission(request):
            raise PermissionDenied
        consulta = self.get_changelist_instance(request).queryset.select_related('cargo', 'turno')
        wb = Workbook()
        aba = wb.active
        aba.title = 'Colaboradores'
        aba.append([c[0] for c in COLUNAS])
        for cell in aba[1]:
            cell.font = Font(bold=True)
        for row, obj in enumerate(consulta.iterator(chunk_size=1000), start=2):
            for col, (_, campo, _) in enumerate(COLUNAS, start=1):
                v = getattr(obj, campo)
                if campo in ('cargo', 'turno'):
                    v = str(v) if v else ''
                elif isinstance(v, bool):
                    v = 'Sim' if v else 'Não'
                elif v is None:
                    v = ''
                celula = aba.cell(row, col, v)
                if hasattr(v, 'year'):
                    celula.number_format = 'dd/mm/yyyy'
                elif isinstance(v, str):
                    celula.data_type = 's'
        for i, (_, _, larg) in enumerate(COLUNAS, start=1):
            aba.column_dimensions[aba.cell(1, i).column_letter].width = larg
        aba.freeze_panes = 'C2'
        aba.auto_filter.ref = aba.dimensions
        resposta = HttpResponse(content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        resposta['Content-Disposition'] = 'attachment; filename="colaboradores.xlsx"'
        wb.save(resposta)
        return resposta
