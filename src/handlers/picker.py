"""El selector de carpeta: elegir a dónde va algo.

Lo usan mover un elemento, mover todos los de un listado, elegir la carpeta de
un tipo en /settings, añadir una favorita y elegir dónde se guarda una descarga
recién llegada. Cada uno abre un selector con su propósito (`open_picker`) y
registra qué hacer cuando se elige una carpeta o se vuelve atrás (`register`).

Se busca como en /manage: una tabla con las carpetas, que se abren tocando su
nombre, y «..» para ir a la de encima. Se empieza por los volúmenes montados,
con las favoritas (⭐) delante, o dentro del único que haya, y la que se está
viendo se elige con su botón. Las que propone el bot (✨, las de la serie) son
botones aparte, que las eligen sin más pasos. También se puede crear una
carpeta o escribir la ruta. Solo se llega a carpetas que valen como destino
(ver `folders`): lo que no está dentro de un volumen ni se ofrece ni se acepta
escrito a mano.

Los botones llevan `pk:<id>:<operación>`; la ruta nunca viaja en el botón. Los
que dependen de lo que se está viendo llevan también a qué pantalla pertenecen:
en un doble toque, el segundo llega cuando ya se ve otra carpeta, y habría
elegido o abierto lo que ahora hay en ese sitio.
"""

import asyncio
import os
import zlib

from telethon import Button, events

import folders
from basic import md_code
from handlers import inputs, pages
from logger import debug
from state import claim, pickers, short_id, was_claimed
from translations import PARSE_MODE, get_text
from utils.buttons import ON, SUGGESTED, close, folder_row, leave_row, opened_row, parent_name, shorten_path
from utils.telegram_helpers import check_admin_and_warn, remove_message, safe_answer, safe_edit, safe_send_message

# Carpetas por pantalla
PAGE_SIZE = 10

# Qué hacer al elegir y al volver atrás en cada propósito: {propósito: (elegir, volver)}
_purposes = {}


def init(bot):
    bot.on(events.CallbackQuery(pattern=b"pk:(.+)"))(handle_picker)
    inputs.register("picker_new", handle_written_folder, _writing_cancelled)
    pages.register("pk", _open_page)


def register(purpose, on_choose, on_leave):
    """`on_choose(event, selector, ruta)` y `on_leave(event, selector)`."""
    _purposes[purpose] = (on_choose, on_leave)


def open_picker(purpose, title, payload=None, suggested=(), hint=None, exclude=(), excluded_note=None, hidden=(),
                leave=None):
    """Abre un selector y devuelve su id.

    `title` es lo que se pregunta; `suggested`, las carpetas que propone el bot
    (las de la serie), y `hint`, lo que se dice de ellas; `exclude`, las que se
    pueden abrir pero no elegir (donde ya está lo que se mueve), y
    `excluded_note`, por qué; `hidden`, las que no se enseñan (lo que se mueve,
    que no cabe dentro de sí mismo); y `leave`, el texto del botón para no
    elegir ninguna, si no son «Volver» y «Cerrar».
    """
    picker_id = short_id("p")
    pickers[picker_id] = {
        "purpose": purpose,
        "title": title,
        "payload": payload or {},
        "suggested": [path for path in suggested if path not in {*exclude, *hidden}],
        "hint": hint,
        "exclude": set(exclude),
        "excluded_note": excluded_note or get_text("picker_already_here"),
        "hidden": set(hidden),
        "leave": leave,
        # La carpeta abierta (None: en la lista por la que se empieza), y la
        # página por la que se dejó cada una
        "current": None,
        "pages": {},
        # Lo que se ve ahora, y cómo se reconoce en los botones
        "entries": [],
        "screen": "",
    }
    return picker_id


def build(picker_id):
    """El texto y los botones de la pantalla en la que está el selector. Lee el disco."""
    picker = pickers[picker_id]
    starts = folders.destinations()
    if picker["current"] is None and len(starts) == 1:
        # Una lista de una sola carpeta sería un paso de más
        picker["current"] = starts[0]
    current = picker["current"]
    at_start = current is None or starts == [current]
    entries, lines = _start_list(starts) if current is None else _opened(picker, current)
    listing = _listing_rows(picker_id, picker, entries)

    paragraphs = [picker["title"], "\n".join(lines)]
    buttons = []
    if at_start and picker["suggested"]:
        if picker["hint"]:
            paragraphs.insert(1, picker["hint"])
        buttons += [[Button.inline(_suggestion_label(path), data=f"pk:{picker_id}:c:{index}", style=SUGGESTED)]
                    for index, path in enumerate(picker["suggested"])]
    if not at_start:
        parent = folders.parent_of(current)
        name = os.path.basename(parent) if parent else get_text("picker_all_folders")
        buttons.append(opened_row("📁", parent_name(name), "", f"pk:{picker_id}:u:{picker['screen']}"))
    buttons += listing
    if current is not None and current not in picker["exclude"]:
        buttons.append([Button.inline(get_text("button_picker_here"), data=f"pk:{picker_id}:ok:{picker['screen']}",
                                      style=ON)])
    write = Button.inline(get_text("button_picker_write"), data=f"pk:{picker_id}:w")
    new = Button.inline(get_text("button_picker_new"), data=f"pk:{picker_id}:n")
    buttons.append([write] if current is None else [new, write])
    leave = f"pk:{picker_id}:x"
    buttons.append([Button.inline(picker["leave"], data=leave)] if picker["leave"] else leave_row(leave))
    return "\n\n".join(paragraphs), buttons


def _start_list(starts):
    """Por dónde se empieza: las carpetas, [(icono, nombre, ruta)], y lo que se dice."""
    favorites = folders.favorites()
    return ([("⭐" if path in favorites else "📂", shorten_path(path), path) for path in starts],
            [get_text("picker_enter")])


def _opened(picker, current):
    """Lo mismo, de la carpeta abierta."""
    entries = [("📁", os.path.basename(path), path) for path in folders.subfolders(current)
               if path not in picker["hidden"]]
    return entries, [get_text("picker_current", md_code(current)), *_notes(picker, current, entries)]


def _listing_rows(picker_id, picker, entries):
    """Las filas de la página que toca. Apunta lo que se ve, para los botones."""
    current = picker["current"]
    shown, page, count = pages.page_of(entries, picker["pages"].get(current, 0), PAGE_SIZE)
    picker["pages"][current] = page
    picker["entries"] = [path for _, _, path in shown]
    # Sale de lo que se ve: la misma pantalla repintada sigue siendo la misma
    picker["screen"] = f"{zlib.crc32(repr((current, picker['entries'])).encode()):x}"
    rows = [folder_row(icon, name, folders.count_items(path), f"pk:{picker_id}:o:{picker['screen']}:{index}")
            for index, (icon, name, path) in enumerate(shown)]
    return rows + ([pages.page_row(page, count, f"pk:{picker_id}:g")] if count > 1 else [])


def _notes(picker, current, entries):
    """Lo que hay que saber de la carpeta abierta."""
    if current in picker["exclude"]:
        yield picker["excluded_note"]
    if not os.path.isdir(current):
        yield get_text("picker_will_create")
    elif not entries:
        yield get_text("picker_no_subfolders")


def _suggestion_label(path):
    label = f"✨ {shorten_path(path)}"
    # La de la temporada siguiente de una serie puede no existir aún
    return label if os.path.isdir(path) else get_text("picker_new_folder", label)


async def show(event, picker_id):
    """Pinta el selector en el mensaje del botón."""
    text, buttons = await asyncio.to_thread(build, picker_id)
    await safe_edit(event, text, buttons=buttons, parse_mode=PARSE_MODE)


async def send(chat_id, picker_id, topic=None):
    """Manda el selector en un mensaje nuevo."""
    text, buttons = await asyncio.to_thread(build, picker_id)
    await safe_send_message(chat_id, text, buttons=buttons, parse_mode=PARSE_MODE, reply_to=topic)


async def handle_picker(event):
    if await check_admin_and_warn(event):
        return
    picker_id, _, rest = event.pattern_match.group(1).decode(errors="replace").partition(":")
    await _handle(event, picker_id, rest)


async def _open_page(event, rest):
    """La página escrita a mano (ver pages.py)."""
    picker_id, _, operation = rest.partition(":")
    await _handle(event, picker_id, operation)


async def _handle(event, picker_id, rest):
    picker = pickers.get(picker_id)
    operation, *arguments = rest.split(":")
    if picker is None:
        # Ya se ha elegido (el segundo toque de un doble toque no dice nada), o
        # es de antes de reiniciar el bot
        if was_claimed(pickers, picker_id):
            await safe_answer(event)
        else:
            await safe_answer(event, get_text("picker_expired"), alert=True)
        return

    if operation == "x":
        await safe_answer(event)
        claim(pickers, picker_id)
        await _purposes[picker["purpose"]][1](event, picker)
        return

    chosen = _chosen(picker, operation, arguments)
    if chosen:
        await _choose(event, picker_id, picker, chosen)
        return

    await safe_answer(event)
    if operation in ("n", "w"):
        await _ask_folder(event, picker_id, picker, new=operation == "n" and picker["current"] is not None)
        return
    if operation == "g":
        picker["pages"][picker["current"]] = _number(arguments) or 0
    elif operation == "u" and _is_shown(picker, arguments) and picker["current"]:
        picker["current"] = folders.parent_of(picker["current"])
    elif operation == "o" and _is_shown(picker, arguments):
        target = _pointed(picker["entries"], arguments[1:])
        # Pueden haberla cambiado por un enlace que sale del volumen
        if target and folders.is_allowed(target):
            picker["current"] = target
    # También si el botón es de otra pantalla: se enseña en cuál se está
    await show(event, picker_id)


def _is_shown(picker, arguments):
    """Si un botón es de la pantalla que se está viendo, y no de una anterior."""
    return arguments[:1] == [picker["screen"]]


def _chosen(picker, operation, arguments):
    """La carpeta que elige un botón, o None si no elige ninguna."""
    if operation == "c":
        return _pointed(picker["suggested"], arguments)
    if operation == "ok" and _is_shown(picker, arguments) and picker["current"] not in picker["exclude"]:
        return picker["current"]
    return None


def _number(arguments):
    """El número que lleva un botón, o None."""
    return int(arguments[0]) if arguments and arguments[0].isdecimal() else None


def _pointed(paths, arguments):
    """La ruta que señala un botón por su posición, o None."""
    index = _number(arguments)
    return paths[index] if index is not None and index < len(paths) else None


async def _choose(event, picker_id, picker, path):
    # Se reclama sin ningún await por medio: un doble toque no elige dos veces
    claim(pickers, picker_id)
    try:
        # Se vuelve a mirar al elegir: entretanto pueden haberla borrado, o
        # cambiado por un enlace que sale del volumen
        chosen = await asyncio.to_thread(folders.check, path, True)
    except folders.FolderError as e:
        # Se puede elegir otra
        pickers[picker_id] = picker
        await safe_answer(event, get_text(f"folder_error_{e.code}"), alert=True)
        return
    await safe_answer(event)
    debug(f"[PICKER] {picker['purpose']}: chosen {chosen}")
    await _purposes[picker["purpose"]][0](event, picker, chosen)


# ---------------------------------------------------------------------------
# Escribir la carpeta
# ---------------------------------------------------------------------------

async def _ask_folder(event, picker_id, picker, new, problem=None):
    """Pide el nombre de una carpeta nueva dentro de la abierta, o una ruta."""
    asked = get_text("picker_write_name", picker["current"]) if new else get_text("picker_write_path")
    text = "\n\n".join(filter(None, (picker["title"], asked, problem, inputs.hint(event))))
    await safe_edit(event, text, buttons=[[Button.inline(get_text("button_cancel"), data=f"pk:{picker_id}:s")]],
                    parse_mode=PARSE_MODE)
    inputs.ask(event, "picker_new", picker_id=picker_id, new=new)


async def handle_written_folder(event, text, pending, topic):
    """La ruta escrita se elige; el nombre de una carpeta nueva la crea, y se entra."""
    picker_id, new, message = pending["data"]["picker_id"], pending["data"]["new"], pending["message"]
    picker = pickers.get(picker_id)
    if picker is None:
        await safe_edit(message, get_text("picker_expired"), buttons=[[close()]], parse_mode=PARSE_MODE)
        return
    try:
        folder = await asyncio.to_thread(folders.check, os.path.join(picker["current"], text) if new else text, True)
    except folders.FolderError as e:
        # Se sigue esperando: lo normal es corregirla y volver a mandarla
        await _ask_folder(message, picker_id, picker, new, get_text(f"folder_error_{e.code}"))
        return
    if not new and folder not in picker["exclude"]:
        claim(pickers, picker_id)
        debug(f"[PICKER] {picker['purpose']}: written {folder}")
        await _purposes[picker["purpose"]][0](message, picker, folder)
        return
    picker["current"] = folder
    await show(message, picker_id)


async def _writing_cancelled(message, data):
    if data["picker_id"] in pickers:
        await show(message, data["picker_id"])


async def close_message(event, picker):
    """Un no elegir ninguna que solo quita el mensaje."""
    await remove_message(event)
