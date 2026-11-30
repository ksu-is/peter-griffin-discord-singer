import array
import asyncio
import codecs
import io
import logging
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import parse_qs, urlparse

import discord
from dotenv import load_dotenv
from imageio_ffmpeg import get_ffmpeg_exe


intents = discord.Intents.default()
intents.message_content = True
intents.members = True

client = discord.Client(intents=intents)
RVC_CONVERSION_LOCK = asyncio.Lock()
VOICE_ALONE_TIMEOUT_SECONDS = 15 * 60
VOICE_MONITOR_INTERVAL_SECONDS = 30
NGGYU_AUDIO_FILE = (
    Path.home()
    / "Downloads"
    / "Peter Griffin__Rick_Astley___Never_Gonna_Give_You_Up__Official_Video___4K_Remaster__vocals.wav"
)
RVC_CONVERSION_TIMEOUT_SECONDS = 2700
MAX_AUDIO_ATTACHMENT_BYTES = 25 * 1024 * 1024
SUPPORTED_AUDIO_EXTENSIONS = {".mp3", ".wav"}
RVC_PROGRESS_UPDATE_INTERVAL_SECONDS = 5
# Stage boundaries are estimates; actual stage durations vary by track.
RVC_PROGRESS_STAGES = (
    ("[~] Starting AI Cover Generation Pipeline...", "Starting pipeline", 0, 10),
    ("[~] Downloading song...", "Downloading song", 0, 10),
    (
        "[~] Separating Vocals from Instrumental...",
        "Separating vocals from instrumental",
        10,
        20,
    ),
    (
        "[~] Separating Main Vocals from Backup Vocals...",
        "Separating main and backup vocals",
        20,
        30,
    ),
    ("[~] Applying DeReverb to Vocals...", "Removing reverb", 30, 50),
    ("[~] Converting voice using RVC...", "Converting vocals with RVC", 50, 80),
    ("[~] Applying audio effects to Vocals...", "Applying audio effects", 80, 90),
    ("[~] Applying overall pitch change", "Adjusting pitch", 85, 90),
    ("[~] Combining AI Vocals and Instrumentals...", "Mixing the track", 90, 95),
    ("[~] Removing intermediate audio files...", "Cleaning up", 95, 100),
)
RVC_ANSI_ESCAPE_PATTERN = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
RVC_DOWNLOAD_PERCENT_PATTERN = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")
RVC_TQDM_PERCENT_PATTERN = re.compile(r"(\d{1,3})%\s*\|")

hello_list = [
    "Hello there valid user!",
    "lOiS?!",
    "Hi there! Remember, bird is indeed the word!",
    "Howdy!",
    "Cleveland says sup",
    "Why am I here?",
    "Yo!",
    "What's good?",
    "What's crackalackin'?",
    "What's poppin'?",
    "What's happening?",
    "What's new?",
    "Hello! Did you know that I am in your dreams? *peter rizz*",
    "I'm so glad Herbert isn't he- *southern accent from behind* Well hello there little boy!",
    "God dangit Lois! Brian peed on the couch again!",
    "Rehab was supposed to be a fresh start for me. But no matter how many starts I get, there is always the same ending. Everything falls apart, and I end up alone.",
    "How are you in my house? This should be illegal",
    "Thats what I never say to Stewey because God knows where he is",
    "Well, hello to you too! You know, I've always said 'hello' is just the beginning of a beautiful friendship... or a lawsuit. Depends on the day!",
    "Hello? Ah, the universal greeting. Like duct tape, it fixes everything... except maybe my marriage. Sorry, Lois!",
    "Well, hello to you, my friend! You've just entered the Peter Griffin zone. Population: me. Brace yourself!",
]

bird_list = [
    "BIRD IS THE WORD!",
    "BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD",
    "Did somebody say the word?",
    "BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD BIRD",
]

meg_list = [
    "MEG IS THE WORD!",
    "what the hell is a meg?",
    "Very funny dude, I know what a shark is",
    "I HAVE A DAUGHTER?! oh how wonderful...",
]

YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
}
class VoicePacketDropFilter(logging.Filter):
    def __init__(self):
        super().__init__()
        self.last_reported = 0.0

    def filter(self, record):
        if record.levelno >= logging.INFO:
            return True
        if "A packet has been dropped" not in record.getMessage():
            return False

        now = time.monotonic()
        if now - self.last_reported < 5:
            return False
        self.last_reported = now
        return True


class DaveHandshakeFilter(logging.Filter):
    SAFE_PREFIXES = (
        "Preparing for DAVE transition",
        "Executing DAVE transition",
        "DAVE Session downgraded",
        "DAVE Session upgraded",
        "Transition id ",
        "Set MLS external sender",
        "MLS proposals processed",
        "MLS commit processed",
        "MLS welcome processed",
        "Voice websocket binary frame received:",
    )

    def filter(self, record):
        if record.levelno >= logging.INFO:
            return True
        return record.getMessage().startswith(self.SAFE_PREFIXES)


voice_logger = logging.getLogger("discord.voice_client")
voice_logger.setLevel(logging.DEBUG)
voice_logger.addFilter(VoicePacketDropFilter())

gateway_logger = logging.getLogger("discord.gateway")
gateway_logger.setLevel(logging.DEBUG)
gateway_logger.addFilter(DaveHandshakeFilter())


def is_youtube_url(url):
    return normalize_youtube_url(url) is not None


def normalize_youtube_url(url):
    if not isinstance(url, str):
        return None

    url = url.strip().strip("<>")
    if not url:
        return None
    if "://" not in url:
        url = "https://" + url

    try:
        parsed = urlparse(url)
        hostname = parsed.hostname
    except ValueError:
        return None

    if parsed.scheme not in {"http", "https"} or hostname is None:
        return None

    hostname = hostname.casefold()
    if hostname not in YOUTUBE_HOSTS:
        return None

    video_id = None
    path_parts = [part for part in parsed.path.split("/") if part]

    if hostname == "youtu.be":
        if path_parts:
            video_id = path_parts[0]
    elif parsed.path == "/watch":
        video_id = parse_qs(parsed.query).get("v", [None])[0]
    elif len(path_parts) >= 2 and path_parts[0] in {"embed", "v", "shorts", "live"}:
        video_id = path_parts[1]

    if not video_id:
        return None

    return f"https://www.youtube.com/watch?v={video_id}"


class RVCError(Exception):
    pass


@dataclass
class RVCQueueItem:
    message: discord.Message
    response: discord.Message
    input_source: str
    display_name: str
    voice_channel: discord.VoiceChannel
    local_audio: Optional[Path] = None
    converted_audio: Optional[Path] = None
    generation: int = 0


class GuildPlaybackState:
    def __init__(self):
        self.conversion_queue = asyncio.Queue()
        self.ready_queue = asyncio.Queue()
        self.waiting_to_convert = []
        self.waiting_to_play = []
        self.current_conversion = None
        self.current_ready_item = None
        self.current_playback = None
        self.conversion_task = None
        self.playback_task = None
        self.voice_client = None
        self.current_finished = asyncio.Event()
        self.current_finished.set()
        self.alone_since = None
        self.voice_monitor_task = None
        self.playback_generation = 0


guild_playback_states = {}


def cleanup_uploaded_audio(path):
    if path is None:
        return
    try:
        path.unlink(missing_ok=True)
    except OSError as error:
        print(f"Could not remove temporary audio upload {path}: {error!r}")


def get_rvc_settings():
    load_dotenv()
    local_app_data = Path(
        os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
    )
    default_root = local_app_data / "RVC-discord"
    rvc_root = Path(os.getenv("RVC_DISCORD_DIR") or default_root).expanduser().resolve()
    python_path = Path(
        os.getenv("RVC_DISCORD_PYTHON")
        or rvc_root / ".venv" / "Scripts" / "python.exe"
    ).expanduser().resolve()
    model_name = os.getenv("RVC_MODEL_NAME", "PeterGriffin").strip()
    if not model_name or Path(model_name).name != model_name or model_name in {".", ".."}:
        raise RVCError("RVC_MODEL_NAME must be a single model-folder name.")

    return rvc_root, python_path, model_name


def get_rvc_process_environment():
    process_env = os.environ.copy()
    local_app_data = Path(
        os.getenv("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))
    )
    winget_packages = local_app_data / "Microsoft" / "WinGet" / "Packages"
    tool_dirs = []
    if winget_packages.is_dir():
        for pattern, executable in (
            (
                "Gyan.FFmpeg.Essentials_*/ffmpeg-*-essentials_build/bin",
                "ffmpeg.exe",
            ),
            ("ChrisBagwell.SoX_*/sox-*", "sox.exe"),
        ):
            tool_dirs.extend(
                path
                for path in winget_packages.glob(pattern)
                if (path / executable).is_file()
            )

    process_env["PATH"] = os.pathsep.join(
        [*(str(path) for path in tool_dirs), process_env.get("PATH", "")]
    )
    if shutil.which("ffmpeg", path=process_env["PATH"]) is None:
        raise RVCError("RVC-discord requires FFmpeg available on PATH.")
    if shutil.which("sox", path=process_env["PATH"]) is None:
        raise RVCError("RVC-discord requires SoX available on PATH.")
    return process_env


async def convert_audio_with_rvc(input_source, progress_message):
    rvc_root, python_path, model_name = get_rvc_settings()
    main_script = rvc_root / "src" / "main.py"
    model_dir = rvc_root / "rvc_models" / model_name
    model_files = list(model_dir.glob("*.pth"))
    if not main_script.is_file():
        raise RVCError(f"RVC-discord was not found at {rvc_root}.")
    if not python_path.is_file():
        raise RVCError(f"RVC Python environment was not found at {python_path}.")
    if len(model_files) != 1:
        raise RVCError(
            f"Expected exactly one .pth model in {model_dir}; found {len(model_files)}."
        )

    required_assets = (
        rvc_root / "mdxnet_models" / "model_data.json",
        rvc_root / "mdxnet_models" / "UVR-MDX-NET-Voc_FT.onnx",
        rvc_root / "mdxnet_models" / "UVR_MDXNET_KARA_2.onnx",
        rvc_root / "mdxnet_models" / "Reverb_HQ_By_FoxJoy.onnx",
        rvc_root / "rvc_models" / "hubert_base.pt",
        rvc_root / "rvc_models" / "rmvpe.pt",
    )
    missing_assets = [path.name for path in required_assets if not path.is_file()]
    if missing_assets:
        raise RVCError(
            "RVC model assets are missing: "
            + ", ".join(missing_assets)
            + ". Run src/download_models.py in the RVC-discord folder."
        )
    normalized_url = normalize_youtube_url(input_source)
    if normalized_url is not None:
        input_source = normalized_url
    elif not Path(input_source).is_file():
        raise RVCError("The uploaded audio file is no longer available.")

    command = [
        str(python_path),
        "-u",
        str(main_script),
        "-i",
        input_source,
        "-dir",
        model_name,
        "-p",
        "0",
        "-oformat",
        "wav",
    ]
    process_env = get_rvc_process_environment()
    process_env["PYTHONUNBUFFERED"] = "1"
    process_env["PYTHONIOENCODING"] = "utf-8"

    progress_state = {
        "stage": "Starting pipeline",
        "stage_start": 0.0,
        "stage_end": 10.0,
        "stage_percent": 0.0,
        "overall_percent": 0.0,
    }
    last_progress_content = None
    last_progress_update = 0.0
    progress_updates_enabled = True

    async def publish_progress():
        nonlocal last_progress_content
        nonlocal last_progress_update
        nonlocal progress_updates_enabled
        if not progress_updates_enabled:
            return

        content = (
            f"RVC conversion: **{progress_state['stage']}**\n"
            f"Estimated overall progress: "
            f"{progress_state['overall_percent']:.0f}%\n"
            f"Stage progress: {progress_state['stage_percent']:.0f}%"
        )
        now = time.monotonic()
        if content == last_progress_content:
            return
        if now - last_progress_update < RVC_PROGRESS_UPDATE_INTERVAL_SECONDS:
            return

        try:
            await progress_message.edit(content=content)
        except discord.HTTPException as error:
            print(f"Could not update RVC progress message: {error!r}")
            progress_updates_enabled = False
            return

        last_progress_content = content
        last_progress_update = now

    async def process_output_line(line):
        cleaned_line = RVC_ANSI_ESCAPE_PATTERN.sub("", line).replace("\x00", "").strip()
        if not cleaned_line:
            return

        for marker, stage, stage_start, stage_end in RVC_PROGRESS_STAGES:
            if marker in cleaned_line:
                progress_state["stage"] = stage
                progress_state["stage_start"] = float(stage_start)
                progress_state["stage_end"] = float(stage_end)
                progress_state["stage_percent"] = 0.0
                progress_state["overall_percent"] = max(
                    progress_state["overall_percent"],
                    float(stage_start),
                )
                await publish_progress()
                break

        percent_pattern = (
            RVC_DOWNLOAD_PERCENT_PATTERN
            if progress_state["stage"] == "Downloading song"
            else RVC_TQDM_PERCENT_PATTERN
        )
        percent_match = percent_pattern.search(cleaned_line)
        if percent_match is None:
            return

        stage_percent = min(100.0, float(percent_match.group(1)))
        progress_state["stage_percent"] = max(
            progress_state["stage_percent"],
            stage_percent,
        )
        estimated_percent = progress_state["stage_start"] + (
            progress_state["stage_end"] - progress_state["stage_start"]
        ) * stage_percent / 100
        progress_state["overall_percent"] = max(
            progress_state["overall_percent"],
            estimated_percent,
        )
        await publish_progress()

    async def stream_process_output():
        if process.stdout is None:
            raise RVCError("Could not read RVC conversion output.")

        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        output_tail = ""
        pending_line = ""
        while True:
            chunk = await process.stdout.read(4096)
            if not chunk:
                break

            decoded_chunk = decoder.decode(chunk)
            output_tail = (output_tail + decoded_chunk)[-12000:]
            pending_line += decoded_chunk
            lines = re.split(r"[\r\n]", pending_line)
            pending_line = lines.pop()
            for line in lines:
                await process_output_line(line)
            if len(pending_line) > 8192:
                await process_output_line(pending_line)
                pending_line = ""

        pending_line += decoder.decode(b"", final=True)
        if pending_line:
            await process_output_line(pending_line)
        return output_tail

    async def collect_process_output():
        output_tail = await stream_process_output()
        return output_tail, await process.wait()

    await publish_progress()
    process = await asyncio.create_subprocess_exec(
        *command,
        cwd=str(rvc_root),
        env=process_env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
        creationflags=(
            subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        ),
    )
    try:
        output_text, process_returncode = await asyncio.wait_for(
            collect_process_output(),
            timeout=RVC_CONVERSION_TIMEOUT_SECONDS,
        )
    except asyncio.TimeoutError as error:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise RVCError("RVC conversion timed out after 45 minutes.") from error
    except asyncio.CancelledError:
        if process.returncode is None:
            process.kill()
        await process.wait()
        raise

    if process_returncode != 0:
        print(
            f"RVC conversion failed (exit code {process_returncode}):\n"
            f"{output_text[-4000:]}"
        )
        raise RVCError(
            f"RVC conversion failed with exit code {process_returncode}; "
            "check the bot console for details."
        )

    output_prefix = "[+] Cover generated at "
    generated_path = next(
        (
            line[len(output_prefix):].strip()
            for line in reversed(output_text.splitlines())
            if line.startswith(output_prefix)
        ),
        None,
    )
    if generated_path is None:
        print(f"RVC did not report an output path:\n{output_text[-4000:]}")
        raise RVCError("RVC finished without reporting a converted audio file.")

    converted_audio = Path(generated_path)
    if not converted_audio.is_absolute():
        converted_audio = rvc_root / converted_audio
    converted_audio = converted_audio.resolve()
    output_dir = (rvc_root / "song_output").resolve()
    try:
        converted_audio.relative_to(output_dir)
    except ValueError as error:
        raise RVCError("RVC reported an output outside its song_output folder.") from error
    if not converted_audio.is_file():
        raise RVCError("RVC reported success, but the converted audio file is missing.")
    return converted_audio


def create_test_tone_source():
    samples = array.array("h")
    for index in range(48000 * 3):
        sample = int(12000 * math.sin(2 * math.pi * 440 * index / 48000))
        samples.extend((sample, sample))
    if sys.byteorder != "little":
        samples.byteswap()
    return discord.PCMAudio(io.BytesIO(samples.tobytes()))


@client.event
async def on_ready():
    print(f"We have logged in as {client.user}")


def get_guild_playback_state(guild):
    state = guild_playback_states.get(guild.id)
    if state is None:
        state = GuildPlaybackState()
        guild_playback_states[guild.id] = state
        state.conversion_task = asyncio.create_task(convert_guild_queue(guild, state))
        state.playback_task = asyncio.create_task(play_guild_queue(guild, state))
        state.voice_monitor_task = asyncio.create_task(monitor_guild_voice(guild, state))
    return state


async def convert_guild_queue(guild, state):
    while True:
        item = await state.conversion_queue.get()
        state.waiting_to_convert.remove(item)
        state.current_conversion = item
        try:
            if item.generation != state.playback_generation:
                await item.response.edit(content="Cancelled because `!stop` was used.")
                continue

            await item.response.edit(
                content="Converting this track with the Peter Griffin RVC model..."
            )
            async with RVC_CONVERSION_LOCK:
                item.converted_audio = await convert_audio_with_rvc(
                    item.input_source, item.response
                )
            if item.generation != state.playback_generation:
                await item.response.edit(content="Cancelled because `!stop` was used.")
                continue
            await item.response.edit(
                content="Conversion finished. Waiting for the current track to finish."
            )
            if item.generation != state.playback_generation:
                await item.response.edit(content="Cancelled because `!stop` was used.")
                continue
            state.waiting_to_play.append(item)
            await state.ready_queue.put(item)
        except (RVCError, OSError) as error:
            print(f"RVC playback request failed: {error!r}")
            await item.response.edit(content=f"I couldn't convert this track: {error}")
        except asyncio.TimeoutError:
            await item.response.edit(
                content="RVC conversion timed out. Please try a shorter track."
            )
        finally:
            if state.current_conversion is item:
                state.current_conversion = None
            cleanup_uploaded_audio(item.local_audio)
            state.conversion_queue.task_done()


async def connect_guild_voice(guild, state, item):
    voice_client = guild.voice_client
    try:
        if voice_client is None:
            voice_client = await item.voice_channel.connect()
        elif voice_client.channel != item.voice_channel:
            if voice_client.is_playing() or voice_client.is_paused():
                raise discord.ClientException(
                    "The bot is already playing in another voice channel."
                )
            await voice_client.move_to(item.voice_channel)
    except RuntimeError:
        raise RVCError(
            "Discord voice support is unavailable. Reinstall the requirements "
            "and restart the bot."
        )
    except (discord.ClientException, discord.Forbidden, discord.HTTPException, OSError):
        raise RVCError(
            "I couldn't join that voice channel. Check that I have Connect and "
            "Speak permissions."
        )
    state.voice_client = voice_client
    return voice_client


async def play_guild_queue(guild, state):
    while True:
        item = await state.ready_queue.get()
        try:
            state.waiting_to_play.remove(item)
            state.current_ready_item = item
            if item.generation != state.playback_generation:
                await item.response.edit(content="Cancelled because `!stop` was used.")
                continue

            voice_client = await connect_guild_voice(guild, state, item)
            if item.generation != state.playback_generation:
                if voice_client.is_connected():
                    await voice_client.disconnect()
                await item.response.edit(content="Cancelled because `!stop` was used.")
                continue

            if voice_client.is_playing() or voice_client.is_paused():
                if not state.current_finished.is_set():
                    await state.current_finished.wait()
                else:
                    while voice_client.is_playing() or voice_client.is_paused():
                        await asyncio.sleep(0.1)

            if item.generation != state.playback_generation:
                if voice_client.is_connected():
                    await voice_client.disconnect()
                await item.response.edit(content="Cancelled because `!stop` was used.")
                continue

            source = discord.FFmpegPCMAudio(
                str(item.converted_audio),
                executable=get_ffmpeg_exe(),
                options="-vn",
            )
            finished = asyncio.Event()
            state.current_finished = finished
            state.current_ready_item = None
            state.current_playback = item

            def report_playback_result(error):
                if error is not None:
                    print(f"Playback failed: {error!r}")
                    message = (
                        "Playback stopped because the audio stream failed. "
                        "Check the bot console for details."
                    )
                    asyncio.run_coroutine_threadsafe(
                        item.message.channel.send(message),
                        client.loop,
                    )

                def mark_playback_finished():
                    if state.current_playback is item:
                        state.current_playback = None
                    finished.set()

                client.loop.call_soon_threadsafe(mark_playback_finished)

            try:
                voice_client.play(source, after=report_playback_result)
            except (discord.ClientException, OSError) as error:
                if state.current_playback is item:
                    state.current_playback = None
                source.cleanup()
                raise RVCError(
                    f"Playback startup failed ({type(error).__name__}): {error}"
                )

            _, _, model_name = get_rvc_settings()
            model_suffix = f" ({model_name} Ver)"
            title = item.converted_audio.stem
            if title.endswith(model_suffix):
                title = title[:-len(model_suffix)]
            await item.response.edit(
                content=f"Now playing **{title}** with {model_name} RVC conversion."
            )
        except (RVCError, OSError) as error:
            print(f"RVC playback request failed: {error!r}")
            await item.response.edit(content=f"I couldn't play this track: {error}")
        finally:
            if state.current_ready_item is item:
                state.current_ready_item = None
            state.ready_queue.task_done()


async def monitor_guild_voice(guild, state):
    while True:
        await asyncio.sleep(VOICE_MONITOR_INTERVAL_SECONDS)
        voice_client = guild.voice_client
        if voice_client is None or not voice_client.is_connected():
            state.alone_since = None
            continue

        has_human_listener = any(
            member != guild.me and not member.bot
            for member in voice_client.channel.members
        )
        if has_human_listener:
            state.alone_since = None
            continue

        if state.alone_since is None:
            state.alone_since = time.monotonic()
            continue

        if time.monotonic() - state.alone_since < VOICE_ALONE_TIMEOUT_SECONDS:
            continue

        print(
            f"Leaving {guild.name} voice channel after "
            f"{VOICE_ALONE_TIMEOUT_SECONDS // 60} minutes alone."
        )
        await voice_client.disconnect()
        state.voice_client = None
        state.alone_since = None


async def get_voice_channel_from_message(message, server_prompt, voice_prompt):
    guild = message.guild
    member = message.author
    if guild is None or not isinstance(member, discord.Member):
        await message.reply(server_prompt)
        return None

    voice_state = member.voice
    if voice_state is None or voice_state.channel is None:
        await message.reply(voice_prompt)
        return None

    return voice_state.channel


async def queue_audio_from_message(
    message,
    input_source,
    display_name,
    voice_channel,
    local_audio=None,
):
    state = get_guild_playback_state(message.guild)
    generation = state.playback_generation
    enqueued = False
    item = None
    try:
        response = await message.reply(
            "Your track was added to the queue. Conversion will run while other "
            "tracks are playing."
        )
        item = RVCQueueItem(
            message=message,
            response=response,
            input_source=input_source,
            display_name=display_name,
            voice_channel=voice_channel,
            local_audio=local_audio,
            generation=generation,
        )
        state.waiting_to_convert.append(item)
        await state.conversion_queue.put(item)
        enqueued = True
    finally:
        if not enqueued:
            if item is not None and item in state.waiting_to_convert:
                state.waiting_to_convert.remove(item)
            cleanup_uploaded_audio(local_audio)


async def play_from_message(message, url):
    voice_channel = await get_voice_channel_from_message(
        message,
        "Use `!play` in a server.",
        "Join a voice channel first, then use `!play`.",
    )
    if voice_channel is None:
        return

    if not is_youtube_url(url):
        await message.reply("Please provide a valid YouTube video URL.")
        return
    url = normalize_youtube_url(url)

    await queue_audio_from_message(message, url, url, voice_channel)


async def queue_audio_attachment(message, attachment, voice_channel):
    extension = Path(attachment.filename).suffix.casefold()
    if extension not in SUPPORTED_AUDIO_EXTENSIONS:
        await message.reply("Only `.mp3` and `.wav` files are supported.")
        return

    if attachment.size > MAX_AUDIO_ATTACHMENT_BYTES:
        await message.reply(
            "Audio uploads must be 25 MiB or smaller. Please upload a shorter "
            "or compressed file."
        )
        return

    local_audio = None
    try:
        with tempfile.NamedTemporaryFile(
            prefix="peter-griffin-",
            suffix=extension,
            delete=False,
        ) as temporary_file:
            local_audio = Path(temporary_file.name)

        bytes_saved = await attachment.save(local_audio)
        if bytes_saved != attachment.size:
            raise OSError("The saved upload size did not match Discord's file size.")
    except (discord.HTTPException, OSError) as error:
        cleanup_uploaded_audio(local_audio)
        print(f"Could not save uploaded audio: {error!r}")
        await message.reply(
            f"I couldn't save that audio upload ({type(error).__name__})."
        )
        return

    await queue_audio_from_message(
        message,
        str(local_audio),
        attachment.filename,
        voice_channel,
        local_audio=local_audio,
    )


async def play_audio_attachments_from_message(message, attachments):
    voice_channel = await get_voice_channel_from_message(
        message,
        "Upload an audio file in a server.",
        "Join a voice channel first, then upload an audio file.",
    )
    if voice_channel is None:
        return

    for attachment in attachments:
        await queue_audio_attachment(message, attachment, voice_channel)


def get_queue_item_label(item):
    if item.converted_audio is not None:
        return item.converted_audio.stem
    return item.display_name


async def queue_from_message(message):
    guild = message.guild
    if guild is None:
        await message.reply("Use `!queue` in a server.")
        return

    state = guild_playback_states.get(guild.id)
    if state is None:
        await message.reply("The queue is empty.")
        return

    entries = []
    voice_client = guild.voice_client
    if (
        state.current_playback is not None
        and voice_client is not None
        and (voice_client.is_playing() or voice_client.is_paused())
    ):
        status = "Paused" if voice_client.is_paused() else "Playing"
        entries.append((status, state.current_playback))

    if state.current_ready_item is not None:
        entries.append(("Waiting to play", state.current_ready_item))

    if state.current_conversion is not None:
        status = (
            "Converting"
            if state.current_conversion.generation == state.playback_generation
            else "Cancelling conversion"
        )
        entries.append((status, state.current_conversion))

    entries.extend(("Waiting to play", item) for item in state.waiting_to_play)
    entries.extend(
        ("Waiting to convert", item) for item in state.waiting_to_convert
    )

    if not entries:
        await message.reply("The queue is empty.")
        return

    chunks = []
    chunk = "**Peter's queue**"
    for status, item in entries:
        label = " ".join(get_queue_item_label(item).split())
        if len(label) > 1500:
            label = label[:1497] + "..."
        line = f"**{status}:** {label}"
        if len(chunk) + len(line) + 1 > 1900:
            chunks.append(chunk)
            chunk = "**Peter's queue (continued)**"
        chunk += f"\n{line}"
    chunks.append(chunk)

    await message.reply(
        chunks[0],
        allowed_mentions=discord.AllowedMentions.none(),
    )
    for chunk in chunks[1:]:
        await message.channel.send(
            chunk,
            allowed_mentions=discord.AllowedMentions.none(),
        )


async def skip_from_message(message):
    guild = message.guild
    if guild is None:
        await message.reply("Use `!skip` in a server.")
        return

    voice_client = guild.voice_client
    if voice_client is None or not (
        voice_client.is_playing() or voice_client.is_paused()
    ):
        await message.reply("Nothing is playing right now.")
        return

    voice_client.stop()
    await message.reply("Skipped the current track.")


async def pause_from_message(message):
    guild = message.guild
    if guild is None:
        await message.reply("Use `!pause` in a server.")
        return

    voice_client = guild.voice_client
    if voice_client is None or not voice_client.is_connected():
        await message.reply("Peter isn't connected to a voice channel.")
        return
    if voice_client.is_paused():
        await message.reply("Playback is already paused. Use `!resume` to continue.")
        return
    if not voice_client.is_playing():
        await message.reply("Nothing is playing right now.")
        return

    voice_client.pause()
    await message.reply("Paused playback. Use `!resume` to continue.")


async def resume_from_message(message):
    guild = message.guild
    if guild is None:
        await message.reply("Use `!resume` in a server to continue playback.")
        return

    voice_client = guild.voice_client
    if voice_client is None or not voice_client.is_connected():
        await message.reply("Peter isn't connected to a voice channel.")
        return
    if voice_client.is_playing():
        await message.reply("Playback is already playing.")
        return
    if not voice_client.is_paused():
        await message.reply("Nothing is paused right now.")
        return

    voice_client.resume()
    await message.reply("Resumed playback.")


async def stop_from_message(message):
    guild = message.guild
    if guild is None:
        await message.reply("Use `!stop` in a server.")
        return

    state = guild_playback_states.get(guild.id)
    pending_items = []
    if state is not None:
        state.playback_generation += 1
        for queue in (state.conversion_queue, state.ready_queue):
            while True:
                try:
                    item = queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                queue.task_done()
                pending_items.append(item)
                cleanup_uploaded_audio(item.local_audio)
        state.waiting_to_convert.clear()
        state.waiting_to_play.clear()
        state.current_ready_item = None
        state.current_playback = None

    voice_client = guild.voice_client
    is_connected = voice_client is not None and voice_client.is_connected()
    if is_connected:
        await voice_client.disconnect()
    if state is not None:
        state.voice_client = None

    if is_connected:
        await message.reply(
            "Stopped playback, cleared queued tracks, and disconnected Peter "
            "from the voice channel."
        )
    else:
        await message.reply(
            "Cleared queued tracks. Peter isn't connected to a voice channel."
        )

    for item in pending_items:
        await item.response.edit(content="Cancelled because `!stop` was used.")


async def play_nggyu_from_message(message):
    guild = message.guild
    member = message.author
    if guild is None or not isinstance(member, discord.Member):
        await message.reply("Use `!nggyu` in a server.")
        return

    voice_state = member.voice
    if voice_state is None or voice_state.channel is None:
        await message.reply("Join a voice channel first, then use `!nggyu`.")
        return

    get_guild_playback_state(guild)

    if not NGGYU_AUDIO_FILE.is_file():
        await message.reply("I couldn't find the licensed WAV file in your Downloads folder.")
        return

    response = await message.reply("Starting the licensed audio file...")
    voice_client = guild.voice_client
    try:
        if voice_client is None:
            voice_client = await voice_state.channel.connect()
        elif voice_client.channel != voice_state.channel:
            await voice_client.move_to(voice_state.channel)
    except RuntimeError:
        await response.edit(
            content=(
                "Discord voice support is unavailable. Reinstall the requirements "
                "and restart the bot."
            )
        )
        return
    except (discord.ClientException, discord.Forbidden, discord.HTTPException, OSError):
        await response.edit(
            content=(
                "I couldn't join that voice channel. Check that I have Connect and "
                "Speak permissions."
            )
        )
        return

    source = None
    try:
        source = discord.FFmpegPCMAudio(
            str(NGGYU_AUDIO_FILE),
            executable=get_ffmpeg_exe(),
            options="-vn",
        )
        if voice_client.is_playing() or voice_client.is_paused():
            voice_client.stop()

        def report_playback_error(error):
            if error is None:
                return

            print(f"Local audio playback failed: {error!r}")
            asyncio.run_coroutine_threadsafe(
                message.channel.send(
                    "Local audio playback stopped unexpectedly. "
                    "Check the bot console for details."
                ),
                client.loop,
            )

        voice_client.play(source, after=report_playback_error)
    except (discord.ClientException, OSError) as error:
        if source is not None:
            source.cleanup()
        print(f"Local audio playback startup failed: {error!r}")
        await response.edit(
            content=f"Couldn't start local audio playback ({type(error).__name__}): {error}"
        )
        return

    await response.edit(content="Now playing the licensed WAV file unchanged.")


async def play_test_tone(message):
    guild = message.guild
    member = message.author
    if guild is None or not isinstance(member, discord.Member):
        await message.reply("Use `!testaudio` in a server.")
        return

    voice_state = member.voice
    if voice_state is None or voice_state.channel is None:
        await message.reply("Join a voice channel first, then use `!testaudio`.")
        return

    get_guild_playback_state(guild)

    voice_client = guild.voice_client
    try:
        if voice_client is None:
            voice_client = await voice_state.channel.connect()
        elif voice_client.channel != voice_state.channel:
            await voice_client.move_to(voice_state.channel)

        source = create_test_tone_source()
        if voice_client.is_playing() or voice_client.is_paused():
            voice_client.stop()

        def report_test_tone_error(error):
            if error is None:
                status = "Test tone finished; the voice player reported no error."
            else:
                print(f"Test-tone playback failed: {error!r}")
                status = (
                    f"Test-tone playback failed: {type(error).__name__}: {error}"
                )
            asyncio.run_coroutine_threadsafe(
                message.channel.send(status),
                client.loop,
            )

        voice_client.play(source, after=report_test_tone_error)
    except (
        RuntimeError,
        discord.ClientException,
        discord.Forbidden,
        discord.HTTPException,
        OSError,
    ) as error:
        await message.reply(f"Couldn't play the test tone: {type(error).__name__}: {error}")
        return

    await message.reply("Sending a 3-second PCM test tone (FFmpeg bypassed).")


async def report_voice_status(message):
    guild = message.guild
    voice_client = guild.voice_client if guild is not None else None
    if voice_client is None:
        await message.reply("Peter isn't connected to a voice channel.")
        return

    bot_member = guild.me
    voice_state = bot_member.voice
    permissions = voice_client.channel.permissions_for(bot_member)
    connection = voice_client._connection
    dave_version = connection.dave_protocol_version
    dave_session = connection.dave_session
    session_ready = dave_session.ready if dave_session is not None else False
    session_can_encrypt = (
        getattr(dave_session, "can_encrypt", "not exposed")
        if dave_session is not None
        else False
    )
    connection_can_encrypt = connection.can_encrypt
    dave_status = str(dave_session.status) if dave_session is not None else "none"
    dave_epoch = dave_session.epoch if dave_session is not None else None

    await message.reply(
        "Voice diagnostics: "
        f"connected={voice_client.is_connected()}, "
        f"speak_allowed={permissions.speak}, "
        f"server_muted={voice_state.mute if voice_state else 'unknown'}, "
        f"server_deafened={voice_state.deaf if voice_state else 'unknown'}, "
        f"self_muted={voice_state.self_mute if voice_state else 'unknown'}, "
        f"self_deafened={voice_state.self_deaf if voice_state else 'unknown'}, "
        f"dave_version={dave_version}, "
        f"dave_status={dave_status}, "
        f"dave_epoch={dave_epoch}, "
        f"dave_session_ready={session_ready}, "
        f"dave_session_can_encrypt={session_can_encrypt}, "
        f"connection_can_encrypt={connection_can_encrypt}"
    )


@client.event
async def on_message(message):
    if message.author == client.user:
        return

    command_parts = message.content.split(maxsplit=1)
    audio_attachments = [
        attachment
        for attachment in message.attachments
        if Path(attachment.filename).suffix.casefold()
        in SUPPORTED_AUDIO_EXTENSIONS
    ]
    if command_parts and command_parts[0].casefold() == "!testaudio":
        await play_test_tone(message)
        return

    if command_parts and command_parts[0].casefold() == "!voicecheck":
        await report_voice_status(message)
        return

    if command_parts and command_parts[0].casefold() == "!nggyu":
        if len(command_parts) > 1:
            await message.reply("Usage: `!nggyu`")
        else:
            await play_nggyu_from_message(message)
        return

    if command_parts and command_parts[0].casefold() == "!skip":
        if len(command_parts) > 1:
            await message.reply("Usage: `!skip`")
        else:
            await skip_from_message(message)
        return

    if command_parts and command_parts[0].casefold() == "!stop":
        if len(command_parts) > 1:
            await message.reply("Usage: `!stop`")
        else:
            await stop_from_message(message)
        return

    if command_parts and command_parts[0].casefold() == "!pause":
        if len(command_parts) > 1:
            await message.reply("Usage: `!pause`")
        else:
            await pause_from_message(message)
        return

    if command_parts and command_parts[0].casefold() == "!resume":
        if len(command_parts) > 1:
            await message.reply("Usage: `!resume`")
        else:
            await resume_from_message(message)
        return

    if command_parts and command_parts[0].casefold() == "!queue":
        if len(command_parts) > 1:
            await message.reply("Usage: `!queue`")
        else:
            await queue_from_message(message)
        return

    if command_parts and command_parts[0].casefold() == "!play":
        if len(command_parts) == 1:
            if audio_attachments:
                await play_audio_attachments_from_message(
                    message,
                    audio_attachments,
                )
            elif message.attachments:
                await message.reply("Only `.mp3` and `.wav` files are supported.")
            else:
                await message.reply(
                    "Usage: `!play <YouTube URL>` or attach an `.mp3`/`.wav` "
                    "file. Use `!resume` to continue paused playback."
                )
        else:
            await play_from_message(message, command_parts[1].strip())
        return

    if audio_attachments:
        await play_audio_attachments_from_message(message, audio_attachments)
        return

    content = message.content.casefold()

    if "hello" in content:
        await message.channel.send(random.choice(hello_list))
        print(content)

    if "what is the word" in content:
        await message.channel.send(random.choice(bird_list))
        print(content)
    elif "bird" in content:
        await message.channel.send(random.choice(bird_list))
        print(content)

    if "meg" in content:
        await message.channel.send(random.choice(meg_list))
        print(content)


def main():
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(levelname)s %(name)s: %(message)s",
    )
    token = os.getenv("DISCORD_TOKEN") or os.getenv("TOKEN")
    if not token:
        raise SystemExit(
            "Missing Discord bot token. Set DISCORD_TOKEN in your environment "
            "before running this bot."
        )
    try:
        client.run(token)
    except discord.LoginFailure:
        raise SystemExit(
            "Discord rejected the bot token. Reset the token in the Discord "
            "Developer Portal and replace DISCORD_TOKEN in Discord Bot/.env."
        )


if __name__ == "__main__":
    main()
