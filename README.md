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

Open the extracted folder in VS Code and select its `.venv\Scripts\python.exe`
as the bot interpreter. Start the bot from PowerShell:

```powershell
.\.venv\Scripts\python.exe .\bot.py
```

Use `!play <YouTube URL>` in Discord. Conversion is offline and may take
several minutes; the bot reports stages and estimated progress and times out
after 45 minutes. Stop any other instance using the same bot token before
starting this one.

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

The `peter-griffin-bot` service and its logs are also visible in Docker
Desktop's **Containers** view. Stop it with `docker compose down`. Converted
tracks are saved in `RVC-discord\song_output` on the host. The Compose
configuration supplies the Linux paths and Python executable expected by the
bot inside the container.

## Commands
- !play <youtube url> : converts the youtube video to sound like Peter Griffin and play the song in the voice channel of the user. Will also add songs to the queue to be converted if there is already a song playing.
- !skip : skips the song currently playing and goes to the next in queue.
- !stop : stops any songs playing, clears the queue, and disconnects Peter from voice channel.
