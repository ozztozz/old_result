from django.apps import AppConfig


class MobileApiConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'mobile_api'
    verbose_name = 'Mobile REST API (v1)'

    def ready(self) -> None:
        # ML modeli ve Parquet verisi izole yuzme-ml.service (127.0.0.1:8002) tarafından yüklenir.
        return


