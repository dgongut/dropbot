"""Lo que Telegram no admitiría en el HTML de un mensaje rico.

Si el HTML está mal, Telegram rechaza el mensaje y el bot lo manda sin los
botones dentro: no se rompe nada, pero nadie se entera. Los tests pasan por
aquí todo lo que el bot dice (ver `_check_sendable` en conftest.py). Las reglas
son las de https://core.telegram.org/bots/api, «Rich messages».
"""

from html.parser import HTMLParser

MAX_LENGTH = 32768
MAX_BLOCKS = 500
MAX_ROW_BUTTONS = 8
MAX_CALLBACK_DATA = 64
MAX_COPIED = 256

_INLINE = {"strong", "em", "del", "code", "i", "a", "br", "tg-button"}
_TEXT_BLOCKS = {"h3", "h4", "p", "pre"}
_BLOCKS = _TEXT_BLOCKS | {"ul", "table", "details", "tg-button-row"}
_HOLDS = {"ul": "li", "table": "tr", "tr": "td", "tg-button-row": "tg-button"}
_ATTRIBUTES = {"a": {"href"}, "table": {"striped", "compact"}, "td": {"align"},
               "tg-button": {"type", "style", "data", "text"}}
_STYLES = {None, "danger", "success", "primary", "link"}


class _Tree(HTMLParser):
    def __init__(self, content):
        super().__init__(convert_charrefs=True)
        self.root = ("mensaje", {}, [])
        self.open = [self.root]
        self.problems = []
        self.feed(content)
        self.close()
        self.problems += [f"<{tag}> sin cerrar" for tag, _, _ in self.open[1:]]

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if set(attrs) - _ATTRIBUTES.get(tag, set()):
            self.problems.append(f"<{tag}> con {attrs}")
        node = (tag, attrs, [])
        self.open[-1][2].append(node)
        if tag != "br":
            self.open.append(node)

    def handle_endtag(self, tag):
        if self.open[-1][0] == tag and len(self.open) > 1:
            self.open.pop()
        else:
            self.problems.append(f"</{tag}> no cierra nada")

    def handle_data(self, data):
        self.open[-1][2].append(data)


def problems_of(content):
    """Lo que está mal en ese HTML; vacío si Telegram lo admitiría."""
    tree = _Tree(content)
    problems = tree.problems
    blocks = 0

    def inline(node, verbatim=False):
        for child in node[2]:
            if isinstance(child, str):
                if "\n" in child and not verbatim:
                    problems.append(f"un salto de línea que no se vería en <{node[0]}>: {child[:60]!r}")
            elif child[0] not in _INLINE:
                problems.append(f"<{child[0]}> dentro de <{node[0]}>")
            elif child[0] == "tg-button":
                button(child)
            else:
                inline(child, verbatim)

    def button(node):
        _, attrs, children = node
        kind, style = attrs.get("type"), attrs.get("style")
        if not "".join(child for child in children if isinstance(child, str)).strip():
            problems.append("un botón sin texto")
        if style not in _STYLES or (style == "link" and kind != "callback_data"):
            problems.append(f"un botón {kind} con el estilo {style}")
        if kind == "callback_data":
            if not 1 <= len(attrs.get("data", "").encode()) <= MAX_CALLBACK_DATA:
                problems.append(f"un callback de otro tamaño: {attrs.get('data')!r}")
        elif kind == "copy_text":
            if not 1 <= len(attrs.get("text", "")) <= MAX_COPIED:
                problems.append("un texto para copiar demasiado largo")
        elif kind != "disabled":
            problems.append(f"un botón de tipo {kind}")

    def held(node):
        for child in node[2]:
            if isinstance(child, str) or child[0] != _HOLDS[node[0]]:
                problems.append(f"{child if isinstance(child, str) else child[0]!r} dentro de <{node[0]}>")
            else:
                yield child

    def block(node):
        nonlocal blocks
        blocks += 1
        tag, _, children = node
        if tag in _TEXT_BLOCKS:
            if not children:
                problems.append(f"<{tag}> vacío")
            inline(node, verbatim=tag == "pre")
        elif tag == "tg-button-row":
            buttons = list(held(node))
            if not 1 <= len(buttons) <= MAX_ROW_BUTTONS:
                problems.append(f"una fila de {len(buttons)} botones")
            for child in buttons:
                button(child)
        elif tag == "details":
            if not children or isinstance(children[0], str) or children[0][0] != "summary":
                problems.append("<details> sin <summary>")
                return
            inline(children[0])
            flow(children[1:], tag)
        else:
            for item in held(node):
                blocks += 1
                for cell in (held(item) if tag == "table" else [item]):
                    inline(cell)

    def flow(children, where):
        for child in children:
            if isinstance(child, str) or child[0] not in _BLOCKS:
                problems.append(f"texto fuera de un bloque en <{where}>: {str(child)[:60]!r}")
            else:
                block(child)

    flow(tree.root[2], "mensaje")
    if blocks > MAX_BLOCKS:
        problems.append(f"{blocks} bloques")
    if len(content) > MAX_LENGTH:
        problems.append(f"{len(content)} caracteres")
    return problems
