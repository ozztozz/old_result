from django.db import migrations, models


def _add_tur_column(schema_editor, table_name):
    with schema_editor.connection.cursor() as cursor:
        tables = schema_editor.connection.introspection.table_names(cursor)
    if table_name not in tables:
        return
    with schema_editor.connection.cursor() as cursor:
        columns = {
            column.name
            for column in schema_editor.connection.introspection.get_table_description(
                cursor,
                table_name,
            )
        }
        if "tur" not in columns:
            schema_editor.execute(
                f"ALTER TABLE {table_name} ADD COLUMN tur varchar(50) NULL"
            )


def _remove_tur_column(schema_editor, table_name):
    with schema_editor.connection.cursor() as cursor:
        tables = schema_editor.connection.introspection.table_names(cursor)
    if table_name not in tables:
        return
    with schema_editor.connection.cursor() as cursor:
        columns = {
            column.name
            for column in schema_editor.connection.introspection.get_table_description(
                cursor,
                table_name,
            )
        }
        if "tur" in columns:
            schema_editor.execute(
                f"ALTER TABLE {table_name} DROP COLUMN tur"
            )


def add_tur_columns(apps, schema_editor):
    _add_tur_column(schema_editor, "canli_yaris_dosyalari")
    _add_tur_column(schema_editor, "yaris_sonuclari")


def remove_tur_columns(apps, schema_editor):
    _remove_tur_column(schema_editor, "canli_yaris_dosyalari")
    _remove_tur_column(schema_editor, "yaris_sonuclari")


class Migration(migrations.Migration):

    dependencies = [
        ("sonuclar", "0009_canliyarisdosya_tahmini_saat_yarissonucu_tahmini_saat"),
    ]

    operations = [
        migrations.SeparateDatabaseAndState(
            database_operations=[
                migrations.RunPython(
                    add_tur_columns,
                    remove_tur_columns,
                ),
            ],
            state_operations=[
                migrations.AddField(
                    model_name="canliyarisdosya",
                    name="tur",
                    field=models.CharField(
                        blank=True,
                        max_length=50,
                        null=True,
                        verbose_name="Yarış Turu",
                    ),
                ),
                migrations.AddField(
                    model_name="yarissonucu",
                    name="tur",
                    field=models.CharField(
                        blank=True,
                        max_length=50,
                        null=True,
                        verbose_name="Yarış Turu",
                    ),
                ),
            ],
        ),
    ]
