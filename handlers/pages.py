"""Los listados de varias páginas: las flechas, y saltar a una escribiéndola.

El número del centro pregunta a qué página ir, que con muchas es más rápido que
las flechas:

    goto:<actual>:<páginas>:<callback del listado>

El callback de una página es el de su listado con el número detrás
(`fm:o:<id>:<página>`), y lo abre quien registró su prefijo (`register`).
"""

from telethon import Button, events

from handlers import inputs
from translations import PARSE_MODE, get_text
from utils.buttons import NOOP
from utils.telegram_helpers import check_admin_and_warn, safe_answer, safe_edit

# {prefijo del callback: corrutina(event, resto del callback)}
_openers = {}


def init(bot):
    bot.on(events.CallbackQuery(pattern=b"goto:(.+)"))(handle_goto)
    bot.on(events.CallbackQuery(pattern=NOOP.encode()))(handle_noop)
    inputs.register("goto_page", handle_page_number, _repaint)


def register(prefix, opener):
    """`opener(event, resto)` abre los callbacks que empiezan por `prefix:`."""
    _openers[prefix] = opener


def page_of(items, page, size):
    """Los elementos de una página, la página (una que exista) y cuántas hay."""
    pages = max(1, -(-len(items) // size))
    page = max(0, min(page, pages - 1))
    return items[page * size:(page + 1) * size], page, pages


def page_row(page, pages, base):
    """La fila de páginas. `base` es el callback del listado, sin la página."""
    return [
        Button.inline("⬅️", data=f"{base}:{page - 1}" if page > 0 else NOOP),
        Button.inline(f"{page + 1}/{pages}", data=f"goto:{page}:{pages}:{base}"),
        Button.inline("➡️", data=f"{base}:{page + 1}" if page < pages - 1 else NOOP),
    ]


async def _open(event, base, page):
    prefix, _, rest = f"{base}:{page}".partition(":")
    await _openers[prefix](event, rest)


async def _ask(event, page, pages, base, problem=None):
    text = "\n\n".join(filter(None, (get_text("goto_page_ask", pages), problem, inputs.hint(event))))
    buttons = [[Button.inline(get_text("button_cancel"), data=f"{base}:{page}")]]
    await safe_edit(event, text, buttons=buttons, parse_mode=PARSE_MODE)
    inputs.ask(event, "goto_page", page=page, pages=pages, base=base)


async def handle_goto(event):
    if await check_admin_and_warn(event):
        return
    await safe_answer(event)
    try:
        page, pages, base = event.pattern_match.group(1).decode(errors="replace").split(":", 2)
        page, pages = int(page), int(pages)
    except ValueError:
        return
    await _ask(event, page, pages, base)


async def handle_noop(event):
    """Un botón que no lleva a ningún sitio: solo se le quita el reloj."""
    if await check_admin_and_warn(event):
        return
    await safe_answer(event)


async def handle_page_number(event, text, pending, topic):
    data, message = pending["data"], pending["message"]
    if not text.isdecimal() or not 1 <= int(text) <= data["pages"]:
        # Se sigue esperando: lo normal es corregirlo y volver a mandarlo
        await _ask(message, **data, problem=get_text("goto_page_invalid", data["pages"]))
        return
    await _open(message, data["base"], int(text) - 1)


async def _repaint(message, data):
    await _open(message, data["base"], data["page"])
