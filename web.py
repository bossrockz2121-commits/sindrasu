import functools
import os

from flask import (
    Flask,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

import db

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(24).hex()

PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "").strip()


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("auth"):
            return redirect(url_for("login"))
        return view(*args, **kwargs)

    return wrapped


@app.route("/login", methods=["GET", "POST"])
def login():
    error = None
    if request.method == "POST":
        given = request.form.get("password", "")
        if PASSWORD and given == PASSWORD:
            session["auth"] = True
            return redirect(url_for("dashboard"))
        error = "Wrong password"
    return render_template("login.html", error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def dashboard():
    return render_template(
        "dashboard.html",
        guilds=db.guild_rows(),
        stats=db.stats(),
        recent=db.recent_verified(30),
    )


@app.route("/api/stats")
@login_required
def api_stats():
    return jsonify(
        {
            "stats": db.stats(),
            "guilds": db.guild_rows(),
            "recent": db.recent_verified(50),
        }
    )


@app.route("/health")
def health():
    return "alive"
