import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.environ.get("DISCORD_TOKEN", "").strip()
GUILD_ID = int(os.environ.get("GUILD_ID", "0") or 0)
VERIFIED_ROLE = os.environ.get("VERIFIED_ROLE_NAME", "Verified")

if not TOKEN:
    raise SystemExit("DISCORD_TOKEN missing - put it in .env")

intents = discord.Intents.default()
intents.members = True
intents.guilds = True

bot = commands.Bot(command_prefix="!", intents=intents)


class HealthHandler(BaseHTTPRequestHandler):
    """Render Web Service needs something bound to $PORT or it kills the dyno."""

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


class VerifyView(discord.ui.View):
    """Persistent view - fixed custom_ids so the buttons survive restarts."""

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


@bot.event
async def on_ready():
    print(f"logged in as {bot.user} ({bot.user.id})")

    guild = bot.get_guild(GUILD_ID) if GUILD_ID else None
    if guild is None:
        print("GUILD_ID invalid or bot not in that server - fix .env")
        return

    role = await get_or_create_role(guild)
    bot.add_view(VerifyView(role))  # re-attach persistent buttons after restart

    try:
        synced = await bot.tree.sync(guild=discord.Object(id=GUILD_ID))
        print(f"synced {len(synced)} command(s)")
    except Exception as exc:
        print(f"sync failed: {exc}")


@bot.tree.command(name="setup_verify", description="Lock the server and post the gate")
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


if __name__ == "__main__":
    start_health_server()
    bot.run(TOKEN)
