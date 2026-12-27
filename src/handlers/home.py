"""El menú principal: lo que enseña /start, con un botón para cada cosa.

Cada botón pinta su pantalla en el mismo mensaje, y las pantallas de primer
nivel (los ajustes, los listados, la búsqueda) llevan uno para volver aquí, así
que se puede ir de una a otra sin escribir comandos ni acumular mensajes.

    home:main      el menú
    home:manage    /manage (el explorador de archivos)
    home:find      pide qué buscar (lo que se escriba, como /find)
    home:about     versión y donaciones

Los ajustes se abren con su propio botón (`cfg:main`, ver handlers/settings.py).
"""

from telethon import Button, events

import stats
from handlers import files, inputs, trail
from handlers.navigation import HOME, exit_row
from translations import PARSE_MODE, get_text
from utils.buttons import close
from utils.telegram_helpers import (
    check_admin_and_warn, safe_answer, safe_edit,
)


# La versión del bot, para «Acerca de»: vive en dropbot.py, que la pasa en init()
_version = ""


def init(bot, version=""):
    global _version
    _version = version
    bot.on(events.CallbackQuery(pattern=b"home:(.+)"))(handle_home)
    inputs.register("find", handle_find_input, _show_menu)


def build_menu():
    buttons = [
        [Button.inline(get_text("home_button_manage"), data="home:manage"),
         Button.inline(get_text("home_button_find"), data="home:find")],
        [Button.inline(get_text("home_button_settings"), data="cfg:main"),
         Button.inline(get_text("home_button_about"), data="home:about")],
        [close()],
    ]
    return get_text("welcome_message"), buttons


async def handle_home(event):
    if await check_admin_and_warn(event):
        return
    await safe_answer(event)
    action = event.pattern_match.group(1).decode(errors="replace")
    trail.forget(event)
    stats.count(f"btn_home_{action}" if action in ("manage", "find", "about") else "btn_home_main")

    if action == "manage":
        # El explorador: las carpetas del servidor, o la única que haya
        await files.explorer_root(event)
    elif action == "find":
        await safe_edit(event, f"{get_text('find_prompt')}\n\n{inputs.hint(event)}",
                        buttons=[[Button.inline(get_text("button_cancel"), data=HOME)]], parse_mode=PARSE_MODE)
        inputs.ask(event, "find")
    elif action == "about":
        text = f'{get_text("version", _version)}\n\n{get_text("donate")}'
        await safe_edit(event, text, buttons=[exit_row()], parse_mode=PARSE_MODE, link_preview=False)
    else:
        await _show_menu(event)


async def _show_menu(event, data=None):
    text, buttons = build_menu()
    await safe_edit(event, text, buttons=buttons, parse_mode=PARSE_MODE)


async def handle_find_input(event, text, pending, topic):
    """Lo que se busca, escrito tras pulsar Buscar: los resultados van en ese mensaje."""
    await files.show_find(pending["message"], text)


__all__ = ["HOME", "build_menu", "handle_home", "init"]
