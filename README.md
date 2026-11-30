# Peter Griffin Discord Bot

A Python Discord bot with message responses, voice diagnostics, test audio,
and YouTube-to-RVC voice conversion. This repository contains the bot
source and dependency list; it does not include RVC source code, model files,
audio files, or credentials.

## Requirements

- Windows 10 or 11, 64-bit
- Python 3.9 (64-bit)
- A Discord bot token
- Nvidia GPU with CUDA cores for conversion
- For `!play`: a separately installed and configured RVC-discord instance,
  its model assets, FFmpeg, and SoX

Install FFmpeg and SoX with WinGet if needed:

```powershell
winget install --id Gyan.FFmpeg.Essentials -e
winget install --id ChrisBagwell.SoX -e
```

## Install

Open PowerShell in the project folder and create a fresh environment:

```powershell
py -3.9 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` and set `DISCORD_TOKEN` to your bot token. Keep `.env` private;
`.gitignore` excludes it from Git. In the Discord Developer Portal, enable the
Message Content and Server Members intents for the bot.

By default, the bot looks for RVC-discord under
`%LOCALAPPDATA%\RVC-discord`. Set `RVC_DISCORD_DIR` in `.env` if it is
elsewhere. `RVC_DISCORD_PYTHON` can point to that installation's Python
executable; if omitted, the bot expects `.venv\Scripts\python.exe` inside the
RVC-discord folder. Set `RVC_MODEL_NAME` to the model folder name. The model
folder must contain exactly one `.pth` file, and the RVC installation must
include its required auxiliary assets. RVC and model assets are not uploaded
with this repository.

## Run and commands

```powershell
.\.venv\Scripts\python.exe .\bot.py
```

- `!play <YouTube URL>` converts and plays a track using the configured RVC
  model. Use only media you have the right to access and transform.
- `!testaudio` plays a short test tone.
- `!voicecheck` reports voice connection diagnostics.

