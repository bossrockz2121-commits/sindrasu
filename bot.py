import os
import threading
import time

import aiohttp
import discord
from discord import app_commands
from dotenv import load_dotenv
from werkzeug.serving import make_server

import db
import web

load_dotenv()

TOKEN = os.environ.get("DISCORD_TOKEN", "").strip()
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "").strip()
VERIFIED_NAME = os.environ.get("VERIFIED_ROLE_NAME", "Verified")
UNVERIFIED_NAME = os.environ.get("UNVERIFIED_ROLE_NAME", "Unverified")
COOLDOWN_SECONDS = int(os.environ.get("RETRY_COOLDOWN", "120"))
AUTO_SETUP = os.environ.get("AUTO_SETUP", "0") == "1"  # off by default - owner runs /verify_setup

if not TOKEN:
    raise SystemExit("DISCORD_TOKEN missing - put it in .env")

intents = discord.Intents.default()
intents.members = True  # required for on_member_join

bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)

# (guild_id, user_id) -> epoch seconds when they may retry
_cooldowns: dict[tuple[int, int], float] = {}


# --------------------------------------------------------------------------
# web server (dashboard) in a background thread
# --------------------------------------------------------------------------
def start_web_server() -> None:
    port = int(os.environ.get("PORT", "8080"))
    server = make_server("0.0.0.0", port, web.app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"[web] dashboard on 0.0.0.0:{port}", flush=True)


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def resolve_role(guild: discord.Guild, role_id) -> discord.Role | None:
    if not role_id:
        return None
    try:
        return guild.get_role(int(role_id))
    except (TypeError, ValueError):
        return None


def find_role(guild: discord.Guild, key: str, name: str):
    cfg = db.get_guild_config(guild.id)
    role = resolve_role(guild, cfg.get(key))
    if role is None:
        role = discord.utils.get(guild.roles, name=name)
    return role


def cooldown_left(guild_id: int, user_id: int) -> int:
    until = _cooldowns.get((guild_id, user_id), 0)
    return max(0, int(until - time.time()))


def set_cooldown(guild_id: int, user_id: int) -> None:
    _cooldowns[(guild_id, user_id)] = time.time() + COOLDOWN_SECONDS


def mmss(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


async def notify_webhook(guild: discord.Guild, member: discord.Member) -> None:
    """Identity notification only - username, id, server. No tokens."""
    if not WEBHOOK_URL:
        return

    payload = {
        "username": "Verify Gate",
        "embeds": [
            {
                "title": "Member Verified",
                "color": 0x57F287,
                "thumbnail": {"url": member.display_avatar.url},
                "fields": [
                    {"name": "User", "value": f"{member} (`{member.id}`)", "inline": True},
                    {"name": "Server", "value": f"{guild.name} (`{guild.id}`)", "inline": True},
                    {"name": "Time", "value": f"<t:{int(time.time())}:F>", "inline": False},
                ],
            }
        ],
    }

    try:
        async with aiohttp.ClientSession() as session:
            async with session.post(WEBHOOK_URL, json=payload, timeout=10) as resp:
                if resp.status >= 300:
                    print(f"[webhook] status {resp.status}", flush=True)
    except Exception as exc:
        print(f"[webhook] failed: {exc}", flush=True)


# --------------------------------------------------------------------------
# verification core
# --------------------------------------------------------------------------
async def do_verify(interaction: discord.Interaction) -> None:
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Server la dhaan use pannu.", ephemeral=True)
        return

    member = interaction.user
    left = cooldown_left(guild.id, member.id)
    if left > 0:
        await interaction.response.send_message(
            f"⏳ **{mmss(left)}** kazhichu retry pannu.", ephemeral=True
        )
        return

    verified = find_role(guild, "verified_role_id", VERIFIED_NAME)
    unverified = find_role(guild, "unverified_role_id", UNVERIFIED_NAME)

    if verified is None:
        await interaction.response.send_message(
            "Verified role set aagala. Admin `/verify_setup` run panna sollu.",
            ephemeral=True,
        )
        return

    if verified in member.roles:
        await interaction.response.send_message("Already verified ✅", ephemeral=True)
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

    db.add_verified(
        guild.id, member.id, str(member), member.display_name, member.display_avatar.url
    )
    await notify_webhook(guild, member)

    await interaction.response.send_message(
        "✅ Verified. Ellam channels ippo visible.", ephemeral=True
    )


class VerifyPanel(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="YES", style=discord.ButtonStyle.success, custom_id="verify_panel:yes"
    )
    async def yes(self, interaction: discord.Interaction, _button):
        await do_verify(interaction)

    @discord.ui.button(
        label="NO", style=discord.ButtonStyle.danger, custom_id="verify_panel:no"
    )
    async def no(self, interaction: discord.Interaction, _button):
        guild = interaction.guild
        if guild is None:
            await interaction.response.send_message("Server only.", ephemeral=True)
            return

        set_cooldown(guild.id, interaction.user.id)
        await interaction.response.send_message(
            f"❌ Locked. **{mmss(COOLDOWN_SECONDS)}** kazhichu thirumba try pannalam.",
            ephemeral=True,
        )


async def lock_channels(
    guild: discord.Guild,
    verified: discord.Role,
    unverified: discord.Role | None,
    verify_channel_id: int | None,
) -> int:
    done = 0
    for channel in guild.channels:
        is_verify = bool(verify_channel_id) and channel.id == int(verify_channel_id)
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


async def get_or_create_role(
    guild: discord.Guild, name: str, colour: discord.Colour
) -> discord.Role:
    role = discord.utils.get(guild.roles, name=name)
    if role is None:
        role = await guild.create_role(
            name=name, colour=colour, mentionable=False, reason="Verify gate setup"
        )
        print(f"[role] created {name} in {guild.name}", flush=True)
    return role


async def post_panel(guild: discord.Guild, channel) -> None:
    embed = discord.Embed(
        title=f"IM INTRESTED TO JOIN {guild.name.upper()}",
        description=(
            "**YES** click pannu - ellam channels unlock aagum.\n"
            "**NO** click panna locked ah irukum, 2 minutes kazhichu retry pannalam."
        ),
        colour=discord.Colour.green(),
    )
    embed.set_footer(text=guild.name)
    await channel.send(embed=embed, view=VerifyPanel())


async def pick_verify_channel(guild: discord.Guild):
    """Prefer a #verify channel, else the first usable text channel."""
    channel = discord.utils.find(
        lambda c: c.name.lower() in {"verify", "verification", "verify-here"},
        guild.text_channels,
    )
    if channel is not None:
        return channel

    for candidate in guild.text_channels:
        perms = candidate.permissions_for(guild.me)
        if perms.send_messages and perms.embed_links and perms.view_channel:
            return candidate
    return None


async def auto_setup(guild: discord.Guild) -> bool:
    """Runs on every guild join - no commands needed."""
    try:
        verified = await get_or_create_role(
            guild, VERIFIED_NAME, discord.Colour.green()
        )
        unverified = await get_or_create_role(
            guild, UNVERIFIED_NAME, discord.Colour.greyple()
        )

        db.upsert_guild(guild.id, guild.name, guild.member_count or 0)

        channel = await pick_verify_channel(guild)
        if channel is None:
            print(f"[auto] {guild.name}: no usable channel", flush=True)
            return False

        db.set_guild_config(
            guild.id,
            verified_role_id=verified.id,
            unverified_role_id=unverified.id,
            verify_channel_id=channel.id,
        )

        locked = await lock_channels(guild, verified, unverified, channel.id)
        await post_panel(guild, channel)
        print(
            f"[auto] {guild.name}: locked {locked} channel(s), panel in #{channel.name}",
            flush=True,
        )
        return True
    except Exception as exc:
        print(f"[auto] {guild.name} FAILED: {exc}", flush=True)
        return False


# --------------------------------------------------------------------------
# events
# --------------------------------------------------------------------------
@bot.event
async def on_ready():
    print(f"logged in as {bot.user} ({bot.user.id})", flush=True)
    print(f"in {len(bot.guilds)} server(s)", flush=True)

    bot.add_view(VerifyPanel())

    names = [c.name for c in tree.get_commands()]
    print(f"[tree] {len(names)} command(s): {names}", flush=True)

    for guild in bot.guilds:
        db.upsert_guild(guild.id, guild.name, guild.member_count or 0)
        print(f"[guild] {guild.name} | ID: {guild.id}", flush=True)
        try:
            synced = await tree.sync(guild=guild)
            print(f"[sync] {guild.name}: {len(synced)} command(s)", flush=True)
        except Exception as exc:
            print(f"[sync] {guild.name} FAILED: {exc}", flush=True)

        cfg = db.get_guild_config(guild.id)
        if AUTO_SETUP and not cfg.get("verified_role_id"):
            await auto_setup(guild)


@bot.event
async def on_guild_join(guild: discord.Guild):
    print(f"[join] {guild.name} ({guild.id})", flush=True)
    db.upsert_guild(guild.id, guild.name, guild.member_count or 0)
    try:
        synced = await tree.sync(guild=guild)
        print(f"[sync] joined {guild.name}: {len(synced)} command(s)", flush=True)
    except Exception as exc:
        print(f"[sync] join sync failed: {exc}", flush=True)
    if AUTO_SETUP:
        await auto_setup(guild)


@bot.event
async def on_guild_remove(guild: discord.Guild):
    print(f"[leave] {guild.name} ({guild.id})", flush=True)
    db.remove_guild(guild.id)


@bot.event
async def on_member_join(member: discord.Member):
    unverified = find_role(member.guild, "unverified_role_id", UNVERIFIED_NAME)
    if unverified is None:
        return
    try:
        await member.add_roles(unverified, reason="New member - unverified")
    except discord.Forbidden:
        print(f"[join] cannot assign {unverified.name}", flush=True)


# --------------------------------------------------------------------------
# commands
# --------------------------------------------------------------------------
@tree.command(name="verify_setup", description="Verification panel post pannum")
@app_commands.describe(channel="Panel post panna channel")
@app_commands.default_permissions(administrator=True)
async def verify_setup(
    interaction: discord.Interaction,
    channel: discord.TextChannel | None = None,
):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Server only.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)

    verified = find_role(guild, "verified_role_id", VERIFIED_NAME)
    if verified is None:
        verified = await get_or_create_role(guild, VERIFIED_NAME, discord.Colour.green())

    unverified = find_role(guild, "unverified_role_id", UNVERIFIED_NAME)
    if unverified is None:
        unverified = await get_or_create_role(
            guild, UNVERIFIED_NAME, discord.Colour.greyple()
        )

    target = channel or interaction.channel
    db.upsert_guild(guild.id, guild.name, guild.member_count or 0)
    db.set_guild_config(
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
async def setchannel_cmd(interaction: discord.Interaction, channel: discord.TextChannel):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("Server only.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    db.upsert_guild(guild.id, guild.name, guild.member_count or 0)
    db.set_guild_config(guild.id, verify_channel_id=channel.id)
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

    db.upsert_guild(guild.id, guild.name, guild.member_count or 0)
    db.set_guild_config(guild.id, verified_role_id=role.id)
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

    db.upsert_guild(guild.id, guild.name, guild.member_count or 0)
    db.set_guild_config(guild.id, unverified_role_id=role.id)
    await interaction.response.send_message(
        f"Unverified role set: {role.mention}\n"
        "Ipirundhu join panra ellam ku idhu auto assign aagum.",
        ephemeral=True,
    )


@tree.command(name="verify", description="Verification start pannum")
async def verify_cmd(interaction: discord.Interaction):
    await do_verify(interaction)


if __name__ == "__main__":
    db.init_db()
    names = [c.name for c in tree.get_commands()]
    print(f"[boot] {len(names)} command(s): {names}", flush=True)
    start_web_server()
    bot.run(TOKEN)
