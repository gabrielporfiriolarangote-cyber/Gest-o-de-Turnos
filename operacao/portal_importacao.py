from hashlib import sha256
from io import StringIO
import logging
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile, ZipFile

from django.contrib.auth.decorators import login_required, permission_required
from django.core import signing
from django.core.management import CommandError, call_command
from django.db import DatabaseError, transaction
from django.shortcuts import render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from .portal import CADASTRO, LOGIN
from .management.commands.importar_colaboradores import ABA

log = logging.getLogger(__name__)
SAL = "operacao.importar_colaboradores.v1"
LIMITE = 5 * 1024 * 1024


def validar_xlsx(caminho):
    with ZipFile(caminho) as pacote:
        itens = pacote.infolist()
        if len(itens) > 2000 or sum(i.file_size for i in itens) > 50 * 1024 * 1024:
            raise CommandError("A planilha excede o limite de processamento.")
    wb = load_workbook(caminho, read_only=True, data_only=True)
    try:
        if ABA not in wb.sheetnames:
            raise CommandError(f"A planilha precisa conter a aba {ABA!r}.")
        aba = wb[ABA]
        if ((aba.max_row or 0) > 10001 or (aba.max_column or 0) > 100):
            raise CommandError("A aba excede o limite de 10.000 registros ou 100 colunas.")
        aba.reset_dimensions()
        for numero, linha in enumerate(aba.iter_rows(max_col=101, values_only=True), 1):
            if numero > 10001 or linha[100] is not None:
                raise CommandError("A aba excede o limite de 10.000 registros ou 100 colunas.")
    finally:
        wb.close()


@never_cache
@login_required(login_url=LOGIN)
@permission_required(CADASTRO, raise_exception=True)
@require_http_methods(["GET", "HEAD", "POST"])
@csrf_protect
def importar_colaboradores(request):
    contexto = {"aba": ABA}
    if request.method != "POST":
        return render(request, "operacao/portal_importar_colaboradores.html", contexto)

    saida, erros = StringIO(), StringIO()
    etapa = request.POST.get("etapa")
    arquivo = request.FILES.get("arquivo")
    try:
        if etapa not in ("simular", "aplicar"):
            raise CommandError("Etapa inválida. Faça uma nova simulação.")
        if not arquivo or Path(arquivo.name).suffix.lower() != ".xlsx" or not 0 < arquivo.size <= LIMITE:
            raise CommandError("Selecione uma planilha .xlsx de até 5 MB.")
        aplicar = etapa == "aplicar"
        prova = None
        if aplicar:
            if request.POST.get("confirmar") != "sim":
                raise CommandError("Marque a confirmação para gravar a importação.")
            prova = signing.loads(request.POST.get("previa", ""), salt=SAL, max_age=900)
            if prova.get("usuario") != str(request.user.pk):
                raise CommandError("Esta prévia não pertence ao usuário atual.")

        with TemporaryDirectory(prefix="importar-colaboradores-") as pasta:
            caminho = Path(pasta) / "colaboradores.xlsx"
            digest = sha256()
            with caminho.open("wb") as destino:
                for bloco in arquivo.chunks():
                    digest.update(bloco)
                    destino.write(bloco)
            arquivo_hash = digest.hexdigest()
            if aplicar and prova.get("arquivo") != arquivo_hash:
                raise CommandError("O arquivo não é igual ao simulado. Faça uma nova simulação.")
            validar_xlsx(caminho)
            with transaction.atomic():
                call_command("importar_colaboradores", str(caminho), aplicar=aplicar,
                             stdout=saida, stderr=erros, no_color=True)
                # A última linha é a mensagem de sucesso, diferente nos dois modos.
                plano = saida.getvalue().strip().rsplit("\n", 1)[0]
                plano_hash = sha256(plano.encode("utf-8")).hexdigest()
                if aplicar and prova.get("plano") != plano_hash:
                    raise CommandError("O resultado mudou desde a simulação. Nada foi gravado; simule novamente.")

        contexto["resultado"] = saida.getvalue()
        if aplicar:
            contexto["aplicado"] = True
            log.info("Importação de colaboradores concluída pelo usuário id=%s", request.user.pk)
        else:
            contexto["previa"] = signing.dumps({"usuario": str(request.user.pk),
                                                 "arquivo": arquivo_hash, "plano": plano_hash}, salt=SAL)
            contexto["nome_arquivo"] = arquivo.name
    except signing.BadSignature:
        contexto["erro"] = "A prévia é inválida ou expirou. Faça uma nova simulação."
    except CommandError as exc:
        contexto["erro"] = str(exc)
        contexto["detalhes"] = erros.getvalue()[:12000]
    except (BadZipFile, InvalidFileException, KeyError, ValueError, TypeError, IndexError, SyntaxError, OSError):
        contexto["erro"] = "Não foi possível ler ou processar a planilha. Use o modelo de importação e tente novamente."
    except DatabaseError:
        contexto["erro"] = "Não foi possível concluir a operação no banco. Faça uma nova simulação."
    return render(request, "operacao/portal_importar_colaboradores.html", contexto)
