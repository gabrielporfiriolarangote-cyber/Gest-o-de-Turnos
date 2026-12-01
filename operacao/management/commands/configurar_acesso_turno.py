from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction


class Command(BaseCommand):
    help = "Libera abertura, lançamento, encerramento e envio para os grupos existentes indicados."

    def add_arguments(self, parser):
        parser.add_argument("grupos", nargs="+", help="Nomes exatos dos grupos no Django.")

    @transaction.atomic
    def handle(self, *args, **options):
        grupos = []
        for nome in dict.fromkeys(options["grupos"]):
            try:
                grupos.append(Group.objects.get(name=nome))
            except Group.DoesNotExist:
                raise CommandError(f'Grupo "{nome}" não encontrado. Use o nome exato do painel.') from None

        esperadas = {
            ("quadrodiario", "view_quadrodiario"),
            ("quadrodiario", "add_quadrodiario"),
            ("quadrodiario", "finalizar_quadrodiario"),
            ("quadrodiario", "enviar_informativo_quadro"),
            ("lancamentodiario", "view_lancamentodiario"),
            ("lancamentodiario", "add_lancamentodiario"),
            ("lancamentodiario", "change_lancamentodiario"),
        }
        encontradas = {
            (modelo, codigo): pk
            for pk, modelo, codigo in Permission.objects.filter(
                content_type__app_label="operacao",
                codename__in={codigo for _, codigo in esperadas},
            ).values_list("pk", "content_type__model", "codename")
        }
        faltando = esperadas - encontradas.keys()
        if faltando:
            codigos = ", ".join(sorted(codigo for _, codigo in faltando))
            raise CommandError(f"Permissões não encontradas: {codigos}. Execute manage.py migrate primeiro.")
        ids = [encontradas[chave] for chave in sorted(esperadas)]
        for grupo in grupos:
            grupo.permissions.add(*ids)
            self.stdout.write(self.style.SUCCESS(f"{grupo.name}: abertura, lançamento, encerramento e envio liberados."))
