import functools
import os

from flask import (
    Flask,
    jsonify,
    redirect,
    render_template_string,
    request,
    session,
    url_for,
)

import db

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(24).hex()

PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "").strip()
DEFAULT_PASSWORDS = {"avsvasaontop", "dashboardpassword"}


def normalize(value: str) -> str:
    """Spaces, quotes and case never matter."""
    cleaned = "".join(str(value).split())
    return cleaned.strip("\"'`").lower()


def password_ok(given: str) -> bool:
    key = normalize(given)
    if not key:
        return False
    if PASSWORD and key == normalize(PASSWORD):
        return True
    return key in DEFAULT_PASSWORDS


PASSWORD_KEY = normalize(PASSWORD) or "default"

print(
    f"[web] password source: {'env' if PASSWORD else 'default'} "
    f"(accepts: env value, avsvasaontop, dashboardpassword)",
    flush=True,
)


LOGIN_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>LOTTIE</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0; min-height: 100vh; display: grid; place-items: center;
    font-family: ui-monospace, "SF Mono", Consolas, monospace;
    background: radial-gradient(circle at 50% 0%, #1b2340 0%, #0a0d16 60%);
    color: #e6ebff;
  }
  form {
    width: min(92vw, 360px); padding: 32px;
    background: #111729; border: 1px solid #253055; border-radius: 14px;
    box-shadow: 0 20px 60px rgba(0,0,0,.55);
  }
  h1 { margin: 0 0 24px; font-size: 30px; letter-spacing: 6px; text-align: center; font-weight: 700; }
  input {
    width: 100%; padding: 12px 14px; border-radius: 9px;
    border: 1px solid #2c3860; background: #0b1020; color: #e6ebff;
    font: inherit; font-size: 14px;
  }
  input:focus { outline: none; border-color: #5865f2; }
  button {
    width: 100%; margin-top: 14px; padding: 12px; border: 0; border-radius: 9px;
    background: #5865f2; color: #fff; font: inherit; font-weight: 700;
    cursor: pointer; letter-spacing: .4px;
  }
  button:hover { background: #4752c4; }
  .err { margin: 14px 0 0; font-size: 12px; color: #ff6b6b; }
</style>
</head>
<body>
  <form method="post">
    <h1>LOTTIE</h1>
    <input type="password" name="password" placeholder="Password" autofocus autocomplete="current-password">
    <button type="submit">Enter</button>
    {% if error %}<p class="err">{{ error }}</p>{% endif %}
  </form>
</body>
</html>
"""


DASHBOARD_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Verify Panel - Dashboard</title>
<style>
  :root { color-scheme: dark; }
  * { box-sizing: border-box; }
  body {
    margin: 0; padding: 28px 20px 60px;
    font-family: ui-monospace, "SF Mono", Consolas, monospace;
    background: #0a0d16; color: #e6ebff;
  }
  header {
    max-width: 1100px; margin: 0 auto 26px;
    display: flex; align-items: center; justify-content: space-between; gap: 12px;
  }
  h1 { margin: 0; font-size: 17px; letter-spacing: .6px; }
  .muted { color: #7f8bb5; font-size: 12px; }
  a.logout {
    color: #ff9b9b; text-decoration: none; font-size: 12px;
    border: 1px solid #40263a; padding: 8px 14px; border-radius: 8px;
  }
  a.logout:hover { background: #241726; }
  .wrap { max-width: 1100px; margin: 0 auto; }
  .cards { display: grid; gap: 14px; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); }
  .card {
    background: #111729; border: 1px solid #253055; border-radius: 14px; padding: 20px;
  }
  .card .label { font-size: 11px; letter-spacing: 1px; color: #7f8bb5; text-transform: uppercase; }
  .card .value { font-size: 30px; font-weight: 700; margin-top: 8px; }
  h2 { margin: 34px 0 12px; font-size: 13px; letter-spacing: 1.2px; text-transform: uppercase; color: #9aa6d4; }
  table { width: 100%; border-collapse: collapse; background: #111729; border: 1px solid #253055; border-radius: 14px; overflow: hidden; }
  th, td { padding: 12px 14px; text-align: left; font-size: 12.5px; border-bottom: 1px solid #1c2440; }
  th { background: #0d1322; color: #8f9cc9; font-weight: 600; letter-spacing: .5px; }
  tr:last-child td { border-bottom: 0; }
  td.mono { color: #8f9cc9; }
  .pill { display: inline-block; padding: 3px 9px; border-radius: 999px; font-size: 11px; background: #1b2b1f; color: #67e8a0; }
  .pill.off { background: #2b1b1f; color: #ff8a8a; }
  .avatar { width: 26px; height: 26px; border-radius: 50%; vertical-align: middle; margin-right: 9px; background: #253055; }
  .empty { padding: 26px; text-align: center; color: #7f8bb5; font-size: 12.5px; }
  @media (max-width: 640px) {
    th.hide, td.hide { display: none; }
  }
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>VERIFY PANEL</h1>
      <div class="muted">live dashboard</div>
    </div>
    <a class="logout" href="{{ url_for('logout') }}">Logout</a>
  </header>

  <div class="cards">
    <div class="card">
      <div class="label">Servers</div>
      <div class="value">{{ stats.guilds }}</div>
    </div>
    <div class="card">
      <div class="label">Verified Users</div>
      <div class="value">{{ stats.verified }}</div>
    </div>
    <div class="card">
      <div class="label">Last 24h</div>
      <div class="value">{{ stats.last24h }}</div>
    </div>
  </div>

  <h2>Servers</h2>
  <table>
    <tr>
      <th>Server</th>
      <th class="hide">Server ID</th>
      <th>Members</th>
      <th>Verified</th>
      <th class="hide">Setup</th>
    </tr>
    {% for g in guilds %}
    <tr>
      <td>{{ g.name }}</td>
      <td class="mono hide">{{ g.guild_id }}</td>
      <td>{{ g.member_count }}</td>
      <td>{{ g.verified_count }}</td>
      <td class="hide">
        {% if g.verified_role_id %}
          <span class="pill">ready</span>
        {% else %}
          <span class="pill off">no setup</span>
        {% endif %}
      </td>
    </tr>
    {% else %}
    <tr><td class="empty" colspan="5">Innum server illa. Bot ah server la add pannu.</td></tr>
    {% endfor %}
  </table>

  <h2>Recent Verifications</h2>
  <table>
    <tr>
      <th>User</th>
      <th class="hide">User ID</th>
      <th>Server</th>
      <th class="hide">When</th>
    </tr>
    {% for r in recent %}
    <tr>
      <td>
        {% if r.avatar %}<img class="avatar" src="{{ r.avatar }}" alt="">{% endif %}
        {{ r.display or r.username }}
      </td>
      <td class="mono hide">{{ r.user_id }}</td>
      <td>{{ r.guild_name or r.guild_id }}</td>
      <td class="hide">{{ r.verified_at }}</td>
    </tr>
    {% else %}
    <tr><td class="empty" colspan="4">Innum yaarum verify pannala.</td></tr>
    {% endfor %}
  </table>
</div>
</body>
</html>
"""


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
        if password_ok(given):
            session["auth"] = True
            return redirect(url_for("dashboard"))
        error = "Wrong password"
    return render_template_string(LOGIN_HTML, error=error)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def dashboard():
    return render_template_string(
        DASHBOARD_HTML,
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
