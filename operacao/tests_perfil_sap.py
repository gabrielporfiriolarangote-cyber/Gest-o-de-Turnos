from datetime import date, time
from io import StringIO
from tempfile import TemporaryDirectory
from pathlib import Path

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse
from openpyxl import Workbook

from .models import Colaborador, Cargo, Turno
from .portal import ColaboradorForm
from .admin import ColaboradorAdminForm


class PerfilSAPTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser('teste', 'teste@example.com', 'senha-teste')
        self.client.force_login(self.user)
        self.pessoa = Colaborador.objects.create(
            matricula='123', nome='Pessoa Teste', data_admissao=date(2020, 1, 1), perfil_sap='Z_TESTE',
        )

    def test_formularios_e_visualizacao(self):
        self.assertIn('perfil_sap', ColaboradorForm().fields)
        self.assertIn('perfil_sap', ColaboradorAdminForm().fields)
        response = self.client.get(reverse('operacao:colaboradores'), {'q': 'Z_TESTE'})
        self.assertContains(response, 'Z_TESTE')
        response = self.client.get(reverse('operacao:editar_colaborador', args=[self.pessoa.pk]))
        self.assertContains(response, 'name="perfil_sap"')
        response = self.client.get(reverse('admin:operacao_colaborador_add'))
        self.assertContains(response, 'name="perfil_sap"')
        response = self.client.get(reverse('admin:operacao_colaborador_changelist'))
        self.assertContains(response, 'Z_TESTE')
        dados = {'matricula': '123', 'nome': 'Pessoa Teste', 'data_admissao': '2020-01-01',
                 'perfil_sap': 'Z_ALTERADO', 'ativo': 'on'}
        response = self.client.post(reverse('operacao:editar_colaborador', args=[self.pessoa.pk]), dados)
        self.assertEqual(response.status_code, 302)
        self.pessoa.refresh_from_db()
        self.assertEqual(self.pessoa.perfil_sap, 'Z_ALTERADO')

    def test_importacao_simulacao_e_preservacao_coluna_ausente(self):
        turno = Turno.objects.create(nome='3º TURNO', entrada=time(22), saida=time(6))
        cargo = Cargo.objects.create(nome='CONFERENTE')
        cargo.turnos.add(turno)
        with TemporaryDirectory() as tmp:
            arquivo = Path(tmp) / 'colaboradores.xlsx'
            wb = Workbook()
            ws = wb.active
            ws.title = 'Colab. Ativos- Anápolis'
            ws.append(['MATRÍCULA', 'NOME', 'CARGO', 'TURNO', 'ADMISSÃO', 'PERFIL DE AUTORIZAÇÃO SAP ATRIBUIDO'])
            ws.append(['123', 'Pessoa Teste', 'CONFERENTE', '3º TURNO', date(2020, 1, 1), 'Z_IMPORTADO'])
            ws.append(['456', 'Pessoa Nova', 'CONFERENTE', '3º TURNO', date(2020, 1, 1), 'Z_NOVO'])
            wb.save(arquivo)
            call_command('importar_colaboradores', str(arquivo), stdout=StringIO())
            self.pessoa.refresh_from_db()
            self.assertEqual(self.pessoa.perfil_sap, 'Z_TESTE')
            self.assertFalse(Colaborador.objects.filter(matricula='456').exists())
            call_command('importar_colaboradores', str(arquivo), aplicar=True, stdout=StringIO())
            self.pessoa.refresh_from_db()
            self.assertEqual(self.pessoa.perfil_sap, 'Z_IMPORTADO')
            self.assertEqual(Colaborador.objects.get(matricula='456').perfil_sap, 'Z_NOVO')
            ws.delete_cols(6)
            wb.save(arquivo)
            call_command('importar_colaboradores', str(arquivo), aplicar=True, stdout=StringIO())
            self.pessoa.refresh_from_db()
            self.assertEqual(self.pessoa.perfil_sap, 'Z_IMPORTADO')
