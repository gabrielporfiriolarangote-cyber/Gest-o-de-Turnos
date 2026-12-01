from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .models import Colaborador, Estacao, LancamentoDiario, QuadroDiario, RemanejamentoDiario, Turno
from .remanejamentos import lancamentos_operacionais
from .views import calcular_resumo_quadro
from .informativo_views import contexto_informativo
from django.test import RequestFactory


class RemanejamentoTests(TestCase):
    def setUp(self):
        self.hoje = timezone.localdate()
        turno1 = Turno.objects.create(nome="1º turno", entrada=time(6), saida=time(14))
        turno2 = Turno.objects.create(nome="2º turno", entrada=time(14), saida=time(22))
        self.origem = QuadroDiario.objects.create(turno=turno1, data=self.hoje)
        self.destino = QuadroDiario.objects.create(turno=turno2, data=self.hoje)
        self.pessoa = Colaborador.objects.create(
            nome="Pessoa de Teste", matricula="12345", ativo=True, turno=turno1,
            data_admissao=self.hoje - timedelta(days=1),
        )
        self.estacao = Estacao.objects.create(nome="Conferência", sigla="CONF")
        self.linha = LancamentoDiario.objects.create(
            quadro=self.origem, colaborador=self.pessoa, nome_registrado=self.pessoa.nome,
            matricula_registrada=self.pessoa.matricula, situacao="AUSENTE", motivo_ausencia="Teste",
        )
        self.url = reverse("operacao:detalhe_quadro", args=[self.destino.pk])
        self.user = get_user_model().objects.create(username="teste_remanejamento", is_staff=True, is_superuser=True)
        self.client.force_login(self.user)

    def remanejar(self):
        return self.client.post(self.url, {"acao": "remanejar", "lancamento_origem": self.linha.pk, "estacao": self.estacao.pk})

    def test_troca_na_data_e_desfazer(self):
        self.assertEqual(self.remanejar().status_code, 302)
        movimento = RemanejamentoDiario.objects.get()
        self.assertEqual(movimento.data, self.hoje)
        self.assertEqual(movimento.origem, self.origem)
        self.assertEqual(movimento.criado_por, self.user)
        self.assertEqual(lancamentos_operacionais(self.origem).count(), 0)
        self.assertEqual(calcular_resumo_quadro(self.origem)["total"], 0)
        request = RequestFactory().get("/")
        request.user = self.user
        informativo = contexto_informativo(request, self.origem)
        self.assertFalse(informativo["ausentes"])
        self.assertEqual(list(informativo["movimentacoes"]), [movimento])
        nova = self.destino.lancamentos.get()
        self.assertEqual(nova.situacao, "PRESENTE")
        self.assertEqual(nova.estacao, self.estacao)
        self.pessoa.refresh_from_db()
        self.assertEqual(self.pessoa.turno_id, self.origem.turno_id)
        self.remanejar()
        self.assertEqual(RemanejamentoDiario.objects.count(), 1)
        self.client.post(self.url, {"acao": "desfazer_remanejamento", "movimento": movimento.pk})
        self.linha.refresh_from_db()
        self.assertEqual((self.linha.situacao, self.linha.motivo_ausencia), ("AUSENTE", "Teste"))
        self.assertFalse(self.destino.lancamentos.exists())
        self.assertFalse(RemanejamentoDiario.objects.exists())

    def test_origem_finalizada_bloqueia(self):
        self.origem.finalizado_em = timezone.now()
        self.origem.save(update_fields=["finalizado_em"])
        self.remanejar()
        self.assertFalse(RemanejamentoDiario.objects.exists())
        self.assertFalse(self.destino.lancamentos.exists())

    def test_destino_finalizado_bloqueia(self):
        self.destino.finalizado_em = timezone.now()
        self.destino.save(update_fields=["finalizado_em"])
        self.remanejar()
        self.assertFalse(RemanejamentoDiario.objects.exists())
        self.assertFalse(self.destino.lancamentos.exists())

    def test_sem_permissao_bloqueia(self):
        from django.contrib.auth.models import Permission
        self.user.is_superuser = False
        self.user.save(update_fields=["is_superuser"])
        self.user.user_permissions.set(Permission.objects.filter(
            content_type__app_label="operacao", codename__in=["view_quadrodiario", "view_lancamentodiario"],
        ))
        self.assertEqual(self.remanejar().status_code, 403)
        self.assertFalse(RemanejamentoDiario.objects.exists())
