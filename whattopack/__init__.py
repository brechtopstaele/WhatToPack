from __future__ import annotations

import os
import secrets
from pathlib import Path
from typing import Any, Mapping, Optional

from flask import Flask
from flask_migrate import Migrate
from flask_wtf.csrf import CSRFProtect
from werkzeug.middleware.proxy_fix import ProxyFix

from .blueprints.account import init_accounts
from .blueprints.items import bp as items_bp
from .blueprints.main import bp as main_bp
from .blueprints.people import bp as people_bp
from .blueprints.places import bp as places_bp
from .blueprints.rules import bp as rules_bp
from .extensions import db
from .i18n import init_i18n

MIGRATIONS_DIR = Path(__file__).resolve().parent.parent / "migrations"


def _secret_key(instance_dir: Path) -> str:
    """Use SECRET_KEY from the environment, or a random key kept in the instance folder."""
    key = os.environ.get("SECRET_KEY")
    if key:
        return key
    path = instance_dir / "secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32), encoding="utf-8")
        path.chmod(0o600)
    return path.read_text(encoding="utf-8").strip()


def create_app(config: Optional[Mapping[str, Any]] = None, instance_path: Optional[str] = None) -> Flask:
    app = Flask(
        __name__, instance_relative_config=True,
        instance_path=instance_path or os.environ.get("WHATTOPACK_DATA"),
    )
    instance_dir = Path(app.instance_path)
    instance_dir.mkdir(parents=True, exist_ok=True)

    app.config["SECRET_KEY"] = _secret_key(instance_dir)
    app.config["SQLALCHEMY_DATABASE_URI"] = os.environ.get(
        "DATABASE_URL", f"sqlite:///{(instance_dir / 'packpal.sqlite').as_posix()}"
    )
    app.config["HOME_COUNTRY"] = os.environ.get("HOME_COUNTRY", "BE").strip().upper()
    app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["WTF_CSRF_TIME_LIMIT"] = None  # forms work as long as you are signed in
    if os.environ.get("BEHIND_HTTPS") == "1":
        # A proxy on this machine handles HTTPS and passes on the address people use.
        app.config["SESSION_COOKIE_SECURE"] = True
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.config.update(config or {})

    db.init_app(app)
    Migrate(app, db, directory=str(MIGRATIONS_DIR))
    init_i18n(app)
    CSRFProtect(app)
    init_accounts(app)

    app.register_blueprint(main_bp)
    app.register_blueprint(items_bp)
    app.register_blueprint(people_bp)
    app.register_blueprint(rules_bp)
    app.register_blueprint(places_bp)

    @app.after_request
    def add_security_headers(response):
        # The app may be reachable from the internet, but is not meant to be found there.
        response.headers.setdefault("X-Robots-Tag", "noindex, nofollow")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    return app
