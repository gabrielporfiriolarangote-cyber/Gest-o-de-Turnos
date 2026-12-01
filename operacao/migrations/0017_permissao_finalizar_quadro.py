from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("operacao", "0016_colaborador_cpf_colaborador_data_nascimento_and_more")]
    operations = [migrations.AlterModelOptions(name="quadrodiario", options={
        "verbose_name": "quadro diário", "verbose_name_plural": "quadros diários",
        "ordering": ["-data", "turno__entrada"], "permissions": [('reabrir_quadrodiario', 'Pode reabrir quadro diário para correção'), ('cancelar_quadrodiario', 'Pode cancelar quadro diário'), ('finalizar_quadrodiario', 'Pode finalizar quadro diário')],
    })]
