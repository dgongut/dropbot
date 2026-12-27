"""La ficha de un elemento de /manage y lo que se hace desde ella.

Renombrarlo escribiendo el nombre, eliminarlo, enviarlo a Telegram y
descomprimirlo. El explorador, mover, renombrar con la sugerencia y las acciones
sobre varios elementos están en files.py.

El estado compartido llega por `state`, los envíos por `utils.telegram_helpers`,
y las tres funciones del pipeline de envío que siguen en dropbot.py se
inyectan con `init()` para no crear un ciclo de imports (dropbot importa este
módulo, no al revés).
"""

import asyncio
import hashlib
import os
import re
import shutil
import stat
import time
from collections import namedtuple

import rarfile
from telethon import Button, events
from telethon.tl.types import DocumentAttributeFilename, MessageMediaWebPage

from basic import (
    MAX_FILENAME_BYTES, clean_rar_base_name, display_name, has_invisible_chars, is_admin, is_compressed_file,
    is_split_zip, md_code,
)
import fileops
import folders
import settings
import stats
from handlers import inputs, trail
from config import EXTENSIONS_AUDIO, EXTENSIONS_VIDEO, MAX_TELEGRAM_FILE_SIZE
from logger import debug, error, warning
from services.extraction_service import extract_file
from services.video_service import (
    generate_video_thumbnail, get_video_metadata, original_if_converted_too_large,
)
from state import (
    extractions_in_progress, offer_button, pending_file_actions, pending_renames, press_button, repoint,
)
from translations import PARSE_MODE, get_text
from utils import rich_text, unfinished
from utils.buttons import CLOSE, DELETE, SUGGESTED, close, leave_row
from utils.file_helpers import EXTRACTING_SUFFIX, format_file_size, item_icon, partial_name
from utils.telegram_helpers import (
    check_admin_and_warn, get_topic, outlive_handler, remove_message, safe_answer, safe_delete, safe_edit,
    safe_send_message,
)

# Inyectadas por init() desde dropbot.py: son el pipeline de envío a Telegram,
# que sigue viviendo allí porque lo comparte con las descargas de URL
convert_video_to_telegram_compatible = None
create_upload_progress_callback = None
_send_file_fast = None


def init(bot, **dependencies):
    """Inyecta las dependencias de dropbot.py y registra los handlers en `bot`."""
    globals().update(dependencies)

    missing = [name for name in ("convert_video_to_telegram_compatible",
                                 "create_upload_progress_callback",
                                 "_send_file_fast") if globals()[name] is None]
    if missing:
        raise RuntimeError(f"handlers.manage.init() sin dependencias: {missing}")

    for event, handler in _registrations():
        bot.on(event)(handler)


def _registrations():
    """Los eventos de Telegram que atiende este módulo."""
    return [
        (events.CallbackQuery(pattern=b"(listcat|managecat):(.+)"), handle_retired_button),
        (events.CallbackQuery(pattern=b"fileact:(.+)"), handle_file_action),
        (events.CallbackQuery(pattern=b"download:(.+)"), handle_download_file),
        (events.CallbackQuery(pattern=CLOSE.encode()), handle_close),
        (events.CallbackQuery(pattern=b"delete:(.+)"), handle_delete_file),
        (events.CallbackQuery(pattern=b"confirmdelete:(.+)"), handle_confirm_delete),
        (events.CallbackQuery(pattern=b"rename:(.+)"), handle_rename_file),
        (events.NewMessage(func=is_rename_answer), handle_rename_input),
        (events.CallbackQuery(pattern=b"extract:(.+)"), handle_extract_file),
        (events.CallbackQuery(pattern=b"(delcompressed|keepcompressed):(.+)"), handle_compressed_file_action),
    ]


# ---------------------------------------------------------------------------
# De qué elemento se habla
# ---------------------------------------------------------------------------

def item_name(path):
    """El nombre de un elemento, para hablar de él en un texto."""
    return f"**{rich_text.literal(os.path.basename(path))}**"


def item_label(path):
    """Su nombre con el icono de lo que es."""
    return f"{item_icon(os.path.basename(path), os.path.isdir(path))} {item_name(path)}"


async def show_gone(event, path=None):
    """El elemento de un botón ya no está: se dice, y se vuelve al listado."""
    await safe_edit(event, get_text("error_item_not_found"), buttons=[leave_row(trail.back(event, path))],
                    parse_mode=PARSE_MODE)


async def existing(event, file_id):
    """La ruta de un botón, o None (y se dice) si lo que señala ya no está."""
    path = pending_file_actions.get(file_id)
    if path and os.path.lexists(path):
        return path
    await show_gone(event, path)
    return None


async def actionable(event, file_id):
    """La ruta de un botón que renombra, mueve o elimina, o None (y se dice) si
    ya no está o es de las que no se tocan (ver folders.is_protected)."""
    path = await existing(event, file_id)
    if path is None or not folders.is_protected(path):
        return path
    await safe_edit(event, get_text("item_protected"), buttons=[leave_row(trail.back(event, path))],
                    parse_mode=PARSE_MODE)
    return None


def item_info(path):
    """Lo que un listado necesita saber de un elemento."""
    is_directory = os.path.isdir(path)
    return {
        "name": os.path.basename(path),
        "path": path,
        "type": "folder" if is_directory else "file",
        "size": fileops.tree_size(path) if is_directory else os.path.getsize(path),
    }


def scan_directory(directory):
    """Lo visible que hay en una carpeta (ver item_info).

    Es bloqueante, y no poco: el tamaño de cada carpeta sale de recorrerla
    entera, y en una biblioteca grande o en un volumen de red son segundos en
    los que el bot no atendía nada más. Llamarla con asyncio.to_thread.
    """
    infos = []
    names = os.listdir(directory)
    # Solo cuántos: con miles de ficheros, la lista entera era una línea de
    # cientos de KB en cada listado y en cada vuelta a /manage
    debug(f"[FILE_MANAGE] Directory {directory} contains {len(names)} items")
    for name in names:
        # Las miniaturas del bot se generan en TEMP_DIR, nunca aquí: saltarse
        # también lo que llevara "_thumb.jpg" solo escondía ficheros del usuario
        if name.startswith("."):
            continue
        try:
            infos.append(item_info(os.path.join(directory, name)))
        except OSError as e:
            warning(f"[FILE_MANAGE] Error processing {name}: {e}")
    return infos


async def handle_retired_button(event):
    """Los botones de /list y de las categorías de /manage, que ya no existen.

    /manage es ahora un explorador de carpetas y /list abre lo mismo: los
    mensajes de antes que sigan abiertos en un chat avisan de que han caducado,
    en vez de quedarse con el reloj sin hacer nada.
    """
    if await check_admin_and_warn(event):
        return
    await safe_answer(event, get_text("picker_expired"), alert=True)


# ---------------------------------------------------------------------------
# La ficha
# ---------------------------------------------------------------------------

# Lo que se enseña de un elemento. `suggested` es el nombre que se le sugiere,
# `subtitles` cuántos subtítulos se renombrarían con él, y `renames` si dentro
# de una carpeta hay más cosas con sugerencia
Card = namedtuple("Card", "is_directory size folders files suggested subtitles renames protected")


def read_card(path):
    """Los datos de la ficha de un elemento (ver Card). Bloqueante."""
    protected = folders.is_protected(path)
    if not os.path.isdir(path):
        suggested = fileops.suggest_for(path)
        subtitles = len(fileops.subtitle_renames(path, suggested)) if suggested else 0
        return Card(False, os.path.getsize(path), 0, 0, suggested, subtitles, False, protected)
    in_folders, files = fileops.count_items(path)
    if protected:
        return Card(True, fileops.tree_size(path), in_folders, files, None, 0, False, True)
    return Card(True, fileops.tree_size(path), in_folders, files, fileops.suggest_for(path), 0,
                fileops.anything_to_rename(path), False)


async def handle_file_action(event):
    """Abre la ficha de un elemento de un listado."""
    if await check_admin_and_warn(event):
        return
    await safe_answer(event)
    await show_file_actions(event, event.pattern_match.group(1).decode())


async def show_file_actions(event, file_id):
    """Pinta en el mensaje del botón la ficha de un elemento de /manage."""
    path = await existing(event, file_id)
    if path is None:
        return
    try:
        card = await asyncio.to_thread(read_card, path)
    except OSError as e:
        # Un enlace roto, o borrado justo ahora
        warning(f"[FILE_MANAGE] Cannot read {path}: {e}")
        await show_gone(event, path)
        return
    offer_button(event, f"rs:{file_id}")
    buttons = _card_buttons(file_id, path, card) + [leave_row(trail.back(event, path))]
    await safe_edit(event, _card_text(path, card), buttons=buttons, parse_mode=PARSE_MODE)


def _card_text(path, card):
    name = os.path.basename(path)
    rows = [(get_text("item_size"), format_file_size(card.size))]
    if card.is_directory:
        rows.append((get_text("item_contents"), get_text("item_contents_figures", card.folders, card.files)))
    rows.append((get_text("item_folder"), rich_text.copyable(os.path.dirname(path))))
    lines = [f"<h3>{item_icon(name, card.is_directory)} {rich_text.literal(name)}</h3>", rich_text.table(rows)]
    if card.suggested:
        lines += ["", get_text("rename_suggestion", card.suggested)]
        if card.subtitles:
            lines.append(get_text("rename_subtitles_too", card.subtitles))
    if card.protected:
        lines += ["", get_text("item_protected")]
    return "\n".join(lines)


def _card_buttons(file_id, path, card):
    def button(key, data, style=None):
        return Button.inline(get_text(key), data=f"{data}:{file_id}", style=style)

    rows = []
    if not card.protected:
        if card.renames:
            rows.append([button("manage_button_rename_all", "fm:ra", SUGGESTED)])
        elif card.suggested:
            rows.append([button("button_use_suggestion", "fm:rs", SUGGESTED)])
        rows.append([button("manage_button_rename", "rename"), button("manage_button_move", "fm:mv")])
    if not card.is_directory:
        # Solo si cabe en Telegram, menos de 2000 MiB
        if card.size < MAX_TELEGRAM_FILE_SIZE:
            rows.append([button("manage_button_download", "download")])
        if is_compressed_file(path):
            rows.append([button("manage_button_extract", "extract")])
    if not card.protected:
        rows.append([button("manage_button_delete", "delete", DELETE)])
    return rows


async def handle_close(event):
    """Cierra el mensaje del botón."""
    if await check_admin_and_warn(event):
        return
    await safe_answer(event)
    trail.forget(event)
    await remove_message(event)


# ---------------------------------------------------------------------------
# Renombrar escribiendo el nombre
# ---------------------------------------------------------------------------

# Lo que se espera el nombre nuevo después de pulsar Renombrar: pasado ese
# tiempo, un texto suelto ya no se toma por la respuesta a uno olvidado. Una
# respuesta que cita el mensaje de Renombrar vale siempre (ver _rename_requests)
RENAME_TIMEOUT = 15 * 60


def _rename_requests(event):
    """Las peticiones de renombrado a las que puede contestar `event`.

    Solo las de su chat, y un texto suelto solo las que no han caducado: si
    no, un "hola" horas después, o en un grupo, renombraba el fichero. Citar
    el mensaje de Renombrar no deja dudas, y vale aunque haya pasado el
    tiempo: el mensaje sigue pidiendo que se le responda, y la respuesta se
    perdía sin decir nada. Fuera del privado solo vale esa cita, porque allí
    el admin también habla de otras cosas.
    """
    now = time.monotonic()
    quoted = event.reply_to_msg_id
    requests = [data for data in pending_renames.get(event.sender_id, [])
                if data["chat_id"] == event.chat_id
                and (now - data["created"] < RENAME_TIMEOUT or (quoted and data["message_id"] == quoted))]
    if requests and not event.is_private:
        requests = [data for data in requests if quoted and data["message_id"] == quoted]
    return requests


def is_rename_answer(event):
    """Si un mensaje es la respuesta a un renombrado pendiente."""
    if not _rename_requests(event):
        return False
    text = event.raw_text or ""
    # Ni comandos, ni ficheros (llegan sin texto o con su pie), ni enlaces:
    # los atienden sus handlers, y tomarlos por un nombre gastaba la petición
    # y borraba el mensaje del usuario
    if not text.strip() or '://' in text or (text.startswith('/') and not inputs.is_cancel(text)):
        return False
    # Un texto con vista previa de enlace también trae media ("Serie.tv" es un
    # dominio), pero es texto: descartarlo dejaba el renombrado sin respuesta
    media = getattr(event, "media", None)
    if media and not isinstance(media, MessageMediaWebPage):
        return False
    return True


def _forget_request(user_id, file_id):
    """Deja de esperar el nombre nuevo de `file_id`: ya ha llegado, o se vuelve
    a pedir en otro mensaje."""
    waiting = [data for data in pending_renames.pop(user_id, []) if data["file_id"] != file_id]
    if waiting:
        pending_renames[user_id] = waiting


async def handle_rename_file(event):
    """Pide el nombre nuevo de un elemento."""
    if await check_admin_and_warn(event):
        return
    await safe_answer(event)
    stats.count("btn_manage_rename")
    file_id = event.pattern_match.group(1).decode()
    if await actionable(event, file_id) is None:
        return
    # Un texto que se esperaba para otra cosa (una ruta, una plantilla) ya no
    # se espera: la respuesta es para este renombrado
    inputs.forget(event.sender_id)
    await _ask_name(event, event.sender_id, file_id)


async def _ask_name(event, user_id, file_id, problem=None):
    """Pide el nombre en el mensaje de `event`; con `problem`, por qué no valió el anterior."""
    path = await existing(event, file_id)
    if path is None:
        return
    asked = get_text("rename_ask_folder" if os.path.isdir(path) else "rename_ask_file", os.path.basename(path))
    text = "\n\n".join(filter(None, (asked, problem, inputs.hint(event))))
    await safe_edit(event, text, buttons=[[Button.inline(get_text("button_cancel"), data=f"fileact:{file_id}")]],
                    parse_mode=PARSE_MODE)
    # Después de pintarlo: al repintar un mensaje se olvida lo que esperaba.
    # Una lista, para permitir varios renombrados a la vez (pulsar dos veces
    # Renombrar en el mismo elemento no lo pide dos veces)
    _forget_request(user_id, file_id)
    pending_renames.setdefault(user_id, []).append({
        "file_id": file_id,
        # El botón, para repintar su mensaje con el resultado
        "message": event,
        # En un CallbackQuery, .id es el de la consulta: el del mensaje con
        # el botón (al que contesta el usuario) es .message_id
        "message_id": getattr(event, "message_id", None),
        # La respuesta solo vale en este chat, y la que no lo cita solo
        # durante RENAME_TIMEOUT
        "chat_id": event.chat_id,
        "created": time.monotonic(),
    })


def _name_problem(path, name):
    """Por qué no vale un nombre escrito para `path`, o None si vale."""
    # Con un punto al principio se renombraba bien, pero los listados se
    # saltan los ocultos y el fichero desaparecía del bot. Un salto de línea
    # (el nombre pegado en dos líneas) se quedaba dentro del nombre. Y con una
    # marca bidi, "Factura<U+202E>fdp.exe" se veía como "Facturaexe.pdf": se
    # rechazan los mismos invisibles que sanitize_filename quita de lo que llega
    if not name or "/" in name or "\\" in name or name.startswith(".") or has_invisible_chars(name):
        return get_text("rename_invalid_chars")
    # El sistema de ficheros limita el nombre en bytes, y su error repetía las
    # dos rutas: con un texto largo pegado por error, el aviso pasaba del
    # límite de Telegram y no llegaba
    if len(name.encode("utf-8")) > MAX_FILENAME_BYTES:
        return get_text("rename_too_long")
    if fileops.name_taken(os.path.join(os.path.dirname(path), name), path):
        return get_text("rename_already_exists", name)
    return None


async def rename_to(path, new_name):
    """Renombra un elemento y devuelve (lo que hay que decir, si se ha hecho)."""
    is_directory = os.path.isdir(path)
    try:
        # Si es un vídeo, sus subtítulos van con él: con otro nombre, el
        # reproductor ya no los emparejaba
        new_path, subtitles = await asyncio.to_thread(fileops.rename_item, path, new_name)
    except FileExistsError:
        return get_text("rename_already_exists", new_name), False
    except OSError as e:
        error(f"[FILE_RENAME] Error renaming {path}: {e}")
        # Sin las rutas que lleva el error del sistema: con un nombre largo el
        # aviso pasaba del límite de Telegram
        return get_text("rename_error", md_code(e.strerror or e)), False
    # Los botones que apuntaban a la ruta vieja, a la nueva
    repoint(path, new_path)
    debug(f"[FILE_RENAME] Renamed: {path} -> {new_path}")
    text = get_text("rename_done_folder" if is_directory else "rename_done_file", rich_text.literal(new_name))
    if subtitles:
        text += f"\n{get_text('rename_done_subtitles', subtitles)}"
    return text, True


async def handle_rename_input(event):
    """El nombre escrito: se renombra, y el resultado va en el mensaje que lo pedía."""
    if not is_admin(event.sender_id):
        return
    waiting = _rename_requests(event)
    if not waiting:
        return
    # El del mensaje al que se contesta. Si no cita ninguno, el último que se
    # pidió, que es el que el usuario tiene delante: con el primero, un
    # Renombrar olvidado en otro mensaje se llevaba el nombre y renombraba otro
    # fichero
    quoted = event.reply_to_msg_id
    request = next((data for data in waiting if quoted and data["message_id"] == quoted), waiting[-1])
    file_id, message = request["file_id"], request["message"]
    _forget_request(event.sender_id, file_id)
    name = event.raw_text.strip()
    try:
        await event.delete()
    except Exception:
        pass  # Si no se puede borrar, continuar de todos modos

    if inputs.is_cancel(name):
        await show_file_actions(message, file_id)
        return
    path = await actionable(message, file_id)
    if path is None:
        return
    problem = await asyncio.to_thread(_name_problem, path, name)
    if problem:
        # Se dice por qué en el mismo aviso y se sigue esperando otro, sin
        # tener que volver a pulsar Renombrar
        await _ask_name(message, event.sender_id, file_id, problem)
        return
    text, _ = await rename_to(path, name)
    await safe_edit(message, text, buttons=[leave_row(f"fileact:{file_id}")], parse_mode=PARSE_MODE)


# ---------------------------------------------------------------------------
# Eliminar
# ---------------------------------------------------------------------------

async def handle_delete_file(event):
    """Pide confirmación para eliminar un elemento."""
    if await check_admin_and_warn(event):
        return
    await safe_answer(event)
    file_id = event.pattern_match.group(1).decode()
    path = await actionable(event, file_id)
    if path is None:
        return
    offer_button(event, f"delete:{file_id}")
    is_directory = os.path.isdir(path)
    # Lo que se va a perder: una carpeta, con todo lo que lleva
    size = await asyncio.to_thread(fileops.tree_size, path)
    lines = [get_text("delete_title_folder" if is_directory else "delete_title_file"), item_label(path),
             get_text("listing_size", format_file_size(size)), "",
             get_text("delete_warning_folder" if is_directory else "delete_warning_file")]
    await safe_edit(event, "\n".join(lines), buttons=[
        [Button.inline(get_text("button_yes_delete"), data=f"confirmdelete:{file_id}", style=DELETE)],
        leave_row(f"fileact:{file_id}"),
    ], parse_mode=PARSE_MODE)


async def handle_confirm_delete(event):
    """Elimina el elemento confirmado."""
    if await check_admin_and_warn(event):
        return
    await safe_answer(event)
    file_id = event.pattern_match.group(1).decode()
    if not press_button(event, f"delete:{file_id}"):
        debug(f"[FILE_DELETE] {file_id} already deleted, ignoring repeated click")
        return
    path = await actionable(event, file_id)
    if path is None:
        return
    stats.count("btn_manage_delete")
    # El id deja de valer antes de borrar, que va en otro hilo: los botones de
    # otros mensajes ya no apuntan a algo a medio borrar
    pending_file_actions.pop(file_id, None)
    try:
        await asyncio.to_thread(fileops.delete_item, path)
    except OSError as e:
        # No se ha borrado: el botón vuelve a valer para reintentarlo
        pending_file_actions[file_id] = path
        offer_button(event, f"delete:{file_id}")
        error(f"[FILE_DELETE] Error deleting {path}: {e}")
        # El error lleva la ruta: como código, para que un "__" del nombre no
        # se tome por cursiva
        await safe_edit(event, get_text("delete_error", md_code(e)), buttons=[leave_row(f"fileact:{file_id}")],
                        parse_mode=PARSE_MODE)
        return
    debug(f"[FILE_DELETE] Deleted by user: {path}")
    await safe_edit(event, get_text("deleted", item_name(path)), buttons=[leave_row(trail.back(event, path))],
                    parse_mode=PARSE_MODE)


# ---------------------------------------------------------------------------
# Enviar a Telegram
# ---------------------------------------------------------------------------

# Ficheros que se están enviando desde /manage: {(chat, ruta real), ...}
sending_files = set()


async def handle_download_file(event):
    """Descarga un archivo del servidor y lo envía a Telegram"""
    if await check_admin_and_warn(event):
        return

    await safe_answer(event)
    stats.count("btn_manage_download")
    file_id = event.pattern_match.group(1).decode()

    file_path = await existing(event, file_id)
    if file_path is None:
        return

    filename = display_name(os.path.basename(file_path))
    file_size_bytes = os.path.getsize(file_path)

    # Verificar tamaño
    if file_size_bytes >= MAX_TELEGRAM_FILE_SIZE:
        await safe_edit(event, get_text("error_file_too_large"), buttons=[leave_row(f"fileact:{file_id}")], parse_mode=PARSE_MODE)
        return

    # El botón Descargar sigue ahí durante la conversión y la subida, y otro
    # toque convertía y enviaba el fichero dos veces. Se reclama sin ningún
    # await entre mirarlo y apuntarlo, por la ruta real (un fichero puede tener
    # más de un id), y si ya se está enviando a este chat no se dice nada: su
    # progreso ya está a la vista
    sending_key = (event.chat_id, os.path.realpath(file_path))
    if sending_key in sending_files:
        debug(f"[SEND /manage] {filename} is already being sent to this chat, ignoring repeated click")
        return
    sending_files.add(sending_key)

    async def send():
        try:
            await _send_managed_file(event, file_path, filename)
        finally:
            sending_files.discard(sending_key)

    # Fuera del handler: con un corte de Telegram, Telethon lo cancela y la
    # conversión, que puede durar horas, moría con él
    await outlive_handler(send())


async def _send_managed_file(event, file_path, filename):
    """Envía a Telegram un fichero de /manage, con su progreso y su resultado."""
    # En un foro, todo va al tema de la ficha y no a General
    topic = await get_topic(event)
    # Crear un NUEVO mensaje para el progreso de envío (no editar el existente)
    # Esto permite que el usuario abra otros /manage sin borrar el progreso
    sending_msg = await safe_send_message(
        event.chat_id,
        get_text("sending", filename),
        parse_mode=PARSE_MODE,
        wait_for_result=True,
        reply_to=topic
    )

    # Si no se pudo crear el mensaje, usar el evento original
    if sending_msg is None:
        sending_msg = event

    try:
        debug(f"[SEND /manage] Preparing file send: {filename}")

        # Determinar si es video para agregar atributos
        file_ext = os.path.splitext(filename)[1].lower()
        is_video = file_ext in EXTENSIONS_VIDEO
        is_audio = file_ext in EXTENSIONS_AUDIO

        debug(f"[SEND /manage] File type: {'video' if is_video else 'audio' if is_audio else 'document'}")

        attributes = [DocumentAttributeFilename(file_name=filename)]
        thumb_path = None
        original_file_path = file_path  # Guardar ruta original
        original_filename = filename
        converted_file_path = None  # Para rastrear si se creó un archivo convertido
        sent_unconverted = False

        if is_video:
            debug("[SEND /manage] Starting video conversion...")
            # Convertir el video a formato compatible con Telegram antes de enviarlo
            converted_file_path = await convert_video_to_telegram_compatible(file_path, sending_msg)

            # Si la conversión fue cancelada (retorna None), salir
            if converted_file_path is None:
                debug("[SEND /manage] ❌ Conversion cancelled, aborting send")
                # El mensaje ya fue actualizado por el handler de cancelación
                # No necesitamos hacer nada más, solo salir
                return

            if converted_file_path != file_path:
                converted_file_path = original_if_converted_too_large(file_path, converted_file_path)
                sent_unconverted = converted_file_path == file_path

            # Si la conversión creó un archivo diferente, usarlo para enviar
            if converted_file_path != file_path:
                debug(f"[SEND /manage] Using converted file: {converted_file_path}")
                file_path = converted_file_path
                # Actualizar filename para que muestre .mp4 en lugar de la extensión original
                filename = os.path.splitext(filename)[0] + ".mp4"
                debug(f"[SEND /manage] Name updated to: {filename}")
                # Actualizar el atributo de nombre de archivo
                attributes = [DocumentAttributeFilename(file_name=filename)]
            else:
                debug("[SEND /manage] Video already compatible, using original")

            # Obtener metadatos del video
            debug("[SEND /manage] Getting video metadata...")
            duration, width, height = await get_video_metadata(file_path)
            if duration and width and height:
                debug(f"[SEND /manage] Metadata: {duration}s, {width}x{height}")
                from telethon.tl.types import DocumentAttributeVideo
                attributes.append(DocumentAttributeVideo(
                    duration=duration,
                    w=width,
                    h=height,
                    supports_streaming=True
                ))
            else:
                debug("[SEND /manage] ⚠️ Could not get video metadata")

            # Generar thumbnail
            debug("[SEND /manage] Generating thumbnail...")
            thumb_path = await generate_video_thumbnail(file_path)
            if thumb_path:
                debug(f"[SEND /manage] Thumbnail generated: {thumb_path}")
            else:
                debug("[SEND /manage] ⚠️ Could not generate thumbnail")

        elif is_audio:
            debug("[SEND /manage] Getting audio metadata...")
            # Obtener metadatos del audio
            duration, _, _ = await get_video_metadata(file_path)
            if duration:
                debug(f"[SEND /manage] Audio duration: {duration}s")
                from telethon.tl.types import DocumentAttributeAudio
                attributes.append(DocumentAttributeAudio(
                    duration=duration
                ))
            else:
                debug("[SEND /manage] ⚠️ Could not get audio duration")

        # Crear callback de progreso para el envío
        upload_progress = create_upload_progress_callback(sending_msg, filename)

        debug("[SEND /manage] Starting send to Telegram...")
        file_size = os.path.getsize(file_path)
        debug(f"[SEND /manage] File size: {file_size} bytes")

        # Antes de llegar aquí se mide el original, y si el convertido no cabe
        # se sube el original: solo pasa de aquí si el original ha cambiado
        # entretanto. Telegram lo rechazaba tras intentarlo por las dos vías
        too_large = file_size >= MAX_TELEGRAM_FILE_SIZE
        if too_large:
            warning(f"[SEND /manage] {filename} exceeds Telegram's upload limit ({file_size} bytes), not sending")
        else:
            # Enviar archivo con progreso
            # NO usar wait_for_result=True para no bloquear el event loop
            # Esto permite que el bot siga respondiendo a otros comandos mientras envía
            await _send_file_fast(
                event.chat_id,
                file_path,
                filename,
                attributes,
                thumb_path,
                is_video,
                upload_progress,
                reply_to=topic
            )

            debug("[SEND /manage] ✅ File sent successfully")

        # Limpiar thumbnail temporal
        if thumb_path and os.path.exists(thumb_path):
            try:
                debug(f"[SEND /manage] Deleting temporary thumbnail: {thumb_path}")
                os.remove(thumb_path)
            except Exception as e:
                warning(f"[SEND /manage] ⚠️ Error deleting thumbnail: {e}")

        # Limpiar archivo convertido temporal si se generó (diferente del original)
        if converted_file_path and converted_file_path != original_file_path and os.path.exists(converted_file_path):
            try:
                debug(f"[SEND /manage] Deleting temporary converted file: {converted_file_path}")
                os.remove(converted_file_path)
                debug("[SEND /manage] ✅ Temporary converted file deleted")
            except Exception as e:
                warning(f"[SEND /manage] ⚠️ Error deleting temporary converted file: {e}")

        # Eliminar mensaje de progreso
        if sending_msg and sending_msg != event:
            await safe_delete(sending_msg)

        # Mensaje con el resultado
        if too_large:
            msg = get_text("error_file_too_large_named", original_filename)
        elif sent_unconverted:
            msg = get_text("file_sent_unconverted", filename)
        else:
            msg = get_text("file_sent_success", filename)

        if sending_msg == event:
            # El progreso se pintó en la propia ficha (no se pudo mandar un
            # mensaje aparte): el resultado va ahí, con vuelta a su carpeta
            await safe_edit(event, msg, buttons=[leave_row(trail.back(event, original_file_path))], parse_mode=PARSE_MODE)
        elif too_large or sent_unconverted:
            # Un aviso que hay que leer, y que solo se cierra: la ficha sigue
            # abierta encima con sus botones, y otro «Volver» aquí dejaba la
            # misma pantalla dos veces
            await safe_send_message(event.chat_id, msg, parse_mode=PARSE_MODE, reply_to=topic,
                                    buttons=[[close()]])
        # Si ha ido bien no se dice nada más: el fichero que acaba de llegar
        # al chat ya es la confirmación, y la ficha sigue ahí para lo siguiente

    except Exception as e:
        error(f"[ENVÍO /manage] ❌ Error enviando archivo {file_path}: {e}")

        # Limpiar thumbnail temporal si se generó
        if thumb_path and os.path.exists(thumb_path):
            try:
                debug(f"[SEND /manage] Deleting thumbnail after error: {thumb_path}")
                os.remove(thumb_path)
            except Exception as cleanup_error:
                warning(f"[SEND /manage] ⚠️ Error deleting thumbnail after error: {cleanup_error}")

        # Limpiar archivo convertido temporal si se generó (diferente del original)
        if converted_file_path and converted_file_path != original_file_path and os.path.exists(converted_file_path):
            try:
                debug(f"[SEND /manage] Deleting converted file after error: {converted_file_path}")
                os.remove(converted_file_path)
                debug("[SEND /manage] ✅ Temporary converted file deleted after error")
            except Exception as cleanup_error:
                warning(f"[SEND /manage] ⚠️ Error deleting temporary converted file after error: {cleanup_error}")

        # Eliminar mensaje de progreso si existe
        if sending_msg and sending_msg != event:
            try:
                await safe_delete(sending_msg)
            except:
                pass

        # Mostrar error. Lleva la ruta: en un bloque de código, para que un
        # nombre como "[Factura](web.com).mp4" no se tome por un enlace
        if sending_msg == event:
            await safe_edit(event, get_text("error_sending_file", md_code(e)),
                            buttons=[leave_row(trail.back(event, original_file_path))], parse_mode=PARSE_MODE)
        else:
            await safe_send_message(event.chat_id, get_text("error_sending_file", md_code(e)), parse_mode=PARSE_MODE, reply_to=topic,
                                    buttons=[[close()]])


# ---------------------------------------------------------------------------
# Descomprimir
# ---------------------------------------------------------------------------

# Comprimidos con doble extensión: "copia.tar.gz" se extrae en "copia/"
DOUBLE_EXTENSIONS = ('.tar.gz', '.tar.bz2', '.tar.xz')


def extraction_folder_name(file_path):
    """Nombre de la carpeta en la que se extrae un comprimido."""
    filename = os.path.basename(file_path)
    # Las partes de un RAR (.partN.rar, .rNN) van a la carpeta del juego
    if rarfile.is_rarfile(file_path):
        return clean_rar_base_name(filename)
    lower = filename.lower()
    for extension in DOUBLE_EXTENSIONS:
        if lower.endswith(extension):
            return filename[:-len(extension)]
    return os.path.splitext(filename)[0]


async def handle_extract_file(event):
    """Descomprime un archivo comprimido"""
    if await check_admin_and_warn(event):
        return

    await safe_answer(event)
    stats.count("btn_manage_extract")
    file_id = event.pattern_match.group(1).decode()

    file_path = await existing(event, file_id)
    if file_path is None:
        return

    # Verificar que sea un archivo comprimido
    if not is_compressed_file(file_path):
        await safe_edit(event, get_text("error_not_compressed"), buttons=[leave_row(f"fileact:{file_id}")], parse_mode=PARSE_MODE)
        return

    # Verificar si es un ZIP split (no soportado). Con la ruta completa: con
    # el nombre suelto buscaba las partes en el directorio de trabajo
    if is_split_zip(file_path):
        await safe_edit(event, get_text("error_split_zip_not_supported"), buttons=[leave_row(f"fileact:{file_id}")], parse_mode=PARSE_MODE)
        return

    # Determinar la carpeta de extracción
    download_path = os.path.dirname(file_path)
    extracted_path = os.path.join(download_path, extraction_folder_name(file_path))

    # Verificar si la carpeta de destino ya existe
    if os.path.exists(extracted_path):
        # Con vuelta a la ficha: sin botones, el error se la comía y había
        # que empezar otra vez desde /manage
        await safe_edit(event, get_text("error_extraction_folder_exists", os.path.basename(extracted_path)),
                        buttons=[leave_row(f"fileact:{file_id}")], parse_mode=PARSE_MODE)
        return

    # O si ya va otra extracción camino de esa carpeta: una segunda pulsación
    # de Descomprimir, u otro comprimido que se extrae con el mismo nombre
    if extracted_path in extractions_in_progress:
        await safe_edit(event, get_text("error_extraction_in_progress", os.path.basename(extracted_path)),
                        buttons=[leave_row(f"fileact:{file_id}")], parse_mode=PARSE_MODE)
        return

    # Sin ningún await entre las comprobaciones y el registro: dos pulsaciones
    # seguidas no pueden pasar las dos
    extractions_in_progress.add(extracted_path)

    async def extract():
        try:
            with unfinished.writing_in(download_path):
                await _extract_and_report(event, file_id, file_path, extracted_path)
        finally:
            extractions_in_progress.discard(extracted_path)

    # Fuera del handler, como el envío: con un corte de Telegram, la
    # extracción seguía, pero nadie la acababa ni contaba cómo había ido
    await outlive_handler(extract())


def _extraction_work_path(extracted_path):
    """La carpeta oculta en la que se descomprime lo que acabará en `extracted_path`.

    Siempre la misma para un mismo destino: así, al repetir una extracción, se
    limpia lo que dejó la que se cortó. Lleva el id del bot y el sufijo, y con
    un nombre largo no cabía en los 255 bytes de un nombre: os.makedirs fallaba
    y la ficha se quedaba en «Descomprimiendo…». Entonces se recorta, y un trozo
    del hash del nombre entero evita que dos destinos que empiezan igual
    compartan carpeta, y que al empezar una extracción se borre la de la otra.
    """
    folder, name = os.path.split(extracted_path)
    work = partial_name(f"{name}{EXTRACTING_SUFFIX}")
    if len(os.fsencode(work)) > MAX_FILENAME_BYTES:
        raw = os.fsencode(name)
        tail = f".{hashlib.sha1(raw).hexdigest()[:8]}{EXTRACTING_SUFFIX}"
        room = MAX_FILENAME_BYTES - len(partial_name(tail).encode())
        # Sobre los bytes y sin dejar un carácter partido (ni lo que no sea
        # UTF-8, que en un nombre oculto no hace falta)
        work = partial_name(raw[:room].decode("utf-8", "ignore") + tail)
    return os.path.join(folder, work)


async def _extract_and_report(event, file_id, file_path, extracted_path):
    """Extrae `file_path` en `extracted_path` y cuenta el resultado en `event`."""
    filename = display_name(os.path.basename(file_path))
    # Con extract.after=DELETE el comprimido se borra al acabar, por su ruta:
    # si durante la extracción se renombra y otro fichero ocupa su nombre, se
    # borraría ese otro sin haberlo extraído
    archive_stat = os.stat(file_path)
    # Se extrae en una carpeta oculta junto a la de destino, y solo pasa a
    # llamarse como toca al acabar bien. Mientras dura, /list y /manage no la
    # muestran: no se puede borrar ni renombrar a medias
    work_path = _extraction_work_path(extracted_path)

    # Mostrar mensaje de progreso inicial. Si ya no se puede (la ficha se cerró
    # justo antes de pulsar), no se empieza: no quedaría dónde contar cómo acaba
    try:
        progress_msg = await safe_edit(event, get_text("decompressing_file", filename), parse_mode=PARSE_MODE, wait_for_result=True)
    except Exception as e:
        warning(f"[EXTRACT] Could not show the progress of {filename}, not extracting: {e}")
        return

    try:
        # Lo que dejara una extracción que no llegó a terminar (un reinicio a
        # mitad) es nuestro, y unrar no sobrescribe lo que encuentra
        shutil.rmtree(work_path, ignore_errors=True)
        os.makedirs(work_path)
        # Abierta hasta acabar, para saber entonces si sigue siendo esta: si alguien
        # la borra a mitad, lo que se extrae después la vuelve a crear sin lo de
        # antes. Mientras esté abierta, su inodo no se reutiliza
        work_fd = os.open(work_path, os.O_RDONLY)
    except OSError as e:
        # Sin carpeta en la que descomprimir (sin permisos, o una que no se
        # pudo borrar), se cuenta como un fallo: la excepción dejaba la ficha
        # en «Descomprimiendo…» para siempre
        warning(f"[EXTRACT] Could not create {work_path}, not extracting: {e}")
        shutil.rmtree(work_path, ignore_errors=True)
        await safe_edit(event, extraction_failed_text(False, filename),
                        buttons=[leave_row(f"fileact:{file_id}")], parse_mode=PARSE_MODE)
        return

    # Cerrada al grupo y a los demás mientras se extrae: unrar deja a cada
    # fichero los permisos que trae el RAR, también un setuid, y no se le
    # quitan hasta que termina. Al acabar bien vuelve a tener los de siempre
    work_mode = stat.S_IMODE(os.fstat(work_fd).st_mode)
    _set_folder_mode(work_fd, work_mode & ~0o077)

    debug(f"[EXTRACT] Starting extraction of {filename} to {extracted_path}")

    # Extraer archivo en un executor para no bloquear (archivos grandes pueden tardar mucho)
    loop = asyncio.get_running_loop()

    # Tarea para actualizar progreso cada 10 segundos
    extraction_done = asyncio.Event()

    async def update_progress():
        """Actualiza el mensaje cada 10 segundos para mostrar que sigue extrayendo"""
        elapsed = 0
        while not extraction_done.is_set():
            # Esperando al evento y no con sleep(10): con un sleep, el resultado
            # de una extracción de una décima tardaba 10 segundos en llegar
            try:
                await asyncio.wait_for(extraction_done.wait(), timeout=10)
            except asyncio.TimeoutError:
                pass
            if not extraction_done.is_set():
                elapsed += 10
                try:
                    await safe_edit(
                        progress_msg,
                        get_text('decompressing_file_progress', filename, elapsed),
                        parse_mode=PARSE_MODE
                    )
                    debug(f"[EXTRACT] Still extracting {filename} ({elapsed}s elapsed)")
                except Exception as e:
                    debug(f"[EXTRACT] Error updating progress message: {e}")

    # Iniciar tarea de progreso
    progress_task = asyncio.create_task(update_progress())

    try:
        # Ejecutar extracción en thread pool
        extract_result = await loop.run_in_executor(None, extract_file, file_path, work_path)
        debug(f"[EXTRACT] Extraction completed for {filename}, result: {extract_result}")
        # Incompleta: no se puede dar por buena ni, con "Borrar", llevarse el comprimido
        if extract_result == True and not _is_same_folder(work_path, work_fd):
            warning(f"[EXTRACT] {work_path} was removed while extracting: discarding the extraction")
            extract_result = False
        if extract_result == True:
            _set_folder_mode(work_fd, work_mode)
    finally:
        os.close(work_fd)
        # Detener tarea de progreso
        extraction_done.set()
        await progress_task

    failure = None
    if extract_result != True:
        # Lo que quedara de la extracción fallida está oculto: nadie lo borraría
        shutil.rmtree(work_path, ignore_errors=True)
        failure = extraction_failed_text(extract_result, filename)
    elif not _rename_extraction(work_path, extracted_path):
        failure = get_text("error_extraction_folder_exists", os.path.basename(extracted_path))
    if failure:
        # El comprimido sigue ahí: se puede volver a su ficha
        await safe_edit(event, failure, buttons=[leave_row(f"fileact:{file_id}")], parse_mode=PARSE_MODE)
        return
    debug(f"[EXTRACT] File {filename} - Extracted to {extracted_path}")

    text = extraction_done_text(filename, os.path.basename(extracted_path))
    buttons = [leave_row(trail.back(event, file_path))]
    # Con un "qué hacer después" fijo en /settings, se hace sin preguntar
    after = settings.extract_after()
    debug(f"[EXTRACT] extract after={after} for {filename}")
    if after == "DELETE":
        text += "\n\n" + await asyncio.to_thread(delete_compressed, file_path, archive_stat)
        pending_file_actions.pop(file_id, None)
    elif after == "KEEP":
        text += "\n\n" + kept_message(filename)
    else:
        offer_button(event, f"compressed:{file_id}")
        text += "\n\n" + get_text("extraction_ask_delete")
        buttons.insert(0, [
            Button.inline(get_text("extraction_delete_compressed"), data=f"delcompressed:{file_id}", style=DELETE),
            Button.inline(get_text("extraction_keep_compressed"), data=f"keepcompressed:{file_id}"),
        ])
    await safe_edit(event, text, buttons=buttons, parse_mode=PARSE_MODE)


# Los fallos de extract_file() que tienen su propia explicación
EXTRACTION_FAILURES = ("missing_parts", "corrupted", "password", "no_space")


def extraction_failed_text(result, filename):
    """Por qué no se ha descomprimido `filename` (`result` es lo que dio extract_file)."""
    kind = result if result in EXTRACTION_FAILURES else "error"
    return (f"{get_text(f'extraction_{kind}_title')}\n📄 {md_code(filename)}\n\n"
            f"{get_text(f'extraction_{kind}_desc')}")


def extraction_done_text(filename, folder):
    return "\n".join([get_text("extraction_success_title"), rich_text.table([
        (get_text("extraction_file"), md_code(filename)),
        (get_text("extraction_folder"), md_code(folder)),
    ])])


def _set_folder_mode(fd, mode):
    """Cambia los permisos de la carpeta abierta en `fd`, si el disco lo deja.

    En FAT y exFAT no hay permisos que cambiar (ni setuid del que protegerse),
    y según cómo estén montados chmod falla: se sigue sin cambiarlos.
    """
    try:
        os.fchmod(fd, mode)
    except OSError as e:
        debug(f"[EXTRACT] Could not set the permissions of the extraction folder to {mode:o}: {e}")


def _is_same_folder(path, fd):
    """True si `path` sigue siendo la carpeta abierta en `fd`."""
    try:
        return os.path.samestat(os.stat(path), os.fstat(fd))
    except OSError:
        return False


def _rename_extraction(work_path, extracted_path):
    """Da a la extracción terminada su nombre definitivo, si sigue libre.

    Si mientras tanto ha aparecido algo con ese nombre no se pisa ni se mezcla:
    lo extraído se descarta y el comprimido sigue ahí para repetirlo. Se mira
    antes porque os.rename sustituiría sin avisar una carpeta vacía.
    """
    if os.path.lexists(extracted_path):
        warning(f"[EXTRACT] {extracted_path} appeared while extracting: discarding the extraction")
    else:
        try:
            os.rename(work_path, extracted_path)
            return True
        except OSError as e:
            warning(f"[EXTRACT] Could not rename {work_path} to {extracted_path}: {e}")
    shutil.rmtree(work_path, ignore_errors=True)
    return False


def kept_message(filename):
    return f"{get_text('file_kept_title')}\n\n📄 {md_code(filename)}\n\n{get_text('file_kept_desc')}"


# Las partes de un RAR que se nombran al borrarlo. Con todas, un juego de 100
# volúmenes con nombres largos pasaba de los 4096 caracteres de Telegram: el
# aviso no llegaba y el mensaje se quedaba en «Descomprimiendo…» o con los
# botones de algo ya borrado. Diez, aun con el nombre más largo y la cabecera
# del éxito de la extracción delante, caben
MAX_LISTED_PARTS = 10


def delete_compressed(file_path, expected_stat=None):
    """Borra un comprimido (todas sus partes, si es un RAR multiparte) y
    devuelve el mensaje que lo cuenta.

    Con `expected_stat` (un os.stat del comprimido) solo se borra si en esa
    ruta sigue ese mismo fichero."""
    filename = display_name(os.path.basename(file_path))
    try:
        if expected_stat is not None and not os.path.samestat(os.stat(file_path), expected_stat):
            warning(f"[FILE_DELETE] {file_path} was replaced by another file, not deleting it")
            return f"{get_text('delete_error_title')}\n\n" + get_text('delete_error_replaced', filename)

        parts = _rar_volumes(file_path) if rarfile.is_rarfile(file_path) else [file_path]
        if len(parts) > 1:
            for part in parts:
                os.remove(part)
                debug(f"[FILE_DELETE] File {part} - Deleted")

            msg = f"{get_text('files_deleted_title')}\n\n"
            msg += get_text('files_deleted_count', len(parts))
            # Con sus nombres, para que se vea qué se ha llevado. Solo los
            # primeros (ver MAX_LISTED_PARTS)
            names = [f"📄 {md_code(os.path.basename(part))}" for part in parts[:MAX_LISTED_PARTS]]
            if len(parts) > MAX_LISTED_PARTS:
                names.append(get_text('files_deleted_more', len(parts) - MAX_LISTED_PARTS))
            msg += "\n\n" + "\n".join(names)
        else:
            os.remove(file_path)
            msg = f"{get_text('file_deleted_title')}\n\n"
            msg += f"📄 {md_code(filename)}"
            debug(f"[FILE_DELETE] File {file_path} - Deleted")
    except Exception as e:
        error(f"[FILE_DELETE] Error deleting compressed file {file_path}: {e}")
        msg = f"{get_text('delete_error_title')}\n\n"
        msg += get_text('delete_error_desc', md_code(e))
    return msg


def _rar_volumes(file_path):
    """Los volúmenes que hay en disco del RAR al que pertenece `file_path`.

    Son los que encadena el propio archivo, no los que se llamen parecido: con
    "serie.rar" y "serie.part1.rar" en la misma carpeta, borrar uno no se lleva
    el otro. Desde una parte que no es la primera, que rarfile no abre, se
    buscan por nombre, pero solo las del mismo esquema (base.partN.rar, o
    base.rar y base.rNN) y con la misma base: las mayúsculas solo dan igual en
    la extensión.
    """
    try:
        with rarfile.RarFile(file_path) as rar_ref:
            return [part for part in rar_ref.volumelist() if os.path.isfile(part)]
    except (rarfile.Error, OSError):
        pass

    dirname, filename = os.path.split(file_path)
    m = re.fullmatch(r"(.*)\.part\d+\.rar", filename, re.IGNORECASE)
    if m:
        same_set = re.compile(re.escape(m.group(1)) + r"\.(?i:part\d+\.rar)")
    else:
        m = re.fullmatch(r"(.*)\.(?:rar|r\d{2,})", filename, re.IGNORECASE)
        if not m:
            return [file_path]
        same_set = re.compile(re.escape(m.group(1)) + r"\.(?i:rar|r\d{2,})")
    return [os.path.join(dirname, f) for f in sorted(os.listdir(dirname))
            if same_set.fullmatch(f) and os.path.isfile(os.path.join(dirname, f))]


async def handle_compressed_file_action(event):
    """Elimina o conserva el comprimido después de extraerlo."""
    if await check_admin_and_warn(event):
        return
    await safe_answer(event)
    action = event.pattern_match.group(1).decode()
    file_id = event.pattern_match.group(2).decode()
    if not press_button(event, f"compressed:{file_id}"):
        return
    path = await existing(event, file_id)
    if path is None:
        return
    if action == "delcompressed":
        text = await asyncio.to_thread(delete_compressed, path)
        pending_file_actions.pop(file_id, None)
    else:  # keepcompressed
        text = kept_message(os.path.basename(path))
    await safe_edit(event, text, buttons=[leave_row(trail.back(event, path))], parse_mode=PARSE_MODE)
