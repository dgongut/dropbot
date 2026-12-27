"""Los botones de las pantallas, y cómo se ven dentro de un mensaje.

El color de un botón dice algo, no es adorno, y dice lo mismo que en
Torrent-Controller-Bot:

- rojo (`DELETE`): elimina algo
- verde (`ON`): lo elegido o lo activado, y lo que confirma
- azul (`SUGGESTED`): lo que el bot ha averiguado por su cuenta, como un nombre
  limpio o la carpeta de una serie
- sin color: todo lo demás

Una pantalla sigue siendo un texto y una lista de filas de `Button.inline`. Una
fila de un listado es `opened_row`, que dentro del mensaje se ve como una fila
de una tabla que se abre tocando el nombre.
"""

import html
import re

from telethon import Button
from telethon.tl import types

from basic import display_name
from config import (
    EXTENSIONS_AUDIO, EXTENSIONS_COMPRESSED, EXTENSIONS_EBOOK, EXTENSIONS_IMAGE, EXTENSIONS_TORRENT,
    EXTENSIONS_VIDEO,
)
from translations import get_text
from utils.rich_text import TABLE_STYLE

DELETE, ON, SUGGESTED = "danger", "success", "primary"

# El botón que no hace nada: la flecha de una lista que no lleva a ningún sitio
NOOP = "noop"
CLOSE = "close"

# Lo que cabe de un nombre en una fila y de una ruta en un botón
NAME_LENGTH = 35
PATH_LENGTH = 30

# Medidas dentro de un mensaje en un móvil, en puntos: lo que tiene una fila de
# botones, lo que hay entre dos, lo que pierde un botón por los lados y una letra
_ROW_WIDTH, _BUTTON_GAP, _BUTTON_PADDING, _LETTER_WIDTH = 285, 6, 12, 6.8

_KNOWN_EXTENSIONS = {*EXTENSIONS_VIDEO, *EXTENSIONS_AUDIO, *EXTENSIONS_IMAGE, *EXTENSIONS_EBOOK, *EXTENSIONS_TORRENT,
                     *EXTENSIONS_COMPRESSED, ".srt", ".sub", ".ass", ".ssa", ".vtt", ".iso", ".nfo", ".txt"}


# ---------------------------------------------------------------------------
# Hacer botones
# ---------------------------------------------------------------------------

def option(text, chosen, data):
    """Uno de varios para elegir, o un interruptor: verde el elegido, o si está activado."""
    return Button.inline(text, data=data, style=ON if chosen else None)


def back(data):
    return Button.inline(get_text("button_back"), data=data)


def close():
    return Button.inline(get_text("button_close"), data=CLOSE)


def leave_row(back_data):
    """La última fila de cualquier pantalla: un paso atrás, y salir."""
    return [back(back_data), close()]


def shorten(text, length=NAME_LENGTH):
    """Un nombre que se puede enseñar en un botón, recortado."""
    text = display_name(text)
    return text if len(text) <= length else text[:length - 1] + "…"


def parent_name(folder):
    """Cómo se llama en un listado la carpeta de encima. Con «..» solo, lo que
    hay que tocar sería minúsculo, y no se sabría a cuál se va."""
    return f".. ({shorten(folder, 20)})"


def shorten_path(path, length=PATH_LENGTH):
    """Una ruta recortada por delante: el final es lo que la distingue."""
    path = display_name(path)
    return path if len(path) <= length else "…" + path[-(length - 1):]


def spaced_name(name):
    """Un nombre para leerlo en una tabla, con espacios donde lleva puntos: sin
    ellos uno largo no tiene por dónde partirse y ensancha la tabla entera. Los
    de un número se quedan (5.1, 2026.12.01), y el de la extensión también."""
    if " " in name:
        return name
    stem, dot, extension = name.rpartition(".")
    if not stem or f".{extension.lower()}" not in _KNOWN_EXTENSIONS:
        stem, dot, extension = name, "", ""
    stem = re.sub(r"(?<!\d)[._]+|[._]+(?!\d{1,2}(?![0-9A-Za-z]))", " ", stem).strip()
    return f"{stem}{dot}{extension}" if stem else name


class OpenedRow(list):
    """Una fila de un listado: lo que se abre al tocar su nombre y una cifra.

    Es una fila normal con un solo botón, que es lo que se ve si el mensaje no
    puede llevar los botones dentro (ver keyboard_html).
    """

    def __init__(self, icon, name, figure, data, note="", style=None):
        label = " · ".join(filter(None, (f"{icon} {shorten(name)}", str(figure), note)))
        super().__init__([Button.inline(label, data=data, style=style)])
        self.icon = icon
        self.name = name
        self.figure = str(figure)
        self.data = data
        self.note = note


def opened_row(icon, name, figure, data, note=""):
    """Una fila de un listado (ver OpenedRow). `note` distingue dos iguales."""
    return OpenedRow(icon, name, figure, data, note)


def folder_row(icon, name, count, data):
    """La fila de una carpeta de la que se dice cuántas cosas lleva (None: no se sabe)."""
    return opened_row(icon, name, "-" if count is None else get_text("listing_count", count), data)


# ---------------------------------------------------------------------------
# Enseñarlos dentro del mensaje
# ---------------------------------------------------------------------------

def rows_of(buttons):
    """Las filas de unos botones, como quiera que se hayan escrito: uno suelto,
    una fila, varias, o el teclado de un mensaje que ya se mandó."""
    if not buttons:
        return []
    if isinstance(buttons, types.ReplyInlineMarkup):
        return [row.buttons for row in buttons.rows]
    if not isinstance(buttons, (list, tuple)):
        return [[buttons]]
    if not isinstance(buttons[0], (list, tuple)):
        return [buttons]
    return [row for row in buttons if row]


def go_inside(rows):
    """Si esos botones pueden ir dentro del mensaje: los que contestan al bot."""
    return bool(rows) and all(isinstance(getattr(button, "type", None), types.InlineButtonTypeCallback)
                              for row in rows for button in row)


def _label_width(text):
    """Más o menos lo que ocupa el texto de un botón, en letras."""
    return sum(0 if char in "\ufe0f\u200d" else 0.5 if char == " " else 2.7 if ord(char) >= 0x2190 else 1
               for char in text)


def fit_row(row):
    """Una fila de botones, en las que haga falta para que no se corte ningún
    texto: todos los de una fila miden lo mismo, y dentro de un mensaje son más
    estrechos que debajo."""
    room = ((_ROW_WIDTH - _BUTTON_GAP * (len(row) - 1)) / len(row) - _BUTTON_PADDING) / _LETTER_WIDTH
    if len(row) == 1 or max(_label_width(button.text) for button in row) <= room:
        return [row]
    half = len(row) // 2
    return fit_row(row[:half]) + fit_row(row[half:])


def _style_name(button):
    style = button.style
    return next((name for name in (DELETE, ON, SUGGESTED) if getattr(style, f"bg_{name}", None)), None)


def _button_html(button):
    text = html.escape(button.text)
    data = button.type.data.decode()
    if data == NOOP:
        return f'<tg-button type="disabled">{text}</tg-button>'
    style = _style_name(button)
    style = f' style="{style}"' if style else ""
    return f'<tg-button type="callback_data"{style} data="{html.escape(data)}">{text}</tg-button>'


def _table_row_html(row):
    name = html.escape(shorten(spaced_name(row.name)))
    opened = f'<tg-button type="callback_data" style="link" data="{html.escape(row.data)}">{name}</tg-button>'
    note = f"<br><i>{html.escape(row.note)}</i>" if row.note else ""
    return f'<tr><td>{row.icon} {opened}{note}</td><td align="right">{html.escape(row.figure)}</td></tr>'


def keyboard_html(rows):
    """Los botones en el HTML de un mensaje rico, con los listados en tablas."""
    parts = []
    listed = []

    def end_table():
        if listed:
            parts.append(f"<table {TABLE_STYLE}>{''.join(listed)}</table>")
            listed.clear()

    for row in rows:
        if isinstance(row, OpenedRow):
            listed.append(_table_row_html(row))
            continue
        end_table()
        parts += ["<tg-button-row>" + "".join(map(_button_html, fitted)) + "</tg-button-row>" for fitted in fit_row(row)]
    end_table()
    return "".join(parts)
