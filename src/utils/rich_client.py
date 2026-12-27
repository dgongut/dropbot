"""El cliente de Telegram del bot, que mete los botones dentro del mensaje.

El resto del código sigue mandando y editando mensajes como siempre, con un
texto en Markdown y unas filas de botones (`event.reply(texto, buttons=…)`).
Aquí, y en ningún otro sitio, eso se convierte en un mensaje rico, que lleva
los botones, los títulos y las tablas dentro. Si Telegram no lo admite, sale el
mismo texto en un mensaje normal con los botones debajo, para que nadie se
quede sin ellos.
"""

import time

from telethon import TelegramClient, errors, functions, types, utils
from telethon.extensions import html as telethon_html

from logger import warning
from translations import PARSE_MODE
from utils import buttons as button_rows
from utils import rich_text

# Lo que admite Telegram: en un mensaje rico, contando sus etiquetas, y en uno
# normal, en unidades UTF-16 y sin contarlas
MAX_RICH_LENGTH = 32768
MAX_PLAIN_LENGTH = 4096

# Rechazos seguidos a partir de los que se dejan de intentar, y cuánto tiempo: si
# Telegram no admite ninguno, cada mensaje costaba dos peticiones, y las barras
# de progreso editan sin parar
REFUSALS_IN_A_ROW = 5
RETRY_AFTER = 3600  # segundos

# Respuestas que no son un rechazo del mensaje rico: el normal fallaría igual, o
# taparía lo que ya se ve
_NOT_REFUSALS = (errors.MessageNotModifiedError, errors.MessageIdInvalidError, errors.MessageAuthorRequiredError)


def rich_html(text, buttons=None):
    """El HTML del mensaje rico, o None si va mejor uno normal: sin botones ni
    nada que solo se vea en uno rico, o si no cabe."""
    rows = button_rows.rows_of(buttons)
    if rows and not button_rows.go_inside(rows):
        return None
    if not rows and not rich_text.has_blocks(text):
        return None
    content = rich_text.to_rich(text) + button_rows.keyboard_html(rows)
    return content if len(content) <= MAX_RICH_LENGTH else None


def plain_html(text):
    """El HTML del mensaje normal. Si no cabe se corta entre dos líneas: entero,
    Telegram lo rechazaría y no se vería nada."""
    content = rich_text.to_plain(text)
    lines = content.split("\n")
    while len(lines) > 1 and _plain_length(content) > MAX_PLAIN_LENGTH:
        lines.pop()
        content = "\n".join(lines) + "\n…"
    return content


def _plain_length(content):
    """Lo que cuenta Telegram: unidades UTF-16, sin las etiquetas."""
    return len(telethon_html.parse(content)[0].encode("utf-16-le")) // 2


class RichTelegramClient(TelegramClient):
    """Un TelegramClient cuyos mensajes en Markdown llevan los botones dentro."""

    _refusals = 0
    _plain_until = 0.0

    async def send_message(self, entity, message="", *, parse_mode=(), buttons=None, reply_to=None,
                           link_preview=True, **kwargs):
        ours = isinstance(message, str) and parse_mode == PARSE_MODE and not kwargs
        if not ours:
            return await super().send_message(entity, message, parse_mode=parse_mode, buttons=buttons,
                                              reply_to=reply_to, link_preview=link_preview, **kwargs)

        async def rich(content):
            peer = await self.get_input_entity(entity)
            replied = utils.get_message_id(reply_to)
            request = functions.messages.SendMessageRequest(
                peer=peer, message="", reply_to=None if replied is None else types.InputReplyToMessage(replied),
                rich_message=types.InputRichMessageHTML(html=content))
            return await self._sent_message(request, peer)

        async def plain():
            return await super(RichTelegramClient, self).send_message(
                entity, plain_html(message), parse_mode="html", buttons=buttons, reply_to=reply_to,
                link_preview=link_preview)

        return await self._deliver(rich_html(message, buttons), rich, plain)

    async def edit_message(self, entity, message=None, text=None, *, parse_mode=(), buttons=None,
                           link_preview=True, **kwargs):
        ours = isinstance(text, str) and parse_mode == PARSE_MODE and not kwargs
        if not ours:
            return await super().edit_message(entity, message, text, parse_mode=parse_mode, buttons=buttons,
                                              link_preview=link_preview, **kwargs)

        async def rich(content):
            peer = await self.get_input_entity(entity)
            request = functions.messages.EditMessageRequest(
                peer=peer, id=utils.get_message_id(message), rich_message=types.InputRichMessageHTML(html=content))
            return self._get_response_message(request, await self(request), peer)

        async def plain():
            return await super(RichTelegramClient, self).edit_message(
                entity, message, plain_html(text), parse_mode="html", buttons=buttons, link_preview=link_preview)

        return await self._deliver(rich_html(text, buttons), rich, plain)

    async def _deliver(self, content, rich, plain):
        """El mensaje rico, o el normal si no toca o Telegram no lo admite."""
        if content is None or time.monotonic() < self._plain_until:
            return await plain()
        try:
            result = await rich(content)
        except errors.BadRequestError as e:
            if isinstance(e, _NOT_REFUSALS):
                raise
            warning(f"[TELEGRAM] The message with the buttons inside was refused, sending it plain: {e}")
            self._refusals += 1
            if self._refusals >= REFUSALS_IN_A_ROW:
                warning(f"[TELEGRAM] {self._refusals} refused in a row: every message goes plain for {RETRY_AFTER // 60} minutes")
                self._refusals = 0
                self._plain_until = time.monotonic() + RETRY_AFTER
            return await plain()
        self._refusals = 0
        return result

    async def _sent_message(self, request, peer):
        """Manda `request` y devuelve el mensaje, como send_message de Telethon."""
        result = await self(request)
        if not isinstance(result, types.UpdateShortSentMessage):
            return self._get_response_message(request, result, peer)
        # En algunos chats Telegram solo contesta con el id
        message = types.Message(id=result.id, peer_id=await self._get_peer(peer), message="", date=result.date,
                                out=result.out, reply_to=request.reply_to)
        message._finish_init(self, {}, peer)
        return message
