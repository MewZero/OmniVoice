# Voice Clone Bot — Setup Guide

Discord bot for voice cloning powered by OmniVoice.

## Prerequisites

- Python 3.12+
- macOS (Apple Silicon) or Linux
- Discord bot token ([create one here](https://discord.com/developers/applications))

## 1. Create Discord Bot

1. Go to https://discord.com/developers/applications → **New Application**
2. **Bot** tab → **Reset Token** → copy the token
3. **Bot** tab → enable **Message Content Intent**
4. **OAuth2** → **URL Generator** → select scopes: `bot`, `applications.commands`
5. Bot permissions: `Send Messages`, `Attach Files`, `Use Slash Commands`
6. Use the generated URL to invite the bot to your server

## 2. Install

```bash
cd OmniVoice

# Create venv (shared with OmniVoice itself)
python3.12 -m venv venv
venv/bin/pip install torch==2.8.0 torchaudio==2.8.0

# Install OmniVoice
venv/bin/pip install -e .

# Install bot dependencies
venv/bin/pip install discord.py python-dotenv pyyaml
```

## 3. Configure

```bash
cd discord-bot
cp .env.example .env
# Edit .env — fill in your bot token
```

Key settings in `.env`:

| Variable | Required | Description |
|----------|----------|-------------|
| `VOICE_BOT_DISCORD_TOKEN` | Yes | Discord bot token |
| `VOICE_BOT_GUILD_ID` | No | Guild ID for instant slash command sync |
| `OMNIVOICE_DEVICE` | No | `cpu` (default, recommended for Mac) |
| `OMNIVOICE_NUM_STEP` | No | Default inference steps (default: 8) |
| `OMNIVOICE_MODEL` | No | HuggingFace model ID |

> **Note**: MPS (Apple GPU) is NOT supported — outputs noise. Use `cpu`.

## 4. First Run (downloads model)

```bash
# Foreground run to verify everything works + download model (~1.5GB first time)
cd discord-bot
../venv/bin/python3 bot.py
```

Wait until you see `Bot is ready`. First run downloads the model from HuggingFace.

## 5. Service Management

```bash
cd discord-bot
./service.sh start    # Start bot in background
./service.sh health   # Check status (PID, memory, uptime)
./service.sh restart  # Stop + start (safe — only kills THIS bot)
./service.sh stop     # Stop this bot only
./service.sh logs     # Show last 50 log lines
```

> **Safe for shared machines**: `service.sh` tracks the bot by PID file (`.bot.pid`). It will NEVER kill other processes or Discord bots on the same machine.

## Discord Commands

| Command | Description |
|---------|-------------|
| `/voice_register name:<name> ref_audio:<file>` | Upload a voice sample (5-15s recommended) |
| `/voice_remove name:<name>` | Remove a registered voice |
| `/voice_list` | List all registered voices |
| `/voice text:<text> voice:<name>` | Generate speech with a cloned voice |
| `/voice text:<text>` | Generate speech with auto voice (no cloning) |

### Optional Parameters for `/voice`

| Parameter | Default | Description |
|-----------|---------|-------------|
| `steps` | 8 | Inference steps (8=fast, 16=balanced, 32=best) |
| `speed` | 1.0 | Speaking rate (>1 faster, <1 slower) |

### Tips

- When registering, add `ref_text` (what's said in the clip) for better quality
- 5-15 seconds of clear speech works best
- Steps=8 gives ~20-40s generation time on CPU

## Troubleshooting

**Commands don't appear**: Wait up to 1 hour for global sync, or set `VOICE_BOT_GUILD_ID` for instant sync.

**Model download slow**: Set `HF_TOKEN` in `.env`.

**Out of memory**: Model is only 0.6B params (~2.5GB RAM).

## File Structure

```
discord-bot/
├── bot.py           # Discord bot (slash commands)
├── tts.py           # OmniVoice wrapper (model, generation, registry)
├── service.sh       # Service manager (start/stop/restart/health)
├── voices.yaml      # Registered voice profiles (auto-managed)
├── voices/          # Audio files for registered voices
├── .env             # Config (not committed)
├── .env.example     # Config template
├── .bot.pid         # PID file (auto-managed)
├── bot.log          # Log file (auto-managed)
└── SETUP.md         # This file
```
