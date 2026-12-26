"""Signing in, and the accounts of a household."""
from __future__ import annotations

import hmac
from functools import wraps
from typing import Optional

import click
from flask import (
    Blueprint, Flask, abort, flash, g, jsonify, make_response, redirect, render_template, request, session, url_for,
)
from flask_babel import gettext as _
from flask_wtf.csrf import CSRFError

from ..access import get_person, my_people, own_person
from ..extensions import db
from ..i18n import current_language
from ..models import Household, User
from ..services.accounts import (
    LINK_DAYS, MIN_PASSWORD, AccountError, check_login, create_first_account, create_link, find_link, find_user,
    needs_setup, remove_household, remove_user, set_password, use_link,
)
from ..services.login_limit import WINDOW_MINUTES, forgive, start_attempt

bp = Blueprint("account", __name__)

# Everything else needs an account.
PUBLIC_ENDPOINTS = {
    "static", "main.set_language", "account.login", "account.log_in", "account.setup", "account.create_first",
    "account.join", "account.accept", "main.service_worker",
}


def _signed_in_user() -> Optional[User]:
    user = db.session.get(User, session["user_id"]) if "user_id" in session else None
    if user and hmac.compare_digest(user.session_key, session.get("session_key", "")):
        return user
    return None


def _sign_in(user: User) -> None:
    session.clear()
    session.permanent = True
    session.update(user_id=user.id, session_key=user.session_key, language=user.language)


def _wants_json() -> bool:
    return request.path.startswith("/api/") or request.is_json


def _local_path(path: str) -> str:
    """Only ever continue to a page of this app."""
    if path.startswith("/") and not path.startswith(("//", "/\\")) and path.isprintable():
        return path
    return url_for("main.list_trips")


def init_accounts(app: Flask) -> None:
    app.register_blueprint(bp)

    @app.before_request
    def require_account():
        g.user = None if request.endpoint == "static" else _signed_in_user()
        if g.user or request.endpoint in PUBLIC_ENDPOINTS:
            return None
        if _wants_json():
            return jsonify({"ok": False, "error": _("Sign in again.")}), 401
        if needs_setup():
            return redirect(url_for("account.setup"))
        came_from = request.full_path.rstrip("?") if request.method == "GET" and request.path != "/" else None
        return redirect(url_for("account.login", next=came_from))

    @app.errorhandler(CSRFError)
    def refused_form(error):
        message = _("This page was open for too long. Please try again.")
        if _wants_json():
            return jsonify({"ok": False, "error": message}), 400
        return render_template("message.html", message=message), 400

    @app.errorhandler(OverflowError)  # a number in the address that no database can hold
    @app.errorhandler(404)
    def missing_page(error):
        message = _("This page does not exist, or was deleted.")
        if _wants_json():
            return jsonify({"ok": False, "error": message}), 404
        return render_template("message.html", message=message), 404

    @app.cli.command("reset-link")
    @click.argument("name")
    def reset_link(name):
        """Print a link with which NAME can choose a new password."""
        user = find_user(name)
        if not user:
            raise click.ClickException(f"There is no account called {name!r}.")
        token = create_link(user.household_id, user)
        with app.test_request_context():
            path = url_for("account.join", token=token)
        click.echo(f"Open this on your WhatToPack address, within {LINK_DAYS} days:\n{path}")


def owner_only(view):
    @wraps(view)
    def checked(*args, **kwargs):
        if not g.user.is_owner:
            abort(403)
        return view(*args, **kwargs)
    return checked


def admin_only(view):
    @wraps(view)
    def checked(*args, **kwargs):
        if not g.user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return checked


@bp.get("/login")
def login():
    if g.user:
        return redirect(url_for("main.list_trips"))
    if needs_setup():
        return redirect(url_for("account.setup"))
    return render_template("login.html", next=request.args.get("next", ""), name="")


@bp.post("/login")
def log_in():
    name, next_page = request.form.get("name", ""), request.form.get("next", "")
    attempt = start_attempt(name, request.remote_addr)
    if attempt is None:
        flash(_("Too many wrong passwords. Try again in %(minutes)s minutes.", minutes=WINDOW_MINUTES), "error")
        return render_template("login.html", next=next_page, name=name), 429
    user = check_login(name, request.form.get("password", ""))
    if not user:
        flash(_("This name and password do not match."), "error")
        return render_template("login.html", next=next_page, name=name), 401
    forgive(attempt)
    _sign_in(user)
    return redirect(_local_path(next_page))


@bp.post("/logout")
def log_out():
    language = current_language()
    session.clear()
    session["language"] = language
    return redirect(url_for("account.login"))


def _choose(title: str, intro: str, ask_name: bool, name: str = "", status: int = 200):
    return render_template(
        "choose_password.html", title=title, intro=intro, ask_name=ask_name, name=name, min_password=MIN_PASSWORD,
    ), status


def _refuse_public_setup() -> None:
    """The first account owns everything, so a visitor from the internet may not make it."""
    if "Tailscale-Funnel-Request" in request.headers:
        abort(_message(_("WhatToPack is not ready yet."), 403))


def _setup_page(**kwargs):
    return _choose(
        _("Welcome"), _("Make the first account. You can invite the others afterwards."), ask_name=True, **kwargs,
    )


@bp.get("/setup")
def setup():
    _refuse_public_setup()
    return _setup_page() if needs_setup() else redirect(url_for("account.login"))


@bp.post("/setup")
def create_first():
    _refuse_public_setup()
    if not needs_setup():
        return redirect(url_for("account.login"))
    name = request.form.get("name", "")
    try:
        user = create_first_account(name, request.form.get("password", ""), current_language())
    except AccountError as exc:
        flash(str(exc), "error")
        return _setup_page(name=name, status=400)
    _sign_in(user)
    return redirect(url_for("people.people_page"))


def _link_or_message(token: str):
    link = find_link(token)
    if not link:
        abort(_message(_("This link does not work any more. Ask for a new one."), 404))
    return link


def _message(message: str, status: int):
    return make_response(render_template("message.html", message=message), status)


def _join_page(link, **kwargs):
    if link.user:
        intro = _("Choose a new password for %(name)s.", name=link.user.name)
        return _choose(_("New password"), intro, ask_name=False, **kwargs)
    if not link.household:
        intro = _("Make your account. Your household gets its own trips, people and rules.")
        return _choose(_("Welcome"), intro, ask_name=True, **kwargs)
    return _choose(_("Welcome"), _("Make your account to see and tick off the packing lists."), ask_name=True, **kwargs)


@bp.get("/join/<token>")
def join(token):
    return _join_page(_link_or_message(token))


@bp.post("/join/<token>")
def accept(token):
    link = _link_or_message(token)
    name = request.form.get("name", "")
    try:
        user = use_link(link, name, request.form.get("password", ""), current_language())
    except AccountError as exc:
        flash(str(exc), "error")
        return _join_page(link, name=name, status=400)
    _sign_in(user)
    return redirect(url_for("main.list_trips"))


def _account_page(**kwargs):
    members = User.query.filter_by(household_id=g.user.household_id).order_by(User.id).all()
    others = []
    if g.user.is_owner:
        for household in Household.query.filter(Household.id != g.user.household_id).order_by(Household.id):
            people = User.query.filter_by(household_id=household.id).order_by(User.id).all()
            others.append({"id": household.id, "names": ", ".join(u.name for u in people)})
    return render_template(
        "account.html", people=my_people().all(), me=own_person(), members=members, others=others, min_password=MIN_PASSWORD, link_days=LINK_DAYS, **kwargs,
    )


def _get_member(user_id: int) -> User:
    return User.query.filter_by(id=user_id, household_id=g.user.household_id).first_or_404()


@bp.get("/account")
def account_page():
    return _account_page()


@bp.post("/account/person")
def choose_person():
    person_id = request.form.get("person_id", type=int)
    g.user.person_id = get_person(person_id).id if person_id else None
    db.session.commit()
    flash(_("Saved. Your own list opens first."), "success")
    return redirect(url_for("account.account_page"))


@bp.post("/account/password")
def change_password():
    if not check_login(g.user.name, request.form.get("current", "")):
        flash(_("Your current password is not right."), "error")
        return _account_page(), 400
    try:
        set_password(g.user, request.form.get("password", ""))
    except AccountError as exc:
        flash(str(exc), "error")
        return _account_page(), 400
    db.session.commit()
    _sign_in(g.user)
    flash(_("Your password was changed. Other devices have to sign in again."), "success")
    return redirect(url_for("account.account_page"))


@bp.post("/account/invite")
@admin_only
def invite():
    token = create_link(g.user.household_id)
    return _account_page(link=url_for("account.join", token=token, _external=True), link_for=None)


@bp.post("/account/members/<int:user_id>/reset")
@admin_only
def reset_member(user_id):
    member = _get_member(user_id)
    token = create_link(member.household_id, member)
    return _account_page(link=url_for("account.join", token=token, _external=True), link_for=member.name)


@bp.post("/account/members/<int:user_id>/remove")
@admin_only
def remove_member(user_id):
    member = _get_member(user_id)
    if member.id == g.user.id:
        abort(400)
    name = member.name
    remove_user(member)
    flash(_("The account of %(name)s was removed. Trips and people stay.", name=name), "success")
    return redirect(url_for("account.account_page"))


# Other households: only the owner of this WhatToPack, who does not see their trips.

@bp.post("/account/households")
@owner_only
def invite_household():
    token = create_link(None)
    return _account_page(link=url_for("account.join", token=token, _external=True), link_for=None)


def _get_other_household(household_id: int) -> Household:
    return Household.query.filter(
        Household.id == household_id, Household.id != g.user.household_id
    ).first_or_404()


@bp.post("/account/households/<int:household_id>/reset")
@owner_only
def reset_household_manager(household_id):
    household = _get_other_household(household_id)
    manager = User.query.filter_by(household_id=household.id, is_admin=True).first_or_404()
    token = create_link(household.id, manager)
    return _account_page(link=url_for("account.join", token=token, _external=True), link_for=manager.name)


@bp.post("/account/households/<int:household_id>/remove")
@owner_only
def remove_other_household(household_id):
    remove_household(_get_other_household(household_id))
    flash(_("The household and all its trips were removed."), "success")
    return redirect(url_for("account.account_page"))
