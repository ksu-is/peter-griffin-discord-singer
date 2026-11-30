# Peter Griffin Discord Bot

This bundle includes the bot, the locally modified RVC-discord pipeline, the
Peter Griffin model, and the RVC auxiliary models. It intentionally excludes
the Discord `.env` file, Python virtual environments, Git metadata, and
generated song output.

## Requirements

- 64-bit Windows 10 or 11
- Python 3.9 (64-bit)
- An NVIDIA GPU and a current NVIDIA driver; the RVC command uses CUDA
- Visual Studio Build Tools 2022 with the C++ build tools workload
- FFmpeg and SoX

Install FFmpeg and SoX with WinGet if they are not already installed:

```powershell
winget install --id Gyan.FFmpeg.Essentials -e
winget install --id ChrisBagwell.SoX -e
```

## Create the Python environments

Open PowerShell in the extracted `PeterGriffinBot` folder. Do not copy a
`.venv` from another computer; create fresh environments:

```powershell
# Bot environment
py -3.9 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# RVC-discord environment
Set-Location .\RVC-discord
py -3.9 -m venv .venv
.\.venv\Scripts\python.exe -m pip install pip==24.0
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
Set-Location ..
```

If RVC assets are missing, download them from the RVC folder:

```powershell
Set-Location .\RVC-discord
.\.venv\Scripts\python.exe .\src\download_models.py
Set-Location ..
```

The `rvc_models\PeterGriffin` directory should contain one `.pth` checkpoint
and its matching `.index` file.

## Configure and run

Copy `.env.example` to `.env`. Add your Discord bot token, and set
`RVC_DISCORD_DIR` to the full path of the `RVC-discord` folder inside the
extracted bundle. `RVC_DISCORD_PYTHON` can remain blank; it defaults to
`.venv\Scripts\python.exe` inside that RVC folder. Keep `.env` private.

In the Discord Developer Portal, open your application's **Bot** settings and
enable **Message Content Intent** and **Server Members Intent** under
**Privileged Gateway Intents**. Save the changes and restart the bot. Without
Message Content Intent, prefix commands and audio attachments may be ignored;
the bot also requests Server Members Intent when it connects.

Open the extracted folder in VS Code and select its `.venv\Scripts\python.exe`
as the bot interpreter. Start the bot from PowerShell:

```powershell
.\.venv\Scripts\python.exe .\bot.py
```

Use `!play <YouTube URL>` in Discord. Conversion is offline and may take
several minutes; the bot reports stages and estimated progress and times out
after 45 minutes. Use `!pause` to pause playback and `!resume` to continue.
Stop any other instance using the same bot token before starting this one.

You can also upload a `.mp3` or `.wav` file in a server text channel; it will
be queued and converted like a YouTube link. Uploads are limited to 25 MiB.

Use `!queue` to see which songs are playing, converting, or waiting to be
converted or played. Use `!skip` to skip the current song, or `!stop` to stop
playback, clear the queue, and disconnect Peter from voice.
Use `!pause` to pause the current song and `!resume` to continue it.

## Run with Docker Desktop

Docker Desktop for Windows must use the WSL 2 Linux engine. Install a current
NVIDIA Windows driver and verify GPU passthrough from PowerShell:

```powershell
docker run --rm --gpus all nvidia/cuda:11.8.0-base-ubuntu22.04 nvidia-smi
```

In Docker Desktop, make sure the Linux/WSL 2 engine is running. Copy
`.env.example` to `.env` if needed and set `DISCORD_TOKEN` in `.env`. Keep this
file private; it is excluded from the image. From PowerShell in this folder,
build and start the bot:

```powershell
docker compose up --build -d
docker compose logs -f peter-griffin-bot
```

The bot code is copied into the Docker image, not mounted live. After changing
`bot.py`, rebuild and recreate the container from this folder:

```powershell
docker compose up --build --force-recreate -d
docker compose logs -f peter-griffin-bot
```

The `peter-griffin-bot` service and its logs are also visible in Docker
Desktop's **Containers** view. Stop it with `docker compose down`. Converted
tracks are saved in `RVC-discord\song_output` on the host. The Compose
configuration supplies the Linux paths and Python executable expected by the
bot inside the container.
