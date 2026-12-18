"""
Django settings for yuzme_projesi project.
"""

from pathlib import Path
import os
import sys

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent
ROOT_DIR = BASE_DIR.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# .env dosyasını otomatik yükle (hem ROOT hem BASE klasörünü kontrol eder)
try:
    from dotenv import load_dotenv
    load_dotenv(ROOT_DIR / ".env")
    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass

# SECURITY WARNING: keep the secret key used in production secret!
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "django-insecure-$vh4iepyft^#^0)ig6v#v-ivj1!v56^!01@857u55_b17$n_ri")

# SECURITY WARNING: don't run with debug turned on in production!
DEBUG = os.environ.get("DJANGO_DEBUG", "False").lower() in ("true", "1", "yes")
DISABLE_API_CACHE = os.environ.get("DISABLE_API_CACHE", "False").lower() in ("true", "1", "yes")

ALLOWED_HOSTS = ["*"]
CSRF_TRUSTED_ORIGINS = [
    "https://*.sslip.io",
    "https://*.duckdns.org",
    "https://yuzme.duckdns.org",
    "http://130.61.177.72",
    "https://130.61.177.72",
]

# Application definition
INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "sonuclar",
    "mobile_api",
]

MIDDLEWARE = [
    "mobile_api.utils.MobileApiCorsMiddleware",
    "django.middleware.gzip.GZipMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "yuzme_projesi.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "yuzme_projesi.wsgi.application"

# Database
DATABASE_DIR = BASE_DIR.parent / "database"
_env_db_path = os.environ.get("YUZME_DB_PATH", "").strip()
_default_db_name = "yuzme_server_copy.db" if (DATABASE_DIR / "yuzme_server_copy.db").exists() else "yuzme_veritabani.db"
_env_db_name = os.environ.get("YUZME_DB_NAME", _default_db_name).strip() or _default_db_name
DB_FILE = Path(_env_db_path) if _env_db_path else (DATABASE_DIR / _env_db_name)
if not DB_FILE.exists() or DB_FILE.stat().st_size < 100000:
    fallback_db = BASE_DIR / _env_db_name
    if fallback_db.exists() and fallback_db.stat().st_size > 100000:
        DB_FILE = fallback_db

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DB_FILE,
        "OPTIONS": {
            "timeout": 60,
        },
    }
}

# Redis Cache + Güçlü Geri Dönüş (Failover: Redis kapalıysa veya django_redis kurulu değilse LocMemCache'e düşer)
import importlib.util as _importlib_util

REDIS_URL = os.environ.get("REDIS_URL", "redis://127.0.0.1:6379/0")
DJANGO_REDIS_IGNORE_EXCEPTIONS = True
DJANGO_REDIS_LOG_IGNORED_EXCEPTIONS = True

if _importlib_util.find_spec("django_redis") is not None:
    CACHES = {
        "default": {
            "BACKEND": "django_redis.cache.RedisCache",
            "LOCATION": REDIS_URL,
            "TIMEOUT": 600,  # 10 dakika varsayılan önbellek süresi
            "KEY_PREFIX": "yuzme",
            "OPTIONS": {
                "CLIENT_CLASS": "django_redis.client.DefaultClient",
                "COMPRESSOR": "django_redis.compressors.zlib.ZlibCompressor",
                "IGNORE_EXCEPTIONS": True,
                "SOCKET_CONNECT_TIMEOUT": 1,
                "SOCKET_TIMEOUT": 1,
                "CONNECTION_POOL_KWARGS": {
                    "max_connections": 64,
                    "retry_on_timeout": True,
                    "health_check_interval": 30,
                },
            },
        }
    }
else:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.locmem.LocMemCache",
            "LOCATION": "yuzme-local-cache",
            "TIMEOUT": 600,
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]

# Internationalization
LANGUAGE_CODE = "tr"
TIME_ZONE = "Europe/Istanbul"
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"] if (BASE_DIR / "static").exists() else []

# Media files (APK uploads, documents)
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"

# Adil Kulüp Başarı Kartı Motoru (Fair Club Achievement Engine) Yapılandırması
CLUB_CARDS_FONT_DIR = Path(
    os.environ.get(
        "CLUB_CARDS_FONT_DIR",
        str(ROOT_DIR / "swim_mobile_app" / "assets" / "fonts"),
    )
)
CLUB_CARDS_FONTS = {
    "display_extrabold": CLUB_CARDS_FONT_DIR / "PlusJakartaSans-800.ttf",
    "display_bold": CLUB_CARDS_FONT_DIR / "PlusJakartaSans-700.ttf",
    "body_bold": CLUB_CARDS_FONT_DIR / "Inter-Bold.ttf",
    "body_semibold": CLUB_CARDS_FONT_DIR / "Inter-SemiBold.ttf",
    "body_medium": CLUB_CARDS_FONT_DIR / "Inter-Medium.ttf",
    "body_regular": CLUB_CARDS_FONT_DIR / "Inter-Regular.ttf",
    "mono_bold": CLUB_CARDS_FONT_DIR / "JetBrainsMono-700.ttf",
    "mono_medium": CLUB_CARDS_FONT_DIR / "JetBrainsMono-500.ttf",
}
CLUB_CARDS_CONFIG = {
    "min_valid_starts": 8,
    "min_rank_group_size": 5,
    "min_pb_athletes": 4,
    "min_baseline_athletes": 3,
    "pb_eb_shrinkage_k": 3.0,
    "pb_athlete_weight_cap": 3,
    "b_eb_shrinkage_k": 3.0,
    "b_athlete_weight_cap": 3,
    "b_baseline_days": 365,
    "min_depth_athletes": 5,
    "min_z_prior_races": 3,
    "z_lookback_races": 5,
    "z_threshold": 1.5,
    "mad_outlier_multiplier": 4.0,
    "wilson_z": 1.96,
    "eb_shrinkage_k": 8.0,
    "baseline_days": 180,
    "depth_weight": 0.6,
    "stability_weight": 0.4,
    "depth_athlete_score_mode": "sum",  # "sum" veya "best"
    "youth_share_weight": 0.5,
    "youth_rudolph_weight": 0.5,
    "max_cards_per_club": 2,
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
