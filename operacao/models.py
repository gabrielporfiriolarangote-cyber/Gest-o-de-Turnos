from django.core.exceptions import ValidationError
from django.db import models
from django.conf import settings
from django import forms


class Turno(models.Model):
    nome = models.CharField("nome", max_length=60, unique=True)
    entrada = models.TimeField("horário de entrada")
    saida = models.TimeField("horário de saída")
    ativo = models.BooleanField("ativo", default=True)

    class Meta:
        verbose_name = "turno"
        verbose_name_plural = "turnos"
        ordering = ["entrada", "nome"]

    def __str__(self):
        return self.nome


class Cargo(models.Model):
    nome = models.CharField("nome", max_length=100, unique=True)

    turnos = models.ManyToManyField(
        Turno,
        verbose_name="turnos em que existe",
        related_name="cargos",
        blank=True,
    )

    ativo = models.BooleanField("ativo", default=True)

    class Meta:
        verbose_name = "cargo"
        verbose_name_plural = "cargos"
        ordering = ["nome"]

    def __str__(self):
        return self.nome

class Estacao(models.Model):
    nome = models.CharField("nome", max_length=100, unique=True)
    sigla = models.CharField(
        "sigla",
        max_length=6,
        blank=True,
        default="",
        help_text="Sigla curta exibida no quadro diário (ex.: AP, CON, SL1). Deve ser única.",
    )
    meta_fixa = models.PositiveIntegerField(
        "meta fixa",
        null=True,
        blank=True,
        help_text=(
            "Quantidade fixa esperada na estação (ex.: Gravação = 8, Retrátil = 4). "
            "Deixe em branco quando não houver meta fixa (ex.: Separação, Movimentação) "
            "ou quando usar a regra automática da Conferência (1 a cada 6 na Separação)."
        ),
    )
    ativa = models.BooleanField("ativa", default=True)

    class Meta:
        verbose_name = "estação"
        verbose_name_plural = "estações"
        ordering = ["nome"]

    def clean(self):
        super().clean()
        if self.sigla:
            self.sigla = self.sigla.strip().upper()
            if (
                Estacao.objects
                .filter(sigla__iexact=self.sigla)
                .exclude(pk=self.pk)
                .exists()
            ):
                raise ValidationError({"sigla": "Já existe uma estação com esta sigla."})

    def save(self, *args, **kwargs):
        if self.sigla:
            self.sigla = self.sigla.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nome

class Colaborador(models.Model):
    matricula = models.CharField(
        "matrícula",
        max_length=30,
        unique=True,
    )
    nome = models.CharField("nome", max_length=150)
    data_admissao = models.DateField("data de admissão")

    gestor = models.CharField(
        "gestor",
        max_length=100,
        blank=True,
        help_text="Coordenador ou supervisor responsável (COORD/SUPERV).",
    )

    cargo = models.ForeignKey(
        Cargo,
        on_delete=models.PROTECT,
        verbose_name="cargo",
        related_name="colaboradores",
        null=True,
        blank=True,
    )
    turno = models.ForeignKey(
        Turno,
        on_delete=models.PROTECT,
        verbose_name="turno",
        related_name="colaboradores",
        null=True,
        blank=True,
    )

    perfil_sap = models.CharField(
        "perfil de autorização SAP",
        max_length=255,
        blank=True,
        default="",
        help_text="Perfil de autorização SAP atribuído ao colaborador.",
    )

    cpf = models.CharField(
        "CPF",
        max_length=14,
        blank=True,
        help_text="Formato 000.000.000-00.",
    )
    data_nascimento = models.DateField(
        "data de nascimento",
        null=True,
        blank=True,
    )
    rota = models.BooleanField(
        "rota",
        default=False,
        help_text="Marque se o colaborador utiliza rota/transporte.",
    )

    endereco = models.TextField(
        "endereço",
        blank=True,
    )

    telefone = models.CharField(
        "1º telefone",
        max_length=30,
        blank=True,
    )
    telefone2 = models.CharField(
        "2º telefone",
        max_length=30,
        blank=True,
    )

    tamanho_uniforme = models.CharField(
        "tamanho do uniforme",
        max_length=20,
        blank=True,
        help_text="Ex.: P, M, G, GG ou EXG.",
    )

    tamanho_sapato = models.CharField(
        "tamanho do sapato",
        max_length=10,
        blank=True,
        help_text="Ex.: 38, 39 ou 40.",
    )

    data_desligamento = models.DateField(
        "data de desligamento",
        null=True,
        blank=True,
    )

    ativo = models.BooleanField("ativo", default=True)

    class Meta:
        verbose_name = "colaborador"
        verbose_name_plural = "colaboradores"
        ordering = ["nome"]

    def clean(self):
        super().clean()

        if (
            self.data_admissao
            and self.data_desligamento
            and self.data_desligamento < self.data_admissao
        ):
            raise ValidationError({
                "data_desligamento": (
                    "A data de desligamento não pode ser anterior "
                    "à data de admissão."
                ),
            })


        # Permite cadastro sem vínculo, mas não vínculo incompleto.
        if bool(self.cargo_id) != bool(self.turno_id):
            campo = "turno" if self.cargo_id else "cargo"
            raise ValidationError({
                campo: "Preencha cargo e turno juntos.",
            })

        if self.cargo_id and self.turno_id:
            if not self.cargo.turnos.filter(pk=self.turno_id).exists():
                raise ValidationError({
                    "turno": (
                        "Este turno não está selecionado no cadastro "
                        "do cargo. Atualize o cargo primeiro."
                    ),
                })

    def __str__(self):
        return f"{self.matricula} - {self.nome}"

class Posicao(models.Model):
    codigo = models.CharField(
        "código da posição",
        max_length=30,
        unique=True,
    )
    cargo = models.ForeignKey(
        Cargo,
        on_delete=models.PROTECT,
        verbose_name="cargo",
        related_name="posicoes",
    )
    turno = models.ForeignKey(
        Turno,
        on_delete=models.PROTECT,
        verbose_name="turno",
        related_name="posicoes",
    )
    ativa = models.BooleanField("ativa", default=True)

    class Meta:
        verbose_name = "posição"
        verbose_name_plural = "posições"
        ordering = ["codigo"]

    def __str__(self):
        return f"{self.codigo} - {self.cargo} - {self.turno}"

class QuadroPrevisto(models.Model):
    cargo = models.ForeignKey(
        Cargo,
        on_delete=models.PROTECT,
        verbose_name="cargo",
        related_name="quadros_previstos",
    )
    turno = models.ForeignKey(
        Turno,
        on_delete=models.PROTECT,
        verbose_name="turno",
        related_name="quadros_previstos",
    )
    quantidade = models.PositiveIntegerField(
        "quantidade prevista",
        default=0,
    )

    class Meta:
        verbose_name = "quadro previsto"
        verbose_name_plural = "quadros previstos"
        ordering = ["cargo__nome", "turno__entrada"]
        constraints = [
            models.UniqueConstraint(
                fields=["cargo", "turno"],
                name="quadro_previsto_cargo_turno_unico",
            ),
        ]

    def clean(self):
        super().clean()

        if self.cargo_id and self.turno_id:
            if not self.cargo.turnos.filter(pk=self.turno_id).exists():
                from django.core.exceptions import ValidationError

                raise ValidationError({
                    "turno": (
                        "Este turno não está selecionado no cadastro "
                        "do cargo. Atualize o cargo primeiro."
                    ),
                })

    def __str__(self):
        return f"{self.cargo} - {self.turno}: {self.quantidade}"
class QuadroDiario(models.Model):
    reposicoes_registradas = models.JSONField(null=True, blank=True, editable=False)
    metas_estacoes_registradas = models.JSONField(null=True, blank=True, editable=False)

    data = models.DateField("data do turno")

    turno = models.ForeignKey(
        Turno,
        on_delete=models.PROTECT,
        verbose_name="turno",
        related_name="quadros_diarios",
    )

    criado_em = models.DateTimeField(
        "criado em",
        auto_now_add=True,
    )

    criado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        verbose_name="criado por",
        related_name="quadros_diarios_criados",
        null=True,
        blank=True,
    )

    finalizado_em = models.DateTimeField(
        "finalizado em",
        null=True,
        blank=True,
    )

    finalizado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        verbose_name="finalizado por",
        related_name="quadros_diarios_finalizados",
        null=True,
        blank=True,
    )

    cancelado_em = models.DateTimeField("cancelado em", null=True, blank=True, editable=False)
    cancelado_por = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL,
        related_name="quadros_diarios_cancelados", null=True, blank=True, editable=False,
    )
    motivo_cancelamento = models.TextField("motivo do cancelamento", blank=True, editable=False)

    @property
    def cancelado(self):
        return self.cancelado_em is not None

    class Meta:
        verbose_name = "quadro diário"
        verbose_name_plural = "quadros diários"
        permissions = [('reabrir_quadrodiario', 'Pode reabrir quadro diário para correção'), ('cancelar_quadrodiario', 'Pode cancelar quadro diário'), ('finalizar_quadrodiario', 'Pode finalizar quadro diário'), ('enviar_informativo_quadro', 'Pode enviar informativo do turno por e-mail')]
        ordering = ["-data", "turno__entrada"]
        constraints = [
            models.UniqueConstraint(
                fields=["data", "turno"],
                condition=models.Q(cancelado_em__isnull=True),
                name="quadro_diario_data_turno_ativo_unico",
            ),
        ]

    @property
    def finalizado(self):
        return self.finalizado_em is not None

    def __str__(self):
        return f"{self.data:%d/%m/%Y} - {self.turno}"


class LancamentoDiario(models.Model):
    class Situacao(models.TextChoices):
        PENDENTE = "PENDENTE", "Não informado"
        PRESENTE = "PRESENTE", "Presente"
        AUSENTE = "AUSENTE", "Ausente"
        BANCO_HORAS = "BANCO_HORAS", "Banco de horas"

    quadro = models.ForeignKey(
        QuadroDiario,
        on_delete=models.PROTECT,
        verbose_name="quadro diário",
        related_name="lancamentos",
    )

    colaborador = models.ForeignKey(
        Colaborador,
        on_delete=models.PROTECT,
        verbose_name="colaborador",
        related_name="lancamentos_diarios",
    )

    # Cópias preenchidas automaticamente ao abrir o quadro.
    # Preservam os dados mesmo que o cadastro mude depois.
    matricula_registrada = models.CharField(
        "matrícula no dia",
        max_length=30,
        editable=False,
    )

    nome_registrado = models.CharField(
        "nome no dia",
        max_length=150,
        editable=False,
    )

    cargo_registrado = models.CharField(
        "cargo no dia",
        max_length=100,
        blank=True,
        editable=False,
    )

    estacao = models.ForeignKey(
        Estacao,
        on_delete=models.PROTECT,
        verbose_name="estação do dia",
        related_name="lancamentos_diarios",
        null=True,
        blank=True,
    )

    estacao_registrada = models.CharField(
        "nome da estação no dia",
        max_length=100,
        blank=True,
        editable=False,
    )

    situacao = models.CharField(
        "situação",
        max_length=20,
        choices=Situacao.choices,
        default=Situacao.PENDENTE,
    )

    motivo_ausencia = models.CharField(
        "motivo da ausência",
        max_length=100,
        blank=True,
    )

    atualizado_em = models.DateTimeField(
        "atualizado em",
        auto_now=True,
    )

    class Meta:
        verbose_name = "lançamento diário"
        verbose_name_plural = "lançamentos diários"
        ordering = ["nome_registrado"]
        constraints = [
            models.UniqueConstraint(
                fields=["quadro", "colaborador"],
                name="lancamento_quadro_colab_unico",
            ),
        ]

    def clean(self):
        super().clean()

        if (
            self.situacao == self.Situacao.AUSENTE
            and not self.motivo_ausencia.strip()
        ):
            raise ValidationError({
                "motivo_ausencia": "Informe o motivo da ausência.",
            })

        if (
            self.situacao != self.Situacao.AUSENTE
            and self.motivo_ausencia.strip()
        ):
            raise ValidationError({
                "motivo_ausencia": (
                    "Preencha o motivo apenas para colaboradores ausentes."
                ),
            })

    def __str__(self):
        return (
            f"{self.nome_registrado} - "
            f"{self.get_situacao_display()}"
        )

class MotivoAusencia(models.Model):
    nome = models.CharField(
        "motivo",
        max_length=100,
        unique=True,
    )
    ativo = models.BooleanField(
        "ativo",
        default=True,
    )
    sigla = models.CharField(
        "sigla",
        max_length=6,
        blank=True,
        default="",
        help_text="Sigla curta exibida no quadro diário (ex.: AT, FI, FE). Deve ser única.",
    )

    class Meta:
        verbose_name = "motivo de ausência"
        verbose_name_plural = "motivos de ausência"
        ordering = ["nome"]

    def clean(self):
        super().clean()
        if self.sigla:
            self.sigla = self.sigla.strip().upper()
            if (
                MotivoAusencia.objects
                .filter(sigla__iexact=self.sigla)
                .exclude(pk=self.pk)
                .exists()
            ):
                raise ValidationError({"sigla": "Já existe um motivo com esta sigla."})

    def save(self, *args, **kwargs):
        if self.sigla:
            self.sigla = self.sigla.strip().upper()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.nome


class ReaberturaQuadro(models.Model):
    quadro = models.ForeignKey(QuadroDiario, on_delete=models.PROTECT, related_name="reaberturas")
    motivo = models.TextField("motivo")
    reaberto_em = models.DateTimeField("reaberto em", auto_now_add=True)
    reaberto_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="reaberturas_quadros")
    finalizado_em_anterior = models.DateTimeField("finalização anterior")
    finalizado_por_anterior = models.CharField("responsável pela finalização anterior", max_length=255)
    lancamentos_anteriores = models.JSONField("lançamentos antes da reabertura", default=list)

    class Meta:
        verbose_name = "reabertura de quadro"
        verbose_name_plural = "reaberturas de quadros"
        ordering = ["-reaberto_em"]

    def __str__(self):
        return f"Reabertura de {self.quadro}"

class RemanejamentoDiario(models.Model):
    data = models.DateField()
    origem = models.ForeignKey(QuadroDiario, on_delete=models.PROTECT, related_name="remanejamentos_enviados")
    destino = models.ForeignKey(QuadroDiario, on_delete=models.PROTECT, related_name="remanejamentos_recebidos")
    colaborador = models.ForeignKey(Colaborador, on_delete=models.PROTECT)
    nome_registrado = models.CharField(max_length=150)
    lancamento_anterior = models.JSONField(default=dict, editable=False)
    criado_em = models.DateTimeField(auto_now_add=True)
    criado_por = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, editable=False)

    class Meta:
        verbose_name = "remanejamento diário"
        verbose_name_plural = "remanejamentos diários"
        constraints = [
            models.UniqueConstraint(fields=["data", "colaborador"], name="remanejamento_data_colaborador_unico"),
        ]

