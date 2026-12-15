import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import discord
from discord import app_commands
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.environ.get("DISCORD_TOKEN", "").strip()
GUILD_ID = int(os.environ.get("GUILD_ID", "0") or 0)
VERIFIED_ROLE = os.environ.get("VERIFIED_ROLE_NAME", "Verified")
LOG_CHANNEL_ID = int(os.environ.get("VERIFY_LOG_CHANNEL_ID", "0") or 0)
DATA_FILE = Path(os.environ.get("DATA_FILE", "verified.json"))

if not TOKEN:
    raise SystemExit("DISCORD_TOKEN missing - put it in .env")

intents = discord.Intents.default()

bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)


# --------------------------------------------------------------------------
# tiny persistent store - survives restarts on a normal disk
# --------------------------------------------------------------------------
def load_db() -> dict:
    if not DATA_FILE.exists():
        return {}
    try:
        return json.loads(DATA_FILE.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}


def save_db(db: dict) -> None:
    try:
        DATA_FILE.write_text(json.dumps(db, indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"[db] save failed: {exc}")


# --------------------------------------------------------------------------
# render health endpoint
# --------------------------------------------------------------------------
class HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"alive")

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def log_message(self, *_args):
        pass


def start_health_server() -> None:
    port = int(os.environ.get("PORT", "8080"))
    server = HTTPServer(("0.0.0.0", port), HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"[health] listening on 0.0.0.0:{port}")


# --------------------------------------------------------------------------
# verify view
# --------------------------------------------------------------------------
class VerifyView(discord.ui.View):
    """Persistent view - fixed custom_ids so buttons survive restarts."""

    def __init__(self, role: discord.Role):
        super().__init__(timeout=None)
        self.role = role

    @discord.ui.button(
        label="Yes",
        style=discord.ButtonStyle.success,
        custom_id="verify_gate:yes",
    )
    async def yes(self, interaction: discord.Interaction, _button):
        member = interaction.user
        if self.role in member.roles:
            await interaction.response.send_message(
                "Already verified.", ephemeral=True
            )
            return

        try:
            await member.add_roles(self.role, reason="Verification gate accepted")
        except discord.Forbidden:
            await interaction.response.send_message(
                "Bot role is below `Verified` in the hierarchy - fix that first.",
                ephemeral=True,
            )
            return

        record_verification(member)
        await log_verification(interaction.guild, member)

        await interaction.response.send_message(
            "Verified. Every channel is unlocked now.", ephemeral=True
        )

    @discord.ui.button(
        label="No",
        style=discord.ButtonStyle.secondary,
        custom_id="verify_gate:no",
    )
    async def no(self, interaction: discord.Interaction, _button):
        # no role granted, nothing unlocked
        await interaction.response.send_message(
            "Okay - you stay locked out.", ephemeral=True
        )


def record_verification(member: discord.Member) -> None:
    db = load_db()
    db[str(member.id)] = {
        "name": str(member),
        "display": member.display_name,
        "at": int(time.time()),
    }
    save_db(db)


async def log_verification(guild: discord.Guild, member: discord.Member) -> None:
    """Post the verification inside Discord - no external site involved."""
    if not LOG_CHANNEL_ID:
        return

    channel = guild.get_channel(LOG_CHANNEL_ID)
    if channel is None:
        return

    db = load_db()
    total = len(db)

    embed = discord.Embed(
        title="Member Verified",
        colour=discord.Colour.green(),
        timestamp=discord.utils.utcnow(),
    )
    embed.add_field(name="User", value=f"{member.mention}\n`{member.id}`", inline=True)
    embed.add_field(name="Total", value=f"`{total}` verified", inline=True)
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text=guild.name)

    try:
        await channel.send(embed=embed)
    except discord.Forbidden:
        print(f"[log] no permission to post in #{channel.name}")


async def get_or_create_role(guild: discord.Guild) -> discord.Role:
    role = discord.utils.get(guild.roles, name=VERIFIED_ROLE)
    if role is None:
        role = await guild.create_role(
            name=VERIFIED_ROLE,
            colour=discord.Colour.green(),
            mentionable=False,
            reason="Verification gate setup",
        )
        print(f"[role] created {VERIFIED_ROLE}")
    return role


async def lock_all_channels(guild: discord.Guild, role: discord.Role) -> None:
    """@everyone loses view_channel, Verified gains it - per channel."""
    for channel in guild.channels:
        try:
            overwrites = channel.overwrites_for(guild.default_role)
            overwrites.view_channel = False
            await channel.set_permissions(
                guild.default_role, overwrite=overwrites, reason="Verify gate lock"
            )

            overwrites = channel.overwrites_for(role)
            overwrites.view_channel = True
            await channel.set_permissions(
                role, overwrite=overwrites, reason="Verify gate unlock"
            )
        except discord.Forbidden:
            print(f"[skip] no Manage Channels on #{channel.name}")


# --------------------------------------------------------------------------
# events / commands
# --------------------------------------------------------------------------
@bot.event
async def on_ready():
    print(f"logged in as {bot.user} ({bot.user.id})")

    guild = bot.get_guild(GUILD_ID) if GUILD_ID else None
    if guild is None:
        print("GUILD_ID invalid or bot not in that server - fix env vars")
        return

    role = await get_or_create_role(guild)
    bot.add_view(VerifyView(role))  # re-attach persistent buttons after restart

    try:
        synced = await tree.sync(guild=discord.Object(id=GUILD_ID))
        print(f"synced {len(synced)} command(s)")
    except Exception as exc:
        print(f"sync failed: {exc}")


@tree.command(name="setup_verify", description="Lock the server and post the gate")
@app_commands.default_permissions(administrator=True)
async def setup_verify(interaction: discord.Interaction, channel: discord.TextChannel):
    guild = interaction.guild
    await interaction.response.defer(ephemeral=True)

    role = await get_or_create_role(guild)
    await lock_all_channels(guild, role)

    embed = discord.Embed(
        title="Verification Required",
        description=(
            f"**I'M INTERESTED TO JOIN IN {guild.name.upper()}**\n\n"
            "Click **Yes** below to unlock every channel.\n"
            "Click **No** and you stay locked out."
        ),
        colour=discord.Colour.green(),
    )
    embed.set_footer(text=guild.name)

    await channel.send(embed=embed, view=VerifyView(role))
    await interaction.followup.send(
        f"Gate posted in {channel.mention}.", ephemeral=True
    )


@tree.command(name="verify_stats", description="How many members verified")
@app_commands.default_permissions(manage_guild=True)
async def verify_stats(interaction: discord.Interaction):
    db = load_db()
    total = len(db)

    lines = []
    for user_id, info in sorted(
        db.items(), key=lambda kv: kv[1].get("at", 0), reverse=True
    )[:10]:
        stamp = info.get("at", 0)
        when = f"<t:{stamp}:R>" if stamp else "unknown"
        lines.append(f"`{user_id}` - {info.get('name', '?')} - {when}")

    embed = discord.Embed(
        title="Verification Stats",
        description=f"**Total verified:** `{total}`",
        colour=discord.Colour.green(),
    )
    if lines:
        embed.add_field(name="Last 10", value="\n".join(lines), inline=False)
    else:
        embed.add_field(name="Last 10", value="none yet", inline=False)

    await interaction.response.send_message(embed=embed, ephemeral=True)


@tree.command(name="unverify", description="Remove a member's verified role")
@app_commands.default_permissions(manage_guild=True)
async def unverify(interaction: discord.Interaction, member: discord.Member):
    role = discord.utils.get(interaction.guild.roles, name=VERIFIED_ROLE)
    if role is None:
        await interaction.response.send_message("No Verified role found.", ephemeral=True)
        return

    if role not in member.roles:
        await interaction.response.send_message("That member is not verified.", ephemeral=True)
        return

    await member.remove_roles(role, reason="Manual unverify")
    db = load_db()
    db.pop(str(member.id), None)
    save_db(db)

    await interaction.response.send_message(f"{member.mention} unverified.", ephemeral=True)


if __name__ == "__main__":
    start_health_server()
    bot.run(TOKEN)
