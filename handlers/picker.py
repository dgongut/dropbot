"""El selector de carpeta: elegir a dónde va algo.

Lo usan mover un elemento, mover todos los de un listado, elegir la carpeta de
un tipo en /settings, añadir una favorita y elegir dónde se guarda una descarga
recién llegada. Cada uno abre un selector con su propósito (`open_picker`) y
registra qué hacer cuando se elige una carpeta o se vuelve atrás (`register`).

Primero salen las carpetas conocidas: las de la serie si las hay (✨), las
favoritas (⭐) y las de descarga (📂). Tocar una la elige, sin más pasos. Para
las demás se puede escribir la ruta o ir buscándola por las subcarpetas, donde
tocar una entra en ella y también se puede crear otra. Solo se llega a carpetas
que valen como destino (ver `folders`): lo que no está dentro de un volumen ni
se ofrece ni se acepta escrito a mano.

Los botones llevan `pk:<id>:<operación>`; la ruta nunca viaja en el botón. Los
que señalan una carpeta por su posición llevan también a qué pantalla
pertenecen: en un doble toque, el segundo llega cuando ya se ve otra lista, y
habría elegido lo que ahora hay en ese sitio.
"""

import asyncio
import os

from telethon import Button, events

import folders
from basic import md_code
from handlers import inputs, pages
from logger import debug
from state import claim, pickers, short_id, was_claimed
from translations import PARSE_MODE, get_text
from utils.buttons import ON, SUGGESTED, back, close, leave_row, parent_name, shorten, shorten_path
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


def open_picker(purpose, title, payload=None, suggested=(), exclude=None, hidden=(), leave=None):
    """Abre un selector y devuelve su id.

    `title` es lo que se pregunta; `suggested`, las carpetas que van las
    primeras (las de la serie); `exclude`, la carpeta donde ya está lo que se
    mueve, que no se puede elegir; `hidden`, otras que no se ofrecen; y `leave`,
    el texto del botón para no elegir ninguna, si no es «Volver».
    """
    picker_id = short_id("p")
    pickers[picker_id] = {
        "purpose": purpose,
        "title": title,
        "payload": payload or {},
        "suggested": list(suggested),
        "exclude": exclude,
        "hidden": {*hidden, exclude},
        "leave": leave,
        # Buscando por las subcarpetas, y en cuál se está (None: en la lista de
        # las conocidas)
        "browsing": False,
        "current": None,
        "page": 0,
        # Lo que se ve ahora, y cuántas veces ha cambiado
        "entries": [],
        "screen": 0,
    }
    return picker_id


def _known(picker):
    """Las carpetas de la primera pantalla: [(ruta, icono)]."""
    favorites = folders.favorites()
    icons = {path: "✨" for path in picker["suggested"]}
    for path in folders.known():
        icons.setdefault(path, "⭐" if path in favorites else "📂")
    return [(path, icon) for path, icon in icons.items() if path not in picker["hidden"]]


def _build_choices(picker_id, picker):
    """La primera pantalla: tocar una carpeta la elige."""
    entries = _known(picker)
    buttons = _entry_rows(picker_id, picker, entries, "c", _choice_label)
    buttons.append([Button.inline(get_text("button_picker_browse"), data=f"pk:{picker_id}:b")])
    buttons.append([Button.inline(get_text("button_picker_write"), data=f"pk:{picker_id}:n")])
    if picker["leave"]:
        buttons.append([Button.inline(picker["leave"], data=f"pk:{picker_id}:x")])
    else:
        buttons.append(leave_row(f"pk:{picker_id}:x"))
    return picker["title"], buttons


def _choice_label(path, icon):
    label = f"{icon} {shorten_path(path)}"
    # La de la temporada siguiente de una serie puede no existir aún
    return label if icon != "✨" or os.path.isdir(path) else get_text("picker_new_folder", label)


def _build_browser(picker_id, picker):
    """Buscar por las subcarpetas: tocar una entra en ella."""
    current = picker["current"]
    if current is None:
        lines = [get_text("picker_enter")]
        entries = [(path, icon) for path, icon in _known({**picker, "suggested": [], "hidden": ()})]
        buttons = _entry_rows(picker_id, picker, entries, "o", _choice_label)
    else:
        entries = [(path, "📁") for path in folders.subfolders(current)]
        lines = [get_text("picker_current", md_code(current))]
        here = current == picker["exclude"]
        if here:
            lines.append(get_text("picker_already_here"))
        elif not os.path.isdir(current):
            lines.append(get_text("picker_will_create"))
        elif not entries:
            lines.append(get_text("picker_no_subfolders"))
        buttons = [] if here else [[Button.inline(get_text("button_picker_here"), data=f"pk:{picker_id}:ok", style=ON)]]
        parent = _parent(current)
        if parent:
            buttons.append([Button.inline(f"📁 {parent_name(os.path.basename(parent))}", data=f"pk:{picker_id}:u")])
        buttons += _entry_rows(picker_id, picker, entries, "o",
                               lambda path, icon: f"{icon} {shorten(os.path.basename(path))}")
        buttons.append([Button.inline(get_text("button_picker_new"), data=f"pk:{picker_id}:n")])
    buttons.append([back(f"pk:{picker_id}:h"), close()])
    return "\n\n".join([picker["title"], "\n".join(lines)]), buttons


def _parent(path):
    """La carpeta de encima, o None desde una conocida: por ahí se entró."""
    return None if folders.is_root(path) else folders.parent_of(path)


def _entry_rows(picker_id, picker, entries, operation, label):
    """Las carpetas de la página que toca, cada una en su fila."""
    shown, page, count = pages.page_of(entries, picker["page"], PAGE_SIZE)
    picker["page"] = page
    picker["entries"] = [path for path, _ in shown]
    picker["screen"] += 1
    rows = [[Button.inline(label(path, icon), data=f"pk:{picker_id}:{operation}:{index}:{picker['screen']}",
                           style=SUGGESTED if icon == "✨" else None)]
            for index, (path, icon) in enumerate(shown)]
    return rows + ([pages.page_row(page, count, f"pk:{picker_id}:g")] if count > 1 else [])


def build(picker_id):
    """El texto y los botones de la pantalla en la que está el selector. Lee el disco."""
    picker = pickers[picker_id]
    return (_build_browser if picker["browsing"] else _build_choices)(picker_id, picker)


async def show(event, picker_id, problem=None):
    """Pinta el selector en el mensaje del botón."""
    text, buttons = await asyncio.to_thread(build, picker_id)
    if problem:
        text += f"\n\n{problem}"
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

    if operation in ("ok", "c"):
        chosen = picker["current"] if operation == "ok" else _entry(picker, arguments)
        if chosen is None or chosen == picker["exclude"]:
            await safe_answer(event)
            return
        await _choose(event, picker_id, picker, chosen)
        return

    await safe_answer(event)
    if operation == "n":
        await _ask_folder(event, picker_id, picker)
        return
    if operation == "o":
        target = _entry(picker, arguments)
        # Pueden haberla borrado desde que se enseñó
        if target and folders.is_allowed(target) and os.path.isdir(target):
            picker.update(current=target, page=0)
    elif operation == "b":
        picker.update(browsing=True, current=None, page=0)
    elif operation == "h":
        # De una subcarpeta, a la lista de las conocidas; de ahí, a la primera
        picker.update(browsing=picker["current"] is not None, current=None, page=0)
    elif operation == "u":
        picker.update(current=picker["current"] and _parent(picker["current"]), page=0)
    elif operation == "g" and arguments and arguments[0].isdecimal():
        picker["page"] = int(arguments[0])
    await show(event, picker_id)


def _entry(picker, arguments):
    """La carpeta que señala un botón, o None si es de una pantalla anterior."""
    if len(arguments) != 2 or not all(argument.isdecimal() for argument in arguments):
        return None
    index, screen = map(int, arguments)
    return picker["entries"][index] if screen == picker["screen"] and index < len(picker["entries"]) else None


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

async def _ask_folder(event, picker_id, picker, problem=None):
    current = picker["current"]
    asked = get_text("picker_write_path") if current is None else get_text("picker_write_name", current)
    text = "\n\n".join(filter(None, (picker["title"], asked, problem, inputs.hint(event))))
    await safe_edit(event, text, buttons=[[Button.inline(get_text("button_cancel"), data=f"pk:{picker_id}:s")]],
                    parse_mode=PARSE_MODE)
    inputs.ask(event, "picker_new", picker_id=picker_id)


async def handle_written_folder(event, text, pending, topic):
    """La ruta escrita se elige; el nombre de una carpeta nueva la crea, y se entra."""
    picker_id, message = pending["data"]["picker_id"], pending["message"]
    picker = pickers.get(picker_id)
    if picker is None:
        await safe_edit(message, get_text("picker_expired"), buttons=[[close()]], parse_mode=PARSE_MODE)
        return
    current = picker["current"]
    path = text if text.startswith("/") or current is None else os.path.join(current, text)
    try:
        folder = await asyncio.to_thread(folders.check, path, True)
    except folders.FolderError as e:
        # Se sigue esperando: lo normal es corregirla y volver a mandarla
        await _ask_folder(message, picker_id, picker, get_text(f"folder_error_{e.code}"))
        return
    if current is None and folder != picker["exclude"]:
        claim(pickers, picker_id)
        debug(f"[PICKER] {picker['purpose']}: written {folder}")
        await _purposes[picker["purpose"]][0](message, picker, folder)
        return
    picker.update(browsing=True, current=folder, page=0)
    await show(message, picker_id)


async def _writing_cancelled(message, data):
    if data["picker_id"] in pickers:
        await show(message, data["picker_id"])


async def close_message(event, picker):
    """Un no elegir ninguna que solo quita el mensaje."""
    await remove_message(event)
