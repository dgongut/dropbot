"""Los botones de las pantallas y cómo se ven dentro de un mensaje (ver utils/buttons.py)."""

import re

import pytest
from telethon import Button
from telethon.tl import types

from telegram_html import problems_of
from utils import buttons


def _texts(rows):
    return [[button.text for button in row] for row in rows]


class TestFilas:
    @pytest.mark.parametrize("given", [
        lambda a, b: [[a, b]], lambda a, b: [a, b], lambda a, b: ((a, b),),
        lambda a, b: types.ReplyInlineMarkup([types.KeyboardInlineButtonRow([a, b])]),
    ], ids=["matriz", "fila", "tuplas", "teclado"])
    def test_se_escriban_como_se_escriban(self, given):
        row = [Button.inline("a", data=b"1"), Button.inline("b", data=b"2")]

        assert _texts(buttons.rows_of(given(*row))) == [["a", "b"]]

    def test_uno_suelto_y_ninguno(self):
        assert _texts(buttons.rows_of(Button.inline("a", data=b"1"))) == [["a"]]
        assert buttons.rows_of(None) == buttons.rows_of([]) == []

    def test_solo_van_dentro_los_que_contestan_al_bot(self):
        assert buttons.go_inside([[Button.inline("a", data=b"1")]])
        assert not buttons.go_inside([[Button.url("a", "https://a.b")]])
        assert not buttons.go_inside([])

    def test_una_fila_en_la_que_no_caben_se_parte(self):
        """Dentro de un mensaje los botones son más estrechos, y un texto largo
        se cortaba."""
        short, long = Button.inline("⬅️", data=b"1"), Button.inline("🧰 Un texto que no cabe a medias", data=b"2")

        assert _texts(buttons.fit_row([short, short, short])) == [["⬅️"] * 3]
        assert _texts(buttons.fit_row([short, long])) == [["⬅️"], [long.text]]

    def test_volver_y_cerrar_caben_en_una_fila_en_los_dos_idiomas(self, config_dir):
        import settings

        for language in ("ES", "EN"):
            settings.put("language", language)
            assert len(buttons.fit_row(buttons.leave_row("x"))) == 1


class TestHtml:
    def test_el_color_dice_lo_que_hace(self):
        html = buttons.keyboard_html([
            [Button.inline("Eliminar", data=b"d", style=buttons.DELETE)],
            [buttons.option("Elegido", True, b"e"), buttons.option("Otro", False, b"o")],
        ])

        assert problems_of(html) == []
        assert '<tg-button type="callback_data" style="danger" data="d">Eliminar</tg-button>' in html
        assert '<tg-button type="callback_data" style="success" data="e">Elegido</tg-button>' in html
        assert '<tg-button type="callback_data" data="o">Otro</tg-button>' in html

    def test_la_flecha_que_no_lleva_a_ningun_sitio_se_ve_apagada(self):
        assert buttons.keyboard_html([[Button.inline("⬅️", data=buttons.NOOP)]]) == (
            '<tg-button-row><tg-button type="disabled">⬅️</tg-button></tg-button-row>')

    def test_un_listado_es_una_tabla_que_se_abre_por_el_nombre(self):
        html = buttons.keyboard_html([
            buttons.opened_row("📁", "Series", "2 GB", "fm:o:m1"),
            buttons.opened_row("🎬", "Una.Peli.mkv", "1 GB", "fileact:m2", note="📁 Cine"),
            buttons.leave_row("home:main"),
        ])

        assert problems_of(html) == []
        assert html.count("<table") == 1 and html.count("<tr>") == 2 and html.count("<tg-button-row>") == 1
        assert '<tg-button type="callback_data" style="link" data="fileact:m2">Una Peli.mkv</tg-button><br><i>📁 Cine</i>' in html

    def test_la_misma_fila_en_un_mensaje_normal_es_un_boton(self):
        [button] = buttons.opened_row("🎬", "Una.Peli.mkv", "1 GB", "fileact:m2", note="📁 Cine")

        assert button.text == "🎬 Una.Peli.mkv · 1 GB · 📁 Cine" and button.type.data == b"fileact:m2"

    def test_los_nombres_no_pueden_meter_etiquetas(self):
        html = buttons.keyboard_html([buttons.opened_row("📄", '"><b>&', "1 B", "x:1"),
                                      [Button.inline("<h3>a</h3>", data=b"y")]])

        assert problems_of(html) == [] and not re.search(r"<(b|h3)>", html)


@pytest.mark.parametrize("name, shown", [
    ("Mad.Men.S01E02.720p.mkv", "Mad Men S01E02 720p.mkv"),
    ("Peli.5.1.2026.12.01.mkv", "Peli 5.1 2026.12.01.mkv"),
    ("copia_de_seguridad.zip", "copia de seguridad.zip"),
    ("Ya tiene.espacios.mkv", "Ya tiene.espacios.mkv"),
    ("Serie.Completa", "Serie Completa"),
    ("...", "..."),
])
def test_un_nombre_con_puntos_se_lee_con_espacios(name, shown):
    """Sin ellos no tiene por dónde partirse, y ensancha la tabla entera."""
    assert buttons.spaced_name(name) == shown
