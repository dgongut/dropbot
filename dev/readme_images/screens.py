"""Las pantallas del bot que salen en el README, para readme_images.sh.

Salen del código del bot, así que una imagen dice lo que dice el bot. Lo
inventado son los ficheros: películas y una serie que cualquiera puede
compartir. Solo tiene sentido en el contenedor de readme_images.sh, que monta
vacías las carpetas en las que escribe. Cada pantalla va, en los dos idiomas, a
un fichero que carga page.html, en el mismo HTML que se le manda a Telegram.
"""

import asyncio
import json
import os
import shutil
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "src"))
os.environ.update({"TELEGRAM_TOKEN": "1:fake", "TELEGRAM_ADMIN": "1", "TELEGRAM_API_ID": "1", "TELEGRAM_API_HASH": "fake"})

from utils import rich_client

rich_client.RichTelegramClient = MagicMock(return_value=MagicMock(on=lambda *args, **kwargs: lambda function: function))

import dropbot
import folders
import settings
from handlers import arrivals, files, home, manage, pages, picker
from handlers import settings as settings_screens
from state import pickers, register_manage_action

MB, GB = 1024 ** 2, 1024 ** 3
SERIES = "/media/series/Pioneer One"
MOVIES = "/media/movies"
PACK = "/downloads/Pioneer.One.2010.COMPLETE.720p.WEB-DL"
ON_DISK = {
    "/video/Big Buck Bunny (2008) - 1080p.mkv": 0.9 * GB,
    "/video/Nosferatu (1922) - 1080p.mkv": 7.4 * GB,
    "/video/Sintel.2010.1080p.BluRay.x264.mkv": 1.2 * GB,
    "/video/Tears of Steel (2012) - 2160p.mkv": 6.3 * GB,
    "/downloads/pioneer-one-posters.zip": 48 * MB,
    "/audio/Pioneer One - Main Theme.mp3": 6 * MB,
    "/video/Blender/Cosmos Laundromat (2015) - 2160p.mkv": 2.9 * GB,
    "/video/Blender/Elephants Dream (2006) - 1080p.mkv": 0.8 * GB,
    f"{MOVIES}/F. W. Murnau/Faust (1926) - 1080p.mkv": 8.1 * GB,
    f"{MOVIES}/F. W. Murnau/Sunrise (1927) - 1080p.mkv": 7.8 * GB,
    f"{MOVIES}/Fritz Lang/Metropolis (1927) - 1080p.mkv": 9.6 * GB,
    **{f"{SERIES}/1x0{number} - Pioneer One - 720p.mkv": 640 * MB for number in range(1, 6)},
}
# Una serie sin ordenar, para la pantalla que la renombra entera
IN_PACK = {
    f"{PACK}/Extras/Making.of.mkv": 210 * MB,
    **{f"{PACK}/Pioneer.One.S01.720p.WEB-DL/Pioneer.One.S01E{number:02d}.720p.mkv": 640 * MB for number in range(1, 7)},
}
EPISODE = "Pioneer.One.S01E06.720p.WEB-DL.mkv"
RENAMED = "1x06 - Pioneer One - 720p.mkv"
CLIP = "Big Buck Bunny 60fps 4K.mp4"


def put(path, size):
    """Un fichero de ese tamaño que no ocupa nada."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.truncate(int(size))
    return path


# Lo que el bot manda o pinta, en orden, como (texto, botones)
shown = []


def record(text_at):
    async def sender(*args, buttons=None, **kwargs):
        shown.append((args[text_at], buttons))
        return SimpleNamespace(id=1, chat_id=1)
    return sender


async def nothing(*args, **kwargs):
    return None


for module in (dropbot, arrivals, files, home, manage, pages, picker, settings_screens):
    for name in ("safe_edit", "safe_reply", "safe_respond", "safe_reply_in_topic", "safe_send_message"):
        if hasattr(module, name):
            setattr(module, name, record(1))
    for name in ("safe_answer", "safe_delete", "get_topic"):
        if hasattr(module, name):
            setattr(module, name, nothing)


async def not_direct(url):
    return False, None, None, None, None


async def no_playlist(url):
    return False, 0, None


async def a_video(url):
    return "video"


async def about(path):
    """Lo que ffprobe diría de un vídeo de verdad."""
    clip = path.endswith(".mp4")
    return {"type": "video", "size_formatted": dropbot.format_file_size(os.path.getsize(path)), "duration_formatted": "10:34" if clip else "38:12",
            "resolution": "1920x1080" if clip else "1280x720", "codec_video": "H264", "codec_audio": "AAC", "bitrate": None}


dropbot.is_direct_download_url, dropbot.detect_playlist = not_direct, no_playlist
dropbot.detect_content_type, dropbot.get_file_info = a_video, about


def event():
    return SimpleNamespace(id=1, chat_id=1, sender_id=1, message_id=1, raw_text="", is_private=True)


async def last(coroutine, how_many=1):
    """Lo último que se ha enseñado al ejecutarla."""
    await coroutine
    return shown[-1] if how_many == 1 else shown[-how_many:]


async def arrive(name, size, directory):
    """Llega un episodio: el aviso de que se ha descargado y lo que se ofrece."""
    path = put(os.path.join(directory, name), size)
    done, offered = await last(dropbot.handle_success(event(), path, show_action_buttons=False), 2)
    for place in (path, os.path.join(SERIES, RENAMED)):
        if os.path.exists(place):
            os.remove(place)
    return done, offered


async def screens(language):
    settings.put("language", language.upper())
    found = {}
    for path, size in ON_DISK.items():
        put(path, size)

    # Un enlace: qué bajar, y qué hacer con lo descargado
    dropbot.pending_urls["1"] = {"url": "", "playlist_count": 1}
    found["ask_format"] = await last(dropbot.analyze_url(event(), "", "1", object()))
    clip = put(f"/video/{CLIP}", 158 * MB)
    found["clip"], found["ask_send"] = await last(dropbot.handle_success(event(), clip), 2)
    os.remove(clip)

    # Un episodio: se propone la carpeta de su serie, o va directo y con su nombre
    found["series_done"], found["series_suggested"] = await arrive(EPISODE, 640 * MB, "/video")
    settings.put("series.direct", True)
    settings.put("rename.auto", True)
    found["episode"], found["series_placed"] = await arrive(EPISODE, 640 * MB, "/video")
    settings.put("series.direct", False)
    settings.put("rename.auto", False)

    found["explorer"] = await last(files.open_folder(event(), register_manage_action("/video")))
    found["find"] = await last(files.send_find(event(), "pioneer", None))
    film = register_manage_action("/video/Nosferatu (1922) - 1080p.mkv")
    found["file"] = await last(manage.show_file_actions(event(), film))
    await files.start_move(event(), film)
    # Con una carpeta abierta, que es donde se ve cómo se va de una a otra
    picker_id = next(reversed(pickers))
    pickers[picker_id]["current"] = MOVIES
    found["move"] = await last(picker.show(event(), picker_id))
    found["rename"] = await last(manage.show_file_actions(event(), register_manage_action("/video/Sintel.2010.1080p.BluRay.x264.mkv")))
    for path, size in IN_PACK.items():
        put(path, size)
    found["rename_all"] = await last(files.rename_folder_preview(event(), register_manage_action(PACK)))
    shutil.rmtree(PACK)
    found["settings"] = settings_screens.build_main()
    found["links"] = settings_screens.build_links()
    found["quality"] = settings_screens.build_url_quality()

    return {name: rich_client.rich_html(text, buttons) or f"<p>{rich_client.plain_html(text)}</p>".replace("\n", "<br>")
            for name, (text, buttons) in found.items()}


async def main():
    folders.add_favorite("/media/series")
    data = {language: await screens(language) for language in ("es", "en")}
    with open(sys.argv[1], "w", encoding="utf-8") as output:
        output.write(f"window.DATA = {json.dumps(data, ensure_ascii=False)};\n")


os.makedirs("/media/series", exist_ok=True)
asyncio.run(main())
