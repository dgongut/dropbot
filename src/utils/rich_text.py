"""El texto de los mensajes: del que se escribe en el bot al HTML que se manda.

Cada texto se escribe una sola vez, en el Markdown de siempre, con unas pocas
marcas más para lo que Telegram solo enseña en los mensajes ricos (los que
llevan los botones dentro):

- `<h3>…</h3>` es el título de una pantalla y `<h4>…</h4>` el de un aviso
- las líneas que empiezan por «• » son una lista; si un elemento sigue en otra
  línea, esa va con sangría
- `table()` hace una tabla y `folded()` un trozo plegado
- `literal()` es un nombre que se enseña tal cual, sin leerlo como Markdown, y
  `copyable()` una ruta con un botón para copiarla

`to_rich` da el HTML de un mensaje rico, donde un salto de línea no es nada, y
`to_plain` el del mismo texto para uno normal, que no tiene nada de eso: los
títulos van en negrita y cada fila de una tabla es una línea.

Aquí no se manda nada (ver rich_client.py) ni se sabe de botones (ver buttons.py).
"""

import html
import re

from telethon.extensions import html as telethon_html
from telethon.extensions import markdown

from basic import display_name, md_code

# Lo que `literal` pone alrededor de un nombre. Un nombre de fichero no puede
# llevar caracteres de control: el bot los quita de lo que llega
_OPEN, _CLOSE = "\x02", "\x03"
# Detrás de un código, que lleva un botón para copiarlo (ver copyable)
_COPY = "\x04"
_COPYABLE = re.compile(rf"<code>([^<]*)</code>{_COPY}")
# Lo más largo que Telegram deja copiar a un botón
_COPY_MAX = 256

# Las franjas y los márgenes de todas las tablas, en un solo sitio
TABLE_STYLE = "striped compact"

# Lo que no es Markdown que leer: un nombre literal, un bloque de código o código
_VERBATIM = re.compile(rf"{_OPEN}(.*?){_CLOSE}|```(.+?)```|`(.+?)`", re.DOTALL)
# Dónde estaba cada uno de esos trozos mientras se lee el resto. Los de varias
# líneas son un bloque aparte, como una tabla
_HELD = re.compile(rf"{_OPEN}[ib](\d+){_CLOSE}")
_BLOCK = re.compile(
    r"<(?P<tag>h[34]|table|details)>(?P<inner>.*?)</(?P=tag)>"
    rf"|(?P<pre>{_OPEN}b\d+{_CLOSE})"
    r"|(?P<list>^• [^\n]*(?:\n(?:• | +\S)[^\n]*)*)",
    re.DOTALL | re.MULTILINE)
_LIST_ITEM = re.compile(r"^• (.*(?:\n +\S.*)*)", re.MULTILINE)
_DETAILS = re.compile(r"<summary>(.*?)</summary>(.*)", re.DOTALL)
_ROW = re.compile(r"<tr>(.*?)</tr>", re.DOTALL)
_CELL = re.compile(r"<td>(.*?)</td>", re.DOTALL)
# Sin los de código, que ya se han apartado
_DELIMITERS = {mark: entity for mark, entity in markdown.DEFAULT_DELIMITERS.items() if "`" not in mark}


# ---------------------------------------------------------------------------
# Escribir
# ---------------------------------------------------------------------------

def literal(text):
    """Un nombre tal cual es: un `**` o un `<b>` suyos se ven, no se leen."""
    return f"{_OPEN}{re.sub(f'[{_OPEN}{_CLOSE}]', '', display_name(str(text)))}{_CLOSE}"


def copyable(path):
    """Una ruta en una tabla, con un botón para copiarla: ahí no basta con tocarla."""
    return md_code(path) + _COPY


def table(rows):
    """Una tabla de datos: cada fila, qué es y su valor."""
    if not rows:
        return ""
    cells = ["".join(f"<td>{cell}</td>" for cell in row) for row in rows]
    return "\n".join(["<table>", *(f"<tr>{row}</tr>" for row in cells), "</table>"])


def bullets(items):
    """Una lista. La segunda línea de un elemento va con sangría."""
    return "\n".join("• " + str(item).replace("\n", "\n   ") for item in items)


def folded(summary, body):
    """Un trozo que solo enseña `summary` hasta que se toca."""
    return f"<details><summary>{summary}</summary>\n{body}\n</details>"


# ---------------------------------------------------------------------------
# Leer
# ---------------------------------------------------------------------------

def has_blocks(text):
    """Si el texto tiene algo que solo se ve en un mensaje rico."""
    return bool(re.search(r"<(h[34]|table|details)>.*?</\1>", text, re.DOTALL))


def _verbatim_html(match):
    name, block, code = match.groups()
    if name is not None:
        return html.escape(name)
    if block is None:
        return f"<code>{html.escape(code)}</code>"
    # md_code separa con espacios de ancho cero las comillas invertidas de un
    # nombre, que en Markdown cerrarían el bloque: en HTML sobran
    block = block.replace("`\u200b", "`").strip("\n")
    tag = "pre" if "\n" in block else "code"
    return f"<{tag}>{html.escape(block)}</{tag}>"


def _hold(text):
    """El texto con cada trozo literal cambiado por su número, y esos trozos."""
    held = []

    def keep(match):
        held.append(_verbatim_html(match))
        return f"{_OPEN}{'b' if held[-1].startswith('<pre>') else 'i'}{len(held) - 1}{_CLOSE}"

    return _VERBATIM.sub(keep, text), held


def _release(text, held):
    return _HELD.sub(lambda match: held[int(match.group(1))], text)


def _inline(text):
    """Negritas, cursivas y enlaces, en HTML."""
    return telethon_html.unparse(*markdown.parse(text, _DELIMITERS))


def _list_items(source):
    return [re.sub(r"\n +", "\n", item) for item in _LIST_ITEM.findall(source)]


def _rows(source):
    return [_CELL.findall(row) for row in _ROW.findall(source)]


def _split(text):
    """El texto en orden, como (lo que hay hasta un bloque, el bloque o None)."""
    position = 0
    for match in _BLOCK.finditer(text):
        yield text[position:match.start()], match
        position = match.end()
    yield text[position:], None


def _breaks(text):
    return text.replace("\n", "<br>")


def _rich(text):
    parts = []
    for between, block in _split(text):
        parts += [f"<p>{_breaks(_inline(paragraph))}</p>"
                  for paragraph in re.split(r"\n\s*\n", between) if paragraph.strip()]
        if block:
            parts.append(_rich_block(block))
    return "".join(parts)


def _rich_block(match):
    if match["pre"]:
        return match["pre"]
    if match["list"]:
        return "<ul>" + "".join(f"<li>{_breaks(_inline(item))}</li>" for item in _list_items(match["list"])) + "</ul>"
    tag, inner = match["tag"], match["inner"]
    if tag == "table":
        rows = "".join("<tr>" + "".join(f"<td>{_breaks(_inline(cell))}</td>" for cell in row) + "</tr>"
                       for row in _rows(inner))
        return f"<table {TABLE_STYLE}>{rows}</table>"
    if tag == "details":
        summary, body = _DETAILS.fullmatch(inner).groups()
        return f"<details><summary>{_inline(summary)}</summary>{_rich(body)}</details>"
    return f"<{tag}>{_breaks(_inline(inner))}</{tag}>"


def _plain(text):
    shown = ""
    for between, block in _split(text):
        words = between.strip()
        if words:
            before, _, after = between.partition(words)
            between = before + _inline(words) + after
        # Un bloque va siempre en su propia línea
        if shown and between and not shown.endswith("\n") and not between.startswith("\n"):
            shown += "\n"
        shown += between
        if block:
            shown += ("\n" if shown and not shown.endswith("\n") else "") + _plain_block(block)
    return re.sub(r"\n{3,}", "\n\n", shown).strip("\n")


def _plain_block(match):
    if match["pre"]:
        return match["pre"]
    if match["list"]:
        return "\n".join("• " + _inline(item).replace("\n", "\n   ") for item in _list_items(match["list"]))
    tag, inner = match["tag"], match["inner"]
    if tag == "table":
        return "\n".join(": ".join(_inline(cell) for cell in row if cell) for row in _rows(inner))
    if tag == "details":
        summary, body = _DETAILS.fullmatch(inner).groups()
        return f"{_bold(summary)}\n{_plain(body)}"
    return _bold(inner)


def _bold(text):
    return "<strong>" + re.sub(r"</?strong>", "", _inline(text)) + "</strong>"


def _copy_button(match):
    path = html.unescape(match.group(1))
    if len(path.encode("utf-16-le")) // 2 > _COPY_MAX:
        return f"<code>{match.group(1)}</code>"
    return f'<code>{match.group(1)}</code> <tg-button type="copy_text" text="{html.escape(path)}">📋</tg-button>'


def to_rich(text):
    """El HTML del cuerpo de un mensaje rico."""
    text, held = _hold(text)
    return _COPYABLE.sub(_copy_button, _release(_rich(text), held)).replace(_COPY, "")


def to_plain(text):
    """El mismo texto en el HTML de un mensaje normal."""
    text, held = _hold(text.replace(_COPY, ""))
    return _release(_plain(text), held)


def to_text(text):
    """Solo las letras, sin formato: lo que admite el aviso de un botón."""
    return telethon_html.parse(to_plain(text))[0]
