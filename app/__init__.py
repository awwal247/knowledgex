# knowledgex/app/__init__.py
"""KnowledgeX application factory."""
import logging
import os
import secrets
from datetime import datetime, timedelta, timezone

from flask import Flask, g, jsonify, render_template, request, session
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import ConfigError, get_config
from .extensions import csrf, db, limiter, login_manager, migrate


def create_app(config_name: str | None = None) -> Flask:
    app = Flask(__name__, instance_relative_config=True)
    config = get_config(config_name)
    app.config.from_object(config)

    os.makedirs(app.instance_path, exist_ok=True)
    for key in ("QUARANTINE_DIR", "LOCAL_STORAGE_DIR"):
        os.makedirs(app.config[key], exist_ok=True)

    _configure_logging(app)
    _configure_proxies(app)

    db.init_app(app)
    migrate.init_app(app, db)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)

    from . import models  # noqa: F401  (register models for migrations)

    _register_blueprints(app)
    _register_hooks(app)
    _register_error_handlers(app)
    _register_cli(app)
    return app


def _configure_logging(app: Flask) -> None:
    level = logging.DEBUG if app.debug else logging.INFO
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def _configure_proxies(app: Flask) -> None:
    hops = app.config.get("TRUSTED_PROXY_COUNT", 0)
    if hops > 0:
        # Only trust forwarded headers from the configured number of proxies.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=hops, x_proto=hops, x_host=hops)


def _register_blueprints(app: Flask) -> None:
    from .blueprints.analysis import bp as analysis_bp
    from .blueprints.api import bp as api_bp
    from .blueprints.auth import bp as auth_bp
    from .blueprints.chat import bp as chat_bp
    from .blueprints.conversion import bp as conversion_bp
    from .blueprints.dashboard import bp as dashboard_bp
    from .blueprints.documents import bp as documents_bp
    from .blueprints.editing import bp as editing_bp
    from .blueprints.privacy import bp as privacy_bp
    from .blueprints.settings import bp as settings_bp

    for blueprint in (
        auth_bp,
        privacy_bp,
        dashboard_bp,
        documents_bp,
        chat_bp,
        analysis_bp,
        editing_bp,
        conversion_bp,
        settings_bp,
        api_bp,
    ):
        app.register_blueprint(blueprint)


def _register_hooks(app: Flask) -> None:
    @app.before_request
    def _csp_nonce_and_session_expiry():
        g.csp_nonce = secrets.token_urlsafe(16)

        if request.endpoint == "static":
            return None
        now = datetime.now(timezone.utc)
        session.permanent = True

        started = session.get("started_at")
        last_seen = session.get("last_seen")
        if started:
            started_dt = datetime.fromisoformat(started)
            if now - started_dt > timedelta(hours=app.config["SESSION_ABSOLUTE_HOURS"]):
                session.clear()
        if last_seen:
            last_dt = datetime.fromisoformat(last_seen)
            if now - last_dt > timedelta(minutes=app.config["SESSION_IDLE_MINUTES"]):
                session.clear()
        if "started_at" not in session:
            session["started_at"] = now.isoformat()
        session["last_seen"] = now.isoformat()
        return None

    @app.after_request
    def _security_headers(response):
        nonce = getattr(g, "csp_nonce", "")
        csp = (
            "default-src 'self'; "
            f"script-src 'self' 'nonce-{nonce}' https://challenges.cloudflare.com; "
            "style-src 'self' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data:; "
            "connect-src 'self'; "
            "frame-src https://challenges.cloudflare.com; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        response.headers["Content-Security-Policy"] = csp
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if request.is_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.path.startswith("/api/") or request.mimetype == "application/json":
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.context_processor
    def _template_globals():
        return {
            "csp_nonce": getattr(g, "csp_nonce", ""),
            "turnstile_site_key": app.config.get("TURNSTILE_SITE_KEY", ""),
            "privacy_version": app.config["PRIVACY_POLICY_VERSION"],
            "terms_version": app.config["TERMS_VERSION"],
        }

    @app.get("/healthz")
    @limiter.exempt
    def healthz():
        return jsonify(status="ok")

    @app.get("/readyz")
    @limiter.exempt
    def readyz():
        try:
            db.session.execute(db.text("SELECT 1"))
        except Exception:
            app.logger.exception("Readiness check failed")
            return jsonify(status="unavailable"), 503
        return jsonify(status="ready")


def _register_error_handlers(app: Flask) -> None:
    def _wants_json() -> bool:
        return request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json"

    def _handle(code: int, title: str, message: str):
        if _wants_json():
            return jsonify(error={"code": code, "message": message}), code
        return render_template("error.html", code=code, title=title, message=message), code

    @app.errorhandler(400)
    def bad_request(_e):
        return _handle(400, "Request not valid", "The request could not be understood.")

    @app.errorhandler(401)
    def unauthorized(_e):
        return _handle(401, "Sign in required", "Sign in to continue.")

    @app.errorhandler(403)
    def forbidden(_e):
        return _handle(403, "Not allowed", "You don't have access to this.")

    @app.errorhandler(404)
    def not_found(_e):
        return _handle(404, "Not found", "That page or item doesn't exist.")

    @app.errorhandler(413)
    def too_large(_e):
        limit = app.config["MAX_UPLOAD_MB"]
        return _handle(413, "File too large", f"Files can be up to {limit} MB.")

    @app.errorhandler(429)
    def rate_limited(_e):
        return _handle(429, "Too many requests", "Wait a moment, then try again.")

    @app.errorhandler(500)
    def server_error(_e):
        db.session.rollback()
        return _handle(500, "Something went wrong", "We couldn't complete that. Try again shortly.")


def _register_cli(app: Flask) -> None:
    import click

    @app.cli.command("init-db")
    def init_db_command():
        """Create tables directly (development only; use `flask db upgrade` otherwise)."""
        if app.config["ENV_NAME"] == "production":
            raise click.ClickException("Use `flask db upgrade` in production.")
        db.create_all()
        click.echo("Database tables created.")

    @app.cli.command("process-deletions")
    def process_deletions_command():
        """Finish account deletions that were interrupted (for example by a storage outage)."""
        from .services import privacy_service

        deleted, pending = privacy_service.process_pending_deletions(app.config)
        click.echo(f"Deleted {deleted} account(s); {pending} still pending.")


__all__ = ["create_app", "ConfigError"]
