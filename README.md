# Verify Gate Bot

Discord verification gate: channels stay locked until the member clicks **Yes**.

## What it does

- `/setup_verify #channel` locks every channel (`@everyone` loses `View Channel`)
- Creates a `Verified` role that can see everything
- Posts an embed: **I'M INTERESTED TO JOIN IN (SERVER NAME)** with `Yes` / `No`
- **Yes** -> grants `Verified`, channels unlock, ephemeral confirmation
- **No** -> no role, nothing unlocks
- Buttons survive bot restarts (persistent `custom_id` + `bot.add_view()`)

## Files

| file             | purpose                          |
| ---------------- | -------------------------------- |
| `bot.py`         | the whole bot                    |
| `requirements.txt` | deps                           |
| `.env.example`   | template for your secrets        |

## Setup

1. **Install deps**

   ```bash
   python -m pip install -r requirements.txt
   ```

2. **Create the env file**

   ```bash
   copy .env.example .env
   ```

   Then edit `.env`:

   ```
   DISCORD_TOKEN=your_bot_token
   GUILD_ID=your_server_id
   VERIFIED_ROLE_NAME=Verified
   ```

3. **Invite the bot** with scopes `bot` + `applications.commands`, permissions:
   - Manage Roles
   - Manage Channels
   - Send Messages
   - Embed Links

4. **Move the bot role** above `Verified` in Server Settings -> Roles.
   Without this, `add_roles` throws `Forbidden`.

5. **Run**

   ```bash
   python bot.py
   ```

6. In the server, run `/setup_verify #verify-channel`.

## Notes

- `GUILD_ID` is required. Global slash commands take up to an hour to appear;
  guild-scoped ones are instant.
- Channels the bot cannot manage are skipped and printed to console.
- The `Verified` role must not have `Administrator` - it is a visibility role.
- Rotate the token immediately if it is ever pasted anywhere public.
