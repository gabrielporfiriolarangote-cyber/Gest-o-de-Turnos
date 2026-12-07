from django.core.management.base import BaseCommand

from operacao.informativo_views import meta_padrao_inicial_estacao
from operacao.models import Estacao


class Command(BaseCommand):
    help = "Preenche meta_fixa inicial nas estações que ainda estão sem valor cadastrado."

    def handle(self, *args, **options):
        atualizadas = 0
        for estacao in Estacao.objects.filter(meta_fixa__isnull=True):
            meta = meta_padrao_inicial_estacao(estacao.nome)
            if meta is not None:
                estacao.meta_fixa = meta
                estacao.save(update_fields=["meta_fixa"])
                atualizadas += 1
                self.stdout.write(f"  {estacao.nome}: meta_fixa = {meta}")
        if atualizadas:
            self.stdout.write(self.style.SUCCESS(f"{atualizadas} estação(ões) preenchida(s) com a meta inicial."))
        else:
            self.stdout.write("Nenhuma estação pendente de meta inicial.")
