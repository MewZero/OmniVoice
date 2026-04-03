"""Discord Voice Clone Bot — /voice_register + /voice commands.

Reads config from .env in the same directory.
"""

import asyncio
import logging
import os
import tempfile
from pathlib import Path

import discord
from discord import app_commands
from dotenv import load_dotenv

from tts import TTSEngine

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

load_dotenv(Path(__file__).parent / ".env")

DISCORD_TOKEN = os.environ["VOICE_BOT_DISCORD_TOKEN"]
GUILD_ID = os.getenv("VOICE_BOT_GUILD_ID")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s: %(message)s",
)
logger = logging.getLogger("voice-clone-bot")

# ---------------------------------------------------------------------------
# Bot setup
# ---------------------------------------------------------------------------

intents = discord.Intents.default()
intents.message_content = True

bot = discord.Client(intents=intents)
tree = app_commands.CommandTree(bot)

engine = TTSEngine()

# ---------------------------------------------------------------------------
# Autocomplete: voice name picker
# ---------------------------------------------------------------------------


async def voice_autocomplete(
    interaction: discord.Interaction, current: str
) -> list[app_commands.Choice[str]]:
    names = engine.registry.list_names()
    return [
        app_commands.Choice(name=n, value=n)
        for n in names
        if current.lower() in n.lower()
    ][:25]


# ---------------------------------------------------------------------------
# /voice_register — save a voice profile
# ---------------------------------------------------------------------------


@tree.command(
    name="voice_register",
    description="Register a voice profile for cloning (upload a short audio clip)",
)
@app_commands.describe(
    name="Name for this voice (e.g. '周星驰')",
    ref_audio="Short audio clip (5-15s recommended)",
    ref_text="What is said in the clip (optional, improves quality)",
)
async def voice_register(
    interaction: discord.Interaction,
    name: str,
    ref_audio: discord.Attachment,
    ref_text: str = None,
):
    await interaction.response.defer(thinking=True)

    # Validate attachment is audio
    if not ref_audio.content_type or not ref_audio.content_type.startswith("audio"):
        ext = Path(ref_audio.filename).suffix.lower()
        if ext not in (".wav", ".mp3", ".m4a", ".ogg", ".flac", ".webm"):
            await interaction.followup.send(
                f"❌ `{ref_audio.filename}` doesn't look like an audio file."
            )
            return

    # Download attachment
    suffix = Path(ref_audio.filename).suffix or ".wav"
    tmp = Path(tempfile.mktemp(suffix=suffix))
    await ref_audio.save(tmp)

    try:
        engine.registry.register(name, tmp, ref_text=ref_text)
        msg = f"✅ Voice **{name}** registered!"
        if ref_text:
            msg += f"\n📝 Reference text: {ref_text}"
        names = engine.registry.list_names()
        msg += f"\n\n📋 Available voices ({len(names)}): {', '.join(names)}"
        await interaction.followup.send(msg)
    except Exception as e:
        logger.exception("Failed to register voice")
        await interaction.followup.send(f"❌ Registration failed: {e}")
    finally:
        if tmp.exists():
            tmp.unlink()


# ---------------------------------------------------------------------------
# /voice_remove — delete a voice profile
# ---------------------------------------------------------------------------


@tree.command(
    name="voice_remove",
    description="Remove a registered voice profile",
)
@app_commands.describe(name="Voice name to remove")
@app_commands.autocomplete(name=voice_autocomplete)
async def voice_remove(interaction: discord.Interaction, name: str):
    if engine.registry.remove(name):
        await interaction.response.send_message(f"✅ Voice **{name}** removed.")
    else:
        await interaction.response.send_message(f"❌ Voice **{name}** not found.")


# ---------------------------------------------------------------------------
# /voice_list — show all registered voices
# ---------------------------------------------------------------------------


@tree.command(
    name="voice_list",
    description="List all registered voice profiles",
)
async def voice_list(interaction: discord.Interaction):
    names = engine.registry.list_names()
    if not names:
        await interaction.response.send_message(
            "📋 No voices registered yet. Use `/voice_register` to add one."
        )
        return
    lines = [f"📋 **Registered Voices** ({len(names)}):"]
    for n in names:
        entry = engine.registry.get(n)
        ref = f" — _{entry.get('ref_text', '')}_" if entry.get("ref_text") else ""
        lines.append(f"• **{n}**{ref}")
    await interaction.response.send_message("\n".join(lines))


# ---------------------------------------------------------------------------
# /voice — generate speech with a cloned voice
# ---------------------------------------------------------------------------


@tree.command(
    name="voice",
    description="Generate speech using a registered voice (or auto voice)",
)
@app_commands.describe(
    text="Text to synthesize",
    voice="Registered voice name (leave empty for auto voice)",
    steps="Inference steps (default 8, higher = slower + better quality)",
    speed="Speaking speed (1.0 = normal, >1 faster, <1 slower)",
)
@app_commands.autocomplete(voice=voice_autocomplete)
async def voice_generate(
    interaction: discord.Interaction,
    text: str,
    voice: str = None,
    steps: int = None,
    speed: float = 1.0,
):
    await interaction.response.defer(thinking=True)

    num_step = steps or int(os.getenv("OMNIVOICE_NUM_STEP", "8"))

    # Validate voice exists
    if voice and not engine.registry.get(voice):
        names = engine.registry.list_names()
        await interaction.followup.send(
            f"❌ Voice **{voice}** not found.\n"
            f"Available: {', '.join(names) if names else '(none — use /voice_register)'}"
        )
        return

    mode = f"voice=**{voice}**" if voice else "auto voice"
    await interaction.edit_original_response(
        content=f"🎙️ Generating with {mode}, steps={num_step}..."
    )

    try:
        wav_path = await asyncio.to_thread(
            engine.generate,
            text=text,
            voice_name=voice,
            num_step=num_step,
            speed=speed,
        )

        filename = f"{voice or 'auto'}_voice.wav"
        await interaction.followup.send(
            content=f"🔊 **{voice or 'Auto'}** says:\n> {text}",
            file=discord.File(str(wav_path), filename=filename),
        )
        wav_path.unlink(missing_ok=True)

    except Exception as e:
        logger.exception("Generation failed")
        await interaction.followup.send(f"❌ Generation failed: {e}")


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------


@bot.event
async def on_ready():
    logger.info("Logged in as %s (id=%s)", bot.user, bot.user.id)

    if GUILD_ID:
        guild = discord.Object(id=int(GUILD_ID))
        tree.copy_global_to(guild=guild)
        await tree.sync(guild=guild)
        logger.info("Slash commands synced to guild %s", GUILD_ID)
    else:
        await tree.sync()
        logger.info("Slash commands synced globally")

    logger.info(
        "Bot is ready. Commands: /voice_register, /voice_remove, /voice_list, /voice"
    )


def main():
    bot.run(DISCORD_TOKEN, log_handler=None)


if __name__ == "__main__":
    main()
