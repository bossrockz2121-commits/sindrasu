# Verify Gate — Bot + Dashboard

Discord verification gate that works in **every server** the bot joins, plus a
password protected web dashboard showing server and verification data.

## What it does

- New member joins -> gets `Unverified` role automatically
- Every channel locked for `@everyone` except the verification channel
- Panel posted: **I'M INTERESTED TO JOIN IN (SERVER NAME)** with `Verify` / `No`
- `Verify` (button or `/verify`) -> `Verified` role, `Unverified` removed
- Verification recorded in SQLite
- Webhook notification posted (username, ID, server, time)
- Dashboard shows servers, member counts, verified counts, recent verifications
- **No GUILD_ID needed** - it syncs commands to every guild it is in

## Commands

| Command | What it does |
| --- | --- |
| `/setup [#channel]` | Create roles, lock channels, post the panel |
| `/setchannel #channel` | Set the verification channel and post the panel |
| `/setrole @role` | Point at an existing verified role |
| `/unverifiedrole @role` | Role given to new members on join |
| `/verify` | User runs it to verify (same as the button) |

## Files

| File | Purpose |
| --- | --- |
| `bot.py` | Discord client, commands, webhook notify, starts web thread |
| `web.py` | Flask dashboard (login + stats) |
| `db.py` | SQLite storage |
| `templates/` | `login.html`, `dashboard.html` |
| `requirements.txt` | deps |

## Environment variables

| Key | Value |
| --- | --- |
| `DISCORD_TOKEN` | bot token |
| `DASHBOARD_PASSWORD` | dashboard password |
| `SECRET_KEY` | random string, keeps sessions stable |
| `WEBHOOK_URL` | optional Discord webhook |
| `VERIFIED_ROLE_NAME` | default `Verified` |
| `UNVERIFIED_ROLE_NAME` | default `Unverified` |

## Local run

```bash
python -m pip install -r requirements.txt
copy .env.example .env
python bot.py
```

Dashboard: http://localhost:8080

## Render

- Build: `pip install -r requirements.txt`
- Start: `python bot.py`
- Env vars: as above, plus `PYTHON_VERSION=3.11.9`

## Requirements inside Discord

- Enable **SERVER MEMBERS INTENT** in the Developer Portal (Bot -> Privileged Gateway Intents)
- Bot permissions: **Manage Roles**, **Manage Channels**
- Bot role must sit **above** `Verified` and `Unverified` in the role list

## Notes

- SQLite lives on the local disk. On Render's free tier the disk is reset on
  every deploy, so verification history is lost unless a persistent disk or
  Postgres is added.
- The webhook receives identity data only (username, ID, avatar, server).
  It never receives a user's Discord account token - that is not obtainable.
