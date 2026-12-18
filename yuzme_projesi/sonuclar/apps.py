from django.apps import AppConfig
from django.db import connections
from django.db.backends.signals import connection_created


def _configure_sqlite_performance(sender=None, connection=None, **kwargs):
    """Her SQLite bağlantısında RAM/mmap odaklı yüksek performans PRAGMA'larını uygular."""
    if connection is None or connection.vendor != "sqlite":
        return
    try:
        with connection.cursor() as cur:
            cur.execute("PRAGMA journal_mode=WAL;")
            cur.execute("PRAGMA synchronous=NORMAL;")
            cur.execute("PRAGMA cache_size=-64000;")       # 64 MB sayfa önbelleği
            cur.execute("PRAGMA mmap_size=536870912;")     # 512 MB memory-mapped I/O (tüm DB RAM'de)
            cur.execute("PRAGMA temp_store=MEMORY;")
            cur.execute("PRAGMA busy_timeout=60000;")
    except Exception:
        pass


class SonuclarConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "sonuclar"

    def ready(self):
        from .sqlite_tr import register_sqlite_tr_functions

        # Yeni açılacak veritabanı bağlantılarına kaydet
        connection_created.connect(register_sqlite_tr_functions)
        connection_created.connect(_configure_sqlite_performance)

        # Mevcut aktif bağlantılar varsa onları da güncelle
        for conn in connections.all():
            if conn.vendor == "sqlite" and conn.connection:
                register_sqlite_tr_functions(connection=conn)
                _configure_sqlite_performance(connection=conn)
