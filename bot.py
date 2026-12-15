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
CONFIG_FILE = Path(os.environ.get("CONFIG_FILE", "config.json"))
DATA_FILE = Path(os.environ.get("DATA_FILE", "verified.json"))

if not TOKEN:
    raise SystemExit("DISCORD_TOKEN missing - put it in .env")

intents = discord.Intents.default()
intents.members = True  # needed for on_member_join (enable in dev portal too)

bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)


# --------------------------------------------------------------------------
# storage
# --------------------------------------------------------------------------
def _read(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return {}


def _write(path: Path, data: dict) -> None:
    try:
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"[db] write {path.name} failed: {exc}", flush=True)


def load_cfg() -> dict:
    return _read(CONFIG_FILE)


def cfg_for(guild_id: int) -> dict:
    return load_cfg().get(str(guild_id), {})


def set_cfg(guild_id: int, **kwargs) -> None:
    cfg = load_cfg()
    node = cfg.setdefault(str(guild_id), {})
    node.update(kwargs)
    _write(CONFIG_FILE, cfg)


def record_verification(member: discord.Member) -> None:
    db = _read(DATA_FILE)
    db[str(member.id)] = {
        "name": str(member),
        "display": member.display_name,
        "at": int(time.time()),
    }
    _write(DATA_FILE, db)


def resolve_role(guild: discord.Guild, role_id) -> discord.Role | None:
    if not role_id:
        return None
    try:
        return guild.get_role(int(role_id))
    except (TypeError, ValueError):
        return None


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
    print(f"[health] listening on 0.0.0.0:{port}", flush=True)


# --------------------------------------------------------------------------
# verification core
# --------------------------------------------------------------------------
async def do_verify(interaction: discord.Interaction) -> None:
    """Shared by /verify and the panel button."""
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "Server la dhaan use pannu.", ephemeral=True
        )
        return

    cfg = cfg_for(guild.id)
    verified = resolve_role(guild, cfg.get("verified_role_id"))
    unverified = resolve_role(guild, cfg.get("unverified_role_id"))

    # fallback: config lost (redeploy) but the roles still exist in Discord
    if verified is None:
        verified = discord.utils.get(guild.roles, name="Verified")
    if unverified is None:
        unverified = discord.utils.get(guild.roles, name="Unverified")

    if verified is None:
        await interaction.response.send_message(
            "Verified role set aagala. Admin `/setrole` run panna sollu.",
            ephemeral=True,
        )
        return

    member = interaction.user
    if verified in member.roles:
        await interaction.response.send_message("Already verified.", ephemeral=True)
        return

    try:
        await member.add_roles(verified, reason="Verification accepted")
        if unverified is not None and unverified in member.roles:
            await member.remove_roles(unverified, reason="Verification accepted")
    except discord.Forbidden:
        await interaction.response.send_message(
            "Bot role Verified role ku keezha iruku - hierarchy fix pannu.",
            ephemeral=True,
        )
        return

    record_verification(member)
    await interaction.response.send_message(
        "✅ Verified. Ellam channels ippo visible.", ephemeral=True
    )


class VerifyPanel(discord.ui.View):
    """Persistent panel - roles resolved at click time from config."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Verify",
        style=discord.ButtonStyle.success,
        custom_id="verify_panel:yes",
    )
    async def verify_button(self, interaction: discord.Interaction, _button):
        await do_verify(interaction)

    @discord.ui.button(
        label="No",
        style=discord.ButtonStyle.secondary,
        custom_id="verify_panel:no",
    )
    async def no_button(self, interaction: discord.Interaction, _button):
        await interaction.response.send_message(
            "Okay - locked ah iru.", ephemeral=True
        )


async def lock_channels(
    guild: discord.Guild,
    verified: discord.Role,
    unverified: discord.Role | None,
    verify_channel_id: int | None,
) -> int:
    """Lock every channel except the verification channel. Returns count."""
    done = 0
    for channel in guild.channels:
        is_verify = verify_channel_id and channel.id == int(verify_channel_id)
        try:
            ow = channel.overwrites_for(guild.default_role)
            ow.view_channel = True if is_verify else False
            await channel.set_permissions(
                guild.default_role, overwrite=ow, reason="Verify gate lock"
            )

            ow = channel.overwrites_for(verified)
            ow.view_channel = True
            await channel.set_permissions(
                verified, overwrite=ow, reason="Verify gate unlock"
            )

            if unverified is not None:
                ow = channel.overwrites_for(unverified)
                ow.view_channel = True if is_verify else False
                await channel.set_permissions(
                    unverified, overwrite=ow, reason="Verify gate lock"
                )

            done += 1
        except discord.Forbidden:
            print(f"[skip] no Manage Channels on #{channel.name}", flush=True)
    return done


async def get_or_create_role(guild: discord.Guild, name: str, colour) -> discord.Role:
    role = discord.utils.get(guild.roles, name=name)
    if role is None:
        role = await guild.create_role(
            name=name, colour=colour, mentionable=False, reason="Verify gate setup"
        )
        print(f"[role] created {name} in {guild.name}", flush=True)
    return role


async def post_panel(guild: discord.Guild, channel: discord.abc.Messageable) -> None:
    embed = discord.Embed(
        title="Verification Required",
        description=(
            f"**I'M INTERESTED TO JOIN IN {guild.name.upper()}**\n\n"
            "**Verify** button click pannu - ellam channels unlock aagum.\n"
            "**No** click panna locked ah irukum."
        ),
        colour=discord.Colour.green(),
    )
    embed.set_footer(text=guild.name)
    await channel.send(embed=embed, view=VerifyPanel())


# --------------------------------------------------------------------------
# events
# --------------------------------------------------------------------------
@bot.event
async def on_ready():
    print(f"logged in as {bot.user} ({bot.user.id})", flush=True)
    print(f"in {len(bot.guilds)} server(s)", flush=True)

    bot.add_view(VerifyPanel())  # persistent buttons

    names = [c.name for c in tree.get_commands()]
    print(f"[tree] {len(names)} command(s): {names}", flush=True)

    for guild in bot.guilds:
        print(f"[guild] {guild.name} | ID: {guild.id}", flush=True)
        try:
            synced = await tree.sync(guild=guild)
            print(f"[sync] {guild.name}: {len(synced)} command(s)", flush=True)
        except Exception as exc:
            print(f"[sync] {guild.name} FAILED: {exc}", flush=True)


@bot.event
async def on_member_join(member: discord.Member):
    """New member ku unverified role kudu."""
    cfg = cfg_for(member.guild.id)
    unverified = resolve_role(member.guild, cfg.get("unverified_role_id"))
    if unverified is None:
        unverified = discord.utils.get(member.guild.roles, name="Unverified")
    if unverified is None:
        return
    try:
        await member.add_roles(unverified, reason="New member - unverified")
    except discord.Forbidden:
        print(f"[join] cannot assign {unverified.name}", flush=True)


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
@tree.command(name="setup", description="Verification system setup pannum")
@app_commands.describe(channel="Verification panel post panna channel")
@app_commands.default_permissions(administrator=True)
async def setup_cmd(
    interaction: discord.Interaction,
    channel: discord.TextChannel | None = None,
):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Server only.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    cfg = cfg_for(guild.id)

    verified = resolve_role(guild, cfg.get("verified_role_id"))
    if verified is None:
        verified = await get_or_create_role(
            guild, "Verified", discord.Colour.green()
        )

    unverified = resolve_role(guild, cfg.get("unverified_role_id"))
    if unverified is None:
        unverified = await get_or_create_role(
            guild, "Unverified", discord.Colour.greyple()
        )

    target = channel or interaction.channel
    set_cfg(
        guild.id,
        verified_role_id=verified.id,
        unverified_role_id=unverified.id,
        verify_channel_id=target.id,
    )

    locked = await lock_channels(guild, verified, unverified, target.id)
    await post_panel(guild, target)

    embed = discord.Embed(
        title="Setup complete",
        colour=discord.Colour.green(),
        description=(
            f"**Verified role:** {verified.mention}\n"
            f"**Unverified role:** {unverified.mention}\n"
            f"**Verify channel:** {target.mention}\n"
            f"**Channels locked:** `{locked}`"
        ),
    )
    await interaction.followup.send(embed=embed, ephemeral=True)


@tree.command(name="setchannel", description="Verification channel select pannum")
@app_commands.describe(channel="Panel post panna channel")
@app_commands.default_permissions(administrator=True)
async def setchannel_cmd(
    interaction: discord.Interaction, channel: discord.TextChannel
):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Server only.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    set_cfg(guild.id, verify_channel_id=channel.id)
    await post_panel(guild, channel)
    await interaction.followup.send(
        f"Verify channel set: {channel.mention} - panel post aachu.", ephemeral=True
    )


@tree.command(name="setrole", description="Verified role assign pannum")
@app_commands.describe(role="Verification pass aana kudukka vendiya role")
@app_commands.default_permissions(administrator=True)
async def setrole_cmd(interaction: discord.Interaction, role: discord.Role):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Server only.", ephemeral=True)
        return

    set_cfg(guild.id, verified_role_id=role.id)
    await interaction.response.send_message(
        f"Verified role set: {role.mention}", ephemeral=True
    )


@tree.command(name="unverifiedrole", description="New members ku unverified role")
@app_commands.describe(role="Server join aana odane kudukka vendiya role")
@app_commands.default_permissions(administrator=True)
async def unverifiedrole_cmd(interaction: discord.Interaction, role: discord.Role):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Server only.", ephemeral=True)
        return

    set_cfg(guild.id, unverified_role_id=role.id)
    await interaction.response.send_message(
        f"Unverified role set: {role.mention}\n"
        "Ipirundhu join panra ellam ku idhu auto assign aagum.",
        ephemeral=True,
    )


@tree.command(name="verify", description="Verification start pannum")
async def verify_cmd(interaction: discord.Interaction):
    await do_verify(interaction)


if __name__ == "__main__":
    names = [c.name for c in tree.get_commands()]
    print(f"[boot] {len(names)} command(s): {names}", flush=True)
    start_health_server()
    bot.run(TOKEN)
