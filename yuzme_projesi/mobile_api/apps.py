import sys
from pathlib import Path
from django.apps import AppConfig


class MobileApiConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'mobile_api'
    verbose_name = 'Mobile REST API (v1)'

    def ready(self) -> None:
        # Yönetim komutları dışında TyfPredictService singleton'ını RAM'de ısıt
        skip_cmds = {'migrate', 'makemigrations', 'collectstatic', 'check', 'shell'}
        if any(cmd in sys.argv for cmd in skip_cmds):
            return
        try:
            repo_root = str(Path(__file__).resolve().parent.parent.parent)
            if repo_root not in sys.path:
                sys.path.insert(0, repo_root)
            from tyf_perf_engine.services.predict_service import TyfPredictService
            TyfPredictService.get_instance()
        except Exception:
            pass


