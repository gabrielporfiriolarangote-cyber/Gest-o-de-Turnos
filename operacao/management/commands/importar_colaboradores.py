"""Comando Django: sincroniza os colaboradores dos cargos ativos cadastrados.

Instale em operacao/management/commands/importar_colaboradores.py.
Sem --aplicar, valida e exibe a previsão, sem executar gravações.
Colunas opcionais ausentes preservam os valores atuais.
"""
import re
import unicodedata
from collections import Counter
from datetime import date, datetime
from pathlib import Path

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from operacao.models import Cargo, Colaborador, Turno

ABA = "Colab. Ativos- Anápolis"


def norm(value):
    value = unicodedata.normalize("NFKD", str(value if value is not None else ""))
    return re.sub(r"\s+", " ", "".join(c for c in value if not unicodedata.combining(c))).strip().casefold()


def texto(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def limpa_matricula(value):
    value = texto(value)
    return value[:-2] if re.fullmatch(r"\d+\.0", value) else value


def para_data(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    for formato in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%Y %H:%M:%S"):
        try:
            return datetime.strptime(texto(value), formato).date()
        except ValueError:
            pass
    raise ValueError(f"Data inválida: {value!r}")


def para_bool(value):
    value = norm(value)
    if value in ("sim", "s", "true", "1", "1.0", "x"):
        return True
    if value in ("", "nao", "n", "false", "0", "0.0"):
        return False
    raise ValueError(f"Valor de rota inválido: {value!r}. Use Sim ou Não.")


# Ajuste os apelidos se a planilha utilizar outros títulos.
OPCIONAIS = {
    "perfil_sap": ("PERFIL DE AUTORIZAÇÃO SAP ATRIBUIDO", "PERFIL DE AUTORIZAÇÃO SAP ATRIBUÍDO", "PERFIL SAP"),
    "gestor": ("GESTOR", "COORD/SUPERV", "COORD/SUPERV.", "COORDENADOR/SUPERVISOR"),
    "cpf": ("CPF", "C.P.F."),
    "data_nascimento": ("DATA NASCIMENTO", "DATA DE NASCIMENTO", "NASCIMENTO", "DT. NASCIMENTO", "DT NASCIMENTO"),
    "rota": ("ROTA", "ROTA?", "UTILIZA ROTA", "TRANSPORTE"),
    "telefone": ("1º CONTATO", "1° CONTATO", "TELEFONE", "1º TELEFONE"),
    "telefone2": ("2º CONTATO", "2° CONTATO", "TELEFONE2", "2º TELEFONE"),
    "tamanho_uniforme": ("TAM CAMISETA", "TAM. CAMISETA", "TAMANHO UNIFORME", "TAMANHO DO UNIFORME"),
    "tamanho_sapato": ("TAM SAPATO", "TAM. SAPATO", "TAMANHO SAPATO", "TAMANHO DO SAPATO", "CALÇADO", "Nº BOTA DE SEG"),
}


class Command(BaseCommand):
    help = "Sincroniza matrículas dos cargos ativos cadastrados. Sem --aplicar, apenas simula."

    def add_arguments(self, parser):
        parser.add_argument("arquivo", help="Caminho da planilha .xlsx")
        parser.add_argument("--aplicar", action="store_true", help="Grava a sincronização no banco.")
        parser.add_argument("--aba", default=ABA, help=f"Aba da planilha. Padrão: {ABA}")

    def handle(self, *args, **opt):
        try:
            import openpyxl
        except ImportError as exc:
            raise CommandError("Instale no ambiente virtual: python -m pip install openpyxl") from exc
        caminho = Path(opt["arquivo"])
        if not caminho.is_file():
            raise CommandError(f"Arquivo não encontrado: {caminho}")
        wb = openpyxl.load_workbook(caminho, data_only=True, read_only=True)
        try:
            if opt["aba"] not in wb.sheetnames:
                raise CommandError(f"Aba não encontrada: {opt['aba']}. Disponíveis: {wb.sheetnames}")
            linhas = list(wb[opt["aba"]].iter_rows(values_only=True))
        finally:
            wb.close()
        if not linhas:
            raise CommandError("Planilha vazia. Nenhuma alteração realizada.")
        cab = [norm(c) for c in linhas[0]]

        def col(*nomes, obrigatoria=False):
            indices = [i for i, titulo in enumerate(cab) if titulo and titulo in {norm(n) for n in nomes}]
            if len(indices) > 1:
                raise CommandError(f"Cabeçalhos ambíguos para {nomes[0]}: revise a planilha.")
            if not indices and obrigatoria:
                raise CommandError(f"Coluna obrigatória não encontrada: {nomes[0]}")
            return indices[0] if indices else None

        im = col("MATRÍCULA", obrigatoria=True)
        ino = col("NOME", obrigatoria=True)
        ic = col("CARGO", obrigatoria=True)
        it = col("TURNO", obrigatoria=True)
        ia = col("ADMISSÃO", "DATA ADMISSÃO", "DATA DE ADMISSÃO", obrigatoria=True)
        opcionais = {campo: col(*nomes) for campo, nomes in OPCIONAIS.items()}
        ie = col("ENDEREÇO")
        ib = col("BAIRRO")
        faltantes = [campo for campo, indice in opcionais.items() if indice is None]
        if faltantes:
            self.stdout.write("Colunas opcionais ausentes (valores atuais preservados): " + ", ".join(faltantes))

        with transaction.atomic():
            # Serializa alterações nos colaboradores existentes durante a aplicação.
            qs = Colaborador.objects.select_for_update() if opt["aplicar"] else Colaborador.objects.all()
            existentes = {c.matricula: c for c in qs}
            cargos_lista = list(Cargo.objects.filter(ativo=True).prefetch_related("turnos"))
            turnos_lista = list(Turno.objects.filter(ativo=True))

            def mapa_unico(objetos, titulo):
                saida = {}
                for obj in objetos:
                    chave = norm(obj.nome)
                    if chave in saida:
                        raise CommandError(f"{titulo} com nomes equivalentes: {obj.nome}. Corrija o cadastro.")
                    saida[chave] = obj
                return saida

            cargos = mapa_unico(cargos_lista, "Cargos")
            turnos = mapa_unico(turnos_lista, "Turnos")
            cargo_ids = {c.pk for c in cargos_lista}
            permitidos = {c.pk: {t.pk for t in c.turnos.all()} for c in cargos_lista}
            if not cargos:
                raise CommandError("Não há cargos ativos cadastrados. Nenhuma alteração realizada.")

            erros, plano = [], []
            vistos, desejados = set(), set()
            ignorados = Counter()
            esperado = Counter()
            contagem = Counter()
            antes = Counter((c.cargo_id, c.turno_id) for c in existentes.values() if c.ativo and c.cargo_id in cargo_ids)
            for n, r in enumerate(linhas[1:], start=2):
                mat = limpa_matricula(r[im])
                if not mat:
                    contagem["Linhas sem matrícula ignoradas"] += 1
                    continue
                if mat in vistos:
                    erros.append(f"Linha {n}: matrícula repetida {mat}.")
                    continue
                vistos.add(mat)
                cargo = cargos.get(norm(r[ic]))
                if not cargo:
                    ignorados[texto(r[ic]) or "(cargo vazio)"] += 1
                    continue
                desejados.add(mat)
                turno = turnos.get(norm(r[it]))
                if not turno:
                    erros.append(f"Linha {n}, matrícula {mat}: turno não cadastrado/ativo: {r[it]!r}.")
                    continue
                if turno.pk not in permitidos[cargo.pk]:
                    erros.append(f"Linha {n}, matrícula {mat}: cargo {cargo.nome} não habilitado no turno {turno.nome}.")
                    continue
                esperado[(cargo.pk, turno.pk)] += 1
                existente = existentes.get(mat)
                dados = {"nome": texto(r[ino]), "cargo": cargo, "turno": turno,
                         "ativo": True, "data_desligamento": None}
                try:
                    # Admissão é obrigatória inclusive para atualização: não mantém dado divergente silenciosamente.
                    dados["data_admissao"] = para_data(r[ia])
                    for campo, indice in opcionais.items():
                        if indice is None:
                            continue
                        valor = r[indice]
                        if campo == "data_nascimento":
                            dados[campo] = para_data(valor) if texto(valor) not in ("", "-") else None
                        elif campo == "cpf":
                            cpf = re.sub(r"\D", "", texto(valor))
                            dados[campo] = f"{cpf[:3]}.{cpf[3:6]}.{cpf[6:9]}-{cpf[9:]}" if len(cpf) == 11 else texto(valor)
                        elif campo == "rota":
                            dados[campo] = para_bool(valor)
                        else:
                            dados[campo] = texto(valor)
                    if ie is not None:
                        dados["endereco"] = ", ".join(texto(v) for v in (r[ie], r[ib] if ib is not None else None) if texto(v))
                    elif ib is not None:
                        raise ValueError("Coluna BAIRRO presente sem ENDEREÇO: não é possível compor o endereço.")
                    # Valida sem modificar o objeto original usado no relatório.
                    candidato = Colaborador(matricula=mat, **dados)
                    if existente:
                        for field in Colaborador._meta.concrete_fields:
                            if field.name not in dados and field.name not in ("id", "matricula"):
                                setattr(candidato, field.attname, getattr(existente, field.attname))
                        candidato.pk = existente.pk
                        candidato._state.adding = False
                    candidato.full_clean()
                except (ValueError, ValidationError) as exc:
                    erros.append(f"Linha {n}, matrícula {mat}: {exc}")
                    continue
                if existente:
                    mudou = [campo for campo, valor in dados.items() if getattr(existente, campo) != valor]
                    if not mudou:
                        contagem["Sem mudança"] += 1
                        continue
                    acao = "Reativar" if not existente.ativo else "Atualizar"
                    plano.append((acao, existente, dados, mudou))
                else:
                    plano.append(("Cadastrar", candidato, dados, list(dados)))

            # Cargos fora do escopo permanecem intactos. Quem estava no escopo e
            # passou a um cargo excluído da importação deixa de ficar ativo nele.
            for mat, c in existentes.items():
                if c.ativo and c.cargo_id in cargo_ids and mat not in desejados:
                    motivo = "fora da planilha" if mat not in vistos else "cargo na planilha fora do escopo"
                    plano.append(("Inativar", c, {"ativo": False}, [motivo]))
            for cargo, qtd in sorted(ignorados.items()):
                self.stdout.write(f"Cargo fora do escopo: {cargo} | linhas: {qtd}")
            if not desejados:
                erros.append("Nenhuma matrícula de cargo permitido encontrada. Sincronização bloqueada.")
            if erros:
                for erro in erros:
                    self.stderr.write(erro)
                raise CommandError(f"{len(erros)} problema(s). Nada foi gravado; corrija e execute novamente.")

            for acao, obj, dados, campos in plano:
                contagem[acao] += 1
                detalhe = ", ".join(campos)
                if acao != "Inativar":
                    detalhe += f" | {dados['cargo'].nome} / {dados['turno'].nome}"
                self.stdout.write(f"{acao}: {obj.matricula} | {obj.nome} | {detalhe}")
                if opt["aplicar"]:
                    if acao == "Cadastrar":
                        obj.save(force_insert=True)
                    else:
                        for campo, valor in dados.items():
                            setattr(obj, campo, valor)
                        obj.save(update_fields=list(dados))

            self.stdout.write("\nConferência de ATIVOS por cargo / turno:")
            cargos_nome = {c.pk: c.nome for c in cargos_lista}
            turnos_nome = {t.pk: t.nome for t in Turno.objects.all()}
            for chave in sorted(set(antes) | set(esperado), key=lambda k: (cargos_nome[k[0]], turnos_nome.get(k[1], ""))):
                cid, tid = chave
                self.stdout.write(f"{cargos_nome[cid]} | {turnos_nome.get(tid, 'Sem turno')} | antes: {antes[chave]} | planilha/final: {esperado[chave]}")
            if opt["aplicar"]:
                real = Counter(Colaborador.objects.filter(ativo=True, cargo_id__in=cargo_ids).values_list("cargo_id", "turno_id"))
                matriculas_reais = set(Colaborador.objects.filter(ativo=True, cargo_id__in=cargo_ids).values_list("matricula", flat=True))
                if real != esperado or matriculas_reais != desejados:
                    raise CommandError("Conferência final divergente. Toda a transação foi desfeita.")
            for titulo, quantidade in sorted(contagem.items()):
                self.stdout.write(f"{titulo}: {quantidade}")
            mensagem = "SINCRONIZAÇÃO CONCLUÍDA." if opt["aplicar"] else "SIMULAÇÃO: nada foi gravado. Use --aplicar para gravar."
            self.stdout.write(self.style.SUCCESS(mensagem))
