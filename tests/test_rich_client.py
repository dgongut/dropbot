"""El cliente que mete los botones dentro del mensaje (ver utils/rich_client.py).

Es el de verdad, sin conectar: se sustituye solo la petición a Telegram.
"""

import pytest
from telethon import Button, errors
from telethon.sessions import MemorySession
from telethon.tl import functions, types

from telegram_html import problems_of
from utils import rich_client

CHAT = types.InputPeerUser(user_id=42, access_hash=1)
BUTTONS = [[Button.inline("Vale", data=b"ok")]]


def _message(id=7):
    return types.Message(id=id, peer_id=types.PeerUser(42), date=None, message="")


class _Client(rich_client.RichTelegramClient):
    """Apunta las peticiones y contesta como Telegram, o con el error de `refuse`."""

    def __init__(self):
        super().__init__(MemorySession(), 1, "hash")
        self.requests = []
        self.refuse = None
        self.short_answer = False

    async def __call__(self, request, *args, **kwargs):
        self.requests.append(request)
        if self.refuse and request.rich_message is not None:
            raise self.refuse(request)
        if isinstance(request, functions.messages.EditMessageRequest):
            updates = [types.UpdateEditMessage(_message(request.id), 1, 1)]
        elif self.short_answer:
            return types.UpdateShortSentMessage(id=7, pts=1, pts_count=1, date=None, out=True)
        else:
            updates = [types.UpdateMessageID(id=7, random_id=request.random_id),
                       types.UpdateNewMessage(_message(), 1, 1)]
        return types.Updates(updates=updates, users=[], chats=[], date=None, seq=0)


@pytest.fixture
def run(run_async):
    """Hace algo con un cliente nuevo; devuelve lo que da y el cliente."""
    def runner(action, **attributes):
        async def scenario():
            client = _Client()
            vars(client).update(attributes)
            return await action(client), client
        return run_async(scenario())
    return runner


class TestMandar:
    def test_los_botones_van_dentro(self, run):
        sent, client = run(lambda c: c.send_message(CHAT, "**Hola**", buttons=BUTTONS, parse_mode="markdown", reply_to=3))

        [request] = client.requests
        assert request.rich_message.html == (
            '<p><strong>Hola</strong></p><tg-button-row><tg-button type="callback_data" data="ok">Vale</tg-button></tg-button-row>')
        assert problems_of(request.rich_message.html) == []
        assert request.reply_markup is None and request.message == ""
        assert request.reply_to.reply_to_msg_id == 3
        assert sent.id == 7, "hay que poder editarlo después"
        bytes(request)  # Telethon serializa así la petición

    def test_sin_botones_ni_titulos_es_un_mensaje_normal(self, run):
        _, client = run(lambda c: c.send_message(CHAT, "**Hola** `a`", parse_mode="markdown", link_preview=False))

        [request] = client.requests
        assert request.rich_message is None and request.message == "Hola a" and request.no_webpage
        assert [type(entity) for entity in request.entities] == [types.MessageEntityBold, types.MessageEntityCode]

    def test_un_titulo_tambien_lo_hace_rico(self, run):
        _, client = run(lambda c: c.send_message(CHAT, "<h4>✅ Hecho</h4>\nYa", parse_mode="markdown"))

        assert client.requests[0].rich_message.html == "<h4>✅ Hecho</h4><p>Ya</p>"

    def test_si_telegram_solo_contesta_con_el_id_tambien_vale(self, run):
        sent, _ = run(lambda c: c.send_message(CHAT, "Hola", buttons=BUTTONS, parse_mode="markdown"), short_answer=True)

        assert isinstance(sent, types.Message) and sent.id == 7

    @pytest.mark.parametrize("kwargs", [{"parse_mode": "html"}, {"parse_mode": "markdown", "silent": True}])
    def test_lo_que_no_es_un_texto_del_bot_va_como_siempre(self, run, kwargs):
        _, client = run(lambda c: c.send_message(CHAT, "<b>Hola</b>", buttons=BUTTONS, **kwargs))

        [request] = client.requests
        assert request.rich_message is None and request.reply_markup is not None

    def test_un_boton_que_abre_un_enlace_va_debajo(self, run):
        _, client = run(lambda c: c.send_message(CHAT, "Hola", buttons=[[Button.url("Web", "https://a.b")]], parse_mode="markdown"))

        assert client.requests[0].rich_message is None and client.requests[0].reply_markup is not None


class TestEditar:
    def test_el_mensaje_se_repinta_con_los_botones_dentro(self, run):
        edited, client = run(lambda c: c.edit_message(CHAT, 9, "<h3>Otra</h3>", buttons=BUTTONS, parse_mode="markdown"))

        [request] = client.requests
        assert request.id == 9 and request.rich_message.html.startswith("<h3>Otra</h3><tg-button-row>")
        assert request.message is None and request.reply_markup is None
        assert edited.id == 9
        bytes(request)

    def test_al_quitarle_los_botones_vuelve_a_ser_normal(self, run):
        _, client = run(lambda c: c.edit_message(CHAT, 9, "Cancelado", buttons=None, parse_mode="markdown"))

        [request] = client.requests
        assert request.rich_message is None and request.message == "Cancelado" and request.reply_markup is None


class TestSiTelegramNoLoAdmite:
    @pytest.mark.parametrize("action", [
        lambda c: c.send_message(CHAT, "<h3>Hola</h3>\nya", buttons=BUTTONS, parse_mode="markdown"),
        lambda c: c.edit_message(CHAT, 9, "<h3>Hola</h3>\nya", buttons=BUTTONS, parse_mode="markdown"),
    ], ids=["mandar", "editar"])
    def test_sale_el_mismo_texto_con_los_botones_debajo(self, run, action):
        result, client = run(action, refuse=errors.MediaInvalidError)

        rich, plain = client.requests
        assert rich.rich_message is not None and plain.rich_message is None
        assert plain.message == "Hola\nya"
        assert plain.reply_markup.rows[0].buttons[0].text == "Vale"
        assert result is not None

    @pytest.mark.parametrize("error", [errors.MessageNotModifiedError, errors.MessageIdInvalidError])
    def test_un_error_que_no_es_un_rechazo_no_se_repite(self, run, error):
        """«No ha cambiado» y «ya no existe» son lo mismo para el normal: solo
        gastaría otra petición, y lo que cuenta es el primer error."""
        with pytest.raises(error):
            run(lambda c: c.edit_message(CHAT, 9, "Hola", buttons=BUTTONS, parse_mode="markdown"), refuse=error)

    def test_un_flood_wait_llega_a_la_cola(self, run):
        """La cola sabe esperar: mandarlo de otra forma se saltaba el límite."""
        def flood(request):
            return errors.FloodWaitError(request, capture=30)

        with pytest.raises(errors.FloodWaitError):
            run(lambda c: c.send_message(CHAT, "Hola", buttons=BUTTONS, parse_mode="markdown"), refuse=flood)

    def test_si_los_rechaza_todos_deja_de_intentarlo(self, run, monkeypatch):
        """Cada mensaje costaba dos peticiones, y las barras de progreso editan
        sin parar."""
        clock = [1000.0]
        monkeypatch.setattr(rich_client.time, "monotonic", lambda: clock[0])

        async def many(client):
            for _ in range(rich_client.REFUSALS_IN_A_ROW + 3):
                await client.edit_message(CHAT, 9, "Hola", buttons=BUTTONS, parse_mode="markdown")
            tried = sum(request.rich_message is not None for request in client.requests)
            # Al cabo de un rato se vuelve a probar, y si ya va, se sigue
            clock[0] += rich_client.RETRY_AFTER + 1
            client.refuse = None
            await client.edit_message(CHAT, 9, "Hola", buttons=BUTTONS, parse_mode="markdown")
            return tried

        tried, client = run(many, refuse=errors.MediaInvalidError)

        assert tried == rich_client.REFUSALS_IN_A_ROW
        assert client.requests[-1].rich_message is not None

    def test_lo_que_no_cabe_se_corta_entre_dos_lineas(self):
        text = "<h3>Lista</h3>\n" + "\n".join(f"• **línea {number}** 🎬" for number in range(1000))

        html = rich_client.plain_html(text)

        assert rich_client._plain_length(html) <= rich_client.MAX_PLAIN_LENGTH
        assert html.endswith("</strong> 🎬\n…")

    def test_uno_rico_que_no_cabe_va_normal(self):
        assert rich_client.rich_html("x" * (rich_client.MAX_RICH_LENGTH + 1), BUTTONS) is None
