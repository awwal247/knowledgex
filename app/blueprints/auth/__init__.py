from urllib.parse import urlparse

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ...extensions import db, limiter
from ...models import User
from ...services import auth_service

bp = Blueprint("auth", __name__)

# A real hash of a random string so unknown-email logins take the same time as known ones.
_DUMMY_HASH: str | None = None


def _dummy_check(password: str) -> None:
    from werkzeug.security import check_password_hash, generate_password_hash

    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = generate_password_hash("not-a-real-password", method="scrypt")
    check_password_hash(_DUMMY_HASH, password)


def _safe_next(target: str | None) -> str:
    """Only allow same-site relative redirects."""
    if not target:
        return url_for("dashboard.index")
    parsed = urlparse(target)
    if parsed.scheme or parsed.netloc or not target.startswith("/") or target.startswith("//"):
        return url_for("dashboard.index")
    return target


def _rotate_session() -> None:
    """Drop any pre-login session data so a fixed session id can't be reused."""
    session.clear()


@bp.route("/register", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        username = request.form.get("username", "")
        email = request.form.get("email", "")
        password = request.form.get("password", "")
        errors = auth_service.validate_registration(username, email, password)
        if password != request.form.get("confirm_password", ""):
            errors.append("Passwords don't match.")
        if not (request.form.get("accept_privacy") and request.form.get("accept_terms")):
            errors.append("Accept the Privacy Policy and Terms of Service to create an account.")
        if not auth_service.verify_turnstile(request.form.get("cf-turnstile-response")):
            errors.append("Complete the verification challenge and try again.")
        normalized = User.normalize_email(email)
        if not errors and User.query.filter_by(email=normalized).first():
            # Same message shape as success to avoid confirming which emails are registered.
            auth_service.audit("register_duplicate_email")
            db.session.commit()
            flash("If that email can be used, your account is ready. Sign in to continue.", "info")
            return redirect(url_for("auth.login"))
        if errors:
            for message in errors:
                flash(message, "error")
            return render_template("auth/register.html", username=username, email=email), 400
        user = auth_service.create_user(username, email, password)
        auth_service.audit("register", user_id=user.id)
        db.session.commit()
        flash("If that email can be used, your account is ready. Sign in to continue.", "info")
        return redirect(url_for("auth.login"))
    return render_template("auth/register.html")


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit("10 per 15 minutes", methods=["POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        email = User.normalize_email(request.form.get("email", ""))
        password = request.form.get("password", "")
        if not auth_service.verify_turnstile(request.form.get("cf-turnstile-response")):
            flash("Complete the verification challenge and try again.", "error")
            return render_template("auth/login.html", email=email), 400
        user = User.query.filter_by(email=email).first()
        if user is None:
            _dummy_check(password)
            valid = False
        else:
            valid = user.check_password(password) and user.deletion_requested_at is None
        if not valid:
            auth_service.audit("login_failed", user_id=user.id if user else None)
            db.session.commit()
            flash("Email or password is incorrect.", "error")
            return render_template("auth/login.html", email=email), 401
        next_url = _safe_next(request.args.get("next"))
        _rotate_session()
        login_user(user)
        auth_service.audit("login", user_id=user.id)
        db.session.commit()
        if auth_service.needs_new_consent(user):
            return redirect(url_for("auth.reconsent"))
        return redirect(next_url)
    return render_template("auth/login.html")


@bp.route("/consent", methods=["GET", "POST"])
@login_required
def reconsent():
    if not auth_service.needs_new_consent(current_user):
        return redirect(url_for("dashboard.index"))
    if request.method == "POST":
        if request.form.get("accept_privacy") and request.form.get("accept_terms"):
            auth_service.record_consent(current_user)
            auth_service.audit("consent_updated", user_id=current_user.id)
            db.session.commit()
            return redirect(url_for("dashboard.index"))
        flash("Accept both documents to continue.", "error")
    return render_template("auth/consent.html")


@bp.post("/logout")
@login_required
def logout():
    auth_service.audit("logout", user_id=current_user.id)
    db.session.commit()
    logout_user()
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/forgot-password", methods=["GET", "POST"])
@limiter.limit("5 per hour", methods=["POST"])
def forgot_password():
    if request.method == "POST":
        if not auth_service.verify_turnstile(request.form.get("cf-turnstile-response")):
            flash("Complete the verification challenge and try again.", "error")
            return render_template("auth/forgot_password.html"), 400
        user = User.query.filter_by(email=User.normalize_email(request.form.get("email", ""))).first()
        if user is not None and user.deletion_requested_at is None:
            token = auth_service.make_reset_token(user)
            link = url_for("auth.reset_password", token=token, _external=True)
            auth_service.send_email(
                user.email,
                "Reset your KnowledgeX password",
                f"Use this link within one hour to choose a new password:\n\n{link}\n\n"
                "If you didn't ask for this, you can ignore this email.",
            )
            auth_service.audit("password_reset_requested", user_id=user.id)
            db.session.commit()
        flash("If that email has an account, a reset link is on its way.", "info")
        return redirect(url_for("auth.login"))
    return render_template("auth/forgot_password.html")


@bp.route("/reset-password", methods=["GET", "POST"])
@limiter.limit("10 per hour", methods=["POST"])
def reset_password():
    token = request.args.get("token") or request.form.get("token", "")
    user = auth_service.read_reset_token(token) if token else None
    if user is None:
        flash("That reset link is invalid or has expired. Request a new one.", "error")
        return redirect(url_for("auth.forgot_password"))
    if request.method == "POST":
        password = request.form.get("password", "")
        errors = auth_service.validate_password(password)
        if password != request.form.get("confirm_password", ""):
            errors.append("Passwords don't match.")
        if not auth_service.verify_turnstile(request.form.get("cf-turnstile-response")):
            errors.append("Complete the verification challenge and try again.")
        if errors:
            for message in errors:
                flash(message, "error")
            return render_template("auth/reset_password.html", token=token), 400
        user.set_password(password)
        auth_service.audit("password_reset", user_id=user.id)
        db.session.commit()
        flash("Password updated. Sign in with your new password.", "success")
        return redirect(url_for("auth.login"))
    return render_template("auth/reset_password.html", token=token)


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        action = request.form.get("action")
        if action == "username":
            name = request.form.get("username", "").strip()
            if 2 <= len(name) <= 64:
                current_user.username = name
                db.session.commit()
                flash("Username updated.", "success")
            else:
                flash("Username must be 2 to 64 characters.", "error")
        elif action == "password":
            if not current_user.check_password(request.form.get("current_password", "")):
                flash("Current password is incorrect.", "error")
            else:
                new = request.form.get("new_password", "")
                errors = auth_service.validate_password(new)
                if new != request.form.get("confirm_password", ""):
                    errors.append("Passwords don't match.")
                if errors:
                    for message in errors:
                        flash(message, "error")
                else:
                    current_user.set_password(new)
                    auth_service.audit("password_changed", user_id=current_user.id)
                    db.session.commit()
                    # The session id embeds a password fragment, so sign in again with the new one.
                    logout_user()
                    session.clear()
                    flash("Password changed. Sign in again.", "success")
                    return redirect(url_for("auth.login"))
        return redirect(url_for("auth.profile"))
    return render_template("auth/profile.html")


@bp.get("/privacy-policy")
def privacy_policy():
    return render_template("legal/privacy.html")


@bp.get("/terms-of-service")
def terms_of_service():
    return render_template("legal/terms.html")
