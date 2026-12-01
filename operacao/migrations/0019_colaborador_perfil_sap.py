from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("operacao", "0018_permissao_enviar_informativo")]
    operations = [
        migrations.AddField(
            model_name="colaborador",
            name="perfil_sap",
            field=models.CharField(
                "perfil de autorização SAP", max_length=255, blank=True, default="",
                help_text="Perfil de autorização SAP atribuído ao colaborador.",
            ),
        ),
    ]
