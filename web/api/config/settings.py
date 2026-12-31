"""Settings for the website API. Everything deployment-specific comes from the environment.

    POKEML_CHECKPOINT   policy folder the bot plays with (default checkpoints/rl)
    POKEML_TEAMS        ready-made teams, also the bot's pool (default data/teams/test.jsonl)
    SHOWDOWN_SERVER     host:port of the Showdown server (default localhost:8000)
    SHOWDOWN_DIR        Showdown checkout, used to validate pasted teams (default ~/pokemon-showdown)
    BOT_DELAY           seconds the bot waits before each move (default 0)
    MAX_BATTLES         battles running at once (default 20)
    BATTLE_IDLE_MINUTES forfeit a battle nobody has looked at for this long (default 30)
    FRONTEND_BUILD      the built SvelteKit page, served at / (default web/frontend/build)
    DJANGO_SECRET_KEY, DJANGO_DEBUG, DJANGO_ALLOWED_HOSTS

Relative paths are taken from the repo root. There is no database: battles live in
the process's memory, so run a single process (threads are fine).
"""

import os
import sys
from pathlib import Path

API_DIR = Path(__file__).resolve().parent.parent
REPO = API_DIR.parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))  # for `import pokeml` under gunicorn as well as manage.py


def env_path(name: str, default: str) -> Path:
    path = Path(os.environ.get(name, default)).expanduser()
    return path if path.is_absolute() else REPO / path


DEBUG = os.environ.get("DJANGO_DEBUG", "1") == "1"
SECRET_KEY = os.environ.get("DJANGO_SECRET_KEY", "dev-only-not-secret" if DEBUG else "")
if not SECRET_KEY:
    raise RuntimeError("set DJANGO_SECRET_KEY when DJANGO_DEBUG=0")
ALLOWED_HOSTS = [h for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h]

INSTALLED_APPS = ["rest_framework", "drf_spectacular", "battles"]
MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.gzip.GZipMiddleware",  # the builder's dex is ~250 KB of JSON before compression
    "whitenoise.middleware.WhiteNoiseMiddleware",  # the page's JS, CSS and icons
    "django.middleware.common.CommonMiddleware",
]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
DATABASES: dict = {}
USE_TZ = True

REST_FRAMEWORK = {
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": [],
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "NUM_PROXIES": 1,  # Cloud Run appends the real client IP to X-Forwarded-For; the rest can be faked
    "DEFAULT_THROTTLE_RATES": {"new_battle": os.environ.get("NEW_BATTLE_RATE", "30/hour")},
}

SPECTACULAR_SETTINGS = {
    "TITLE": "pokeml battle API",
    "DESCRIPTION": "Play Gen 9 OU against the pokeml bot. The page polls GET /api/battles/{id}.",
    "VERSION": "1",
    "COMPONENT_SPLIT_REQUEST": True,
    "ENUM_NAME_OVERRIDES": {"BattleStatus": ["starting", "your_turn", "waiting", "finished", "error"]},
}

POKEML_CHECKPOINT = env_path("POKEML_CHECKPOINT", "checkpoints/rl")
POKEML_TEAMS = env_path("POKEML_TEAMS", "data/teams/test.jsonl")
SHOWDOWN_SERVER = os.environ.get("SHOWDOWN_SERVER", "localhost:8000")
SHOWDOWN_DIR = env_path("SHOWDOWN_DIR", "~/pokemon-showdown")
BOT_DELAY = float(os.environ.get("BOT_DELAY", "0"))
MAX_BATTLES = int(os.environ.get("MAX_BATTLES", "20"))
BATTLE_IDLE_MINUTES = float(os.environ.get("BATTLE_IDLE_MINUTES", "30"))

# The frontend is a static single-page app (web/frontend, `npm run build`). WhiteNoise serves its
# files from the site root; any other non-API path gets 200.html (battles.views.page).
FRONTEND_BUILD = env_path("FRONTEND_BUILD", "web/frontend/build")
STATIC_URL = "static/"
if FRONTEND_BUILD.is_dir():
    WHITENOISE_ROOT = FRONTEND_BUILD
WHITENOISE_IMMUTABLE_FILE_TEST = r"^.*/_app/immutable/"  # hashed file names: cache them forever

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {"console": {"class": "logging.StreamHandler"}},
    "root": {"handlers": ["console"], "level": "WARNING"},
}
