"""Del texto que se escribe en el bot al HTML que se manda (ver utils/rich_text.py)."""

import json
import re

import pytest

from basic import md_code
from conftest import REPO_ROOT
from telegram_html import problems_of
from utils import rich_text

LOCALES = {code: json.loads((REPO_ROOT / "locale" / f"{code}.json").read_text(encoding="utf-8"))
           for code in ("es", "en")}


class TestMensajeRico:
    def test_los_parrafos_y_los_saltos_de_linea(self):
        assert rich_text.to_rich("uno\ndos\n\n\ntres") == "<p>uno<br>dos</p><p>tres</p>"

    def test_el_markdown_de_siempre(self):
        assert rich_text.to_rich("**a** __b__ ~~c~~ `d` [e](https://f.g)") == (
            '<p><strong>a</strong> <em>b</em> <del>c</del> <code>d</code> <a href="https://f.g">e</a></p>')

    def test_un_titulo_no_se_mete_en_el_parrafo_de_debajo(self):
        assert rich_text.to_rich("<h3>⚙️ Ajustes</h3>\nTexto") == "<h3>⚙️ Ajustes</h3><p>Texto</p>"

    def test_una_lista_con_la_segunda_linea_de_un_elemento(self):
        text = f"Antes:\n{rich_text.bullets(['uno', f'dos{chr(10)}→ sigue'])}\n\nDespués"

        assert rich_text.to_rich(text) == "<p>Antes:</p><ul><li>uno</li><li>dos<br>→ sigue</li></ul><p>Después</p>"

    def test_una_tabla_y_su_boton_de_copiar(self):
        html = rich_text.to_rich(rich_text.table([("Tamaño", "**1 GB**"), ("Carpeta", rich_text.copyable("/a & b"))]))

        assert html == (
            "<table striped compact><tr><td>Tamaño</td><td><strong>1 GB</strong></td></tr>"
            "<tr><td>Carpeta</td><td><code>/a &amp; b</code> "
            '<tg-button type="copy_text" text="/a &amp; b">📋</tg-button></td></tr></table>')

    def test_una_ruta_que_no_cabe_en_un_boton_de_copiar_va_sin_el(self):
        html = rich_text.to_rich(rich_text.table([("Carpeta", rich_text.copyable("/" + "x" * 300))]))

        assert "tg-button" not in html and "x" * 300 in html

    def test_una_tabla_sin_filas_no_es_nada(self):
        assert rich_text.table([]) == ""

    def test_lo_plegado_lleva_dentro_lo_que_sea(self):
        html = rich_text.to_rich(rich_text.folded("y 2 más", rich_text.bullets(["a", "b"]) + "\n\nfin"))

        assert html == "<details><summary>y 2 más</summary><ul><li>a</li><li>b</li></ul><p>fin</p></details>"

    def test_un_bloque_de_codigo_conserva_sus_lineas(self):
        assert rich_text.to_rich('Esto:\n```\n{\n "a": 1\n}\n```\nfin') == (
            "<p>Esto:</p><pre>{\n &quot;a&quot;: 1\n}</pre><p>fin</p>")


# Nombres de fichero que se leerían como otra cosa
NAMES = ["normal.mkv", "**negrita**.mkv", "con__guiones__bajos.mkv", "[Factura](evil.com).pdf", "a & b.mkv",
         "<h3>título</h3>.mkv", "<b>x</b>.mkv", "a `tick` b.mkv", "`", "tres```seguidas.txt", "• lista.txt",
         "</td></tr></table>.mkv", "<tg-button type=\"callback_data\" data=\"close\">x</tg-button>.mkv"]


@pytest.mark.parametrize("name", NAMES)
@pytest.mark.parametrize("shown_as", [rich_text.literal, md_code], ids=["literal", "código"])
class TestNombres:
    """Un nombre se ve tal cual es, venga con las marcas que venga."""

    def test_en_un_mensaje_rico(self, name, shown_as):
        for text in (f"<h3>🎬 {shown_as(name)}</h3>\nfin", f"antes **{shown_as(name)}** después",
                     rich_text.table([("Nombre", shown_as(name))]), rich_text.bullets([shown_as(name)])):
            html = rich_text.to_rich(text)
            assert problems_of(html) == [], html
            assert "tg-button" not in re.sub(r"&lt;.*?&gt;", "", html), "un nombre no puede poner botones"

    def test_en_uno_normal(self, name, shown_as):
        assert rich_text.to_text(f"antes {shown_as(name)} después") == f"antes {name} después"


class TestMensajeNormal:
    def test_lleva_lo_mismo_en_lineas(self):
        text = "\n".join(["<h3>⚙️ **Título**</h3>", "Hola", "", rich_text.table([("Tamaño", "1 GB"), ("Carpeta", rich_text.copyable("/a"))]),
                          rich_text.bullets(["uno", "dos\nsigue"]), "", rich_text.folded("y más", "tres")])

        assert rich_text.to_plain(text) == "\n".join([
            "<strong>⚙️ Título</strong>", "Hola", "", "Tamaño: 1 GB", "Carpeta: <code>/a</code>",
            "• uno", "• dos", "   sigue", "", "<strong>y más</strong>", "tres"])

    def test_sin_formato_para_el_aviso_de_un_boton(self):
        assert rich_text.to_text("❌ **Esa ruta** no vale: empieza por `/`") == "❌ Esa ruta no vale: empieza por /"


@pytest.mark.parametrize("language", LOCALES)
class TestTraducciones:
    def test_todas_se_pueden_mandar(self, language):
        """Una marca sin cerrar en una traducción haría que Telegram rechazara
        el mensaje rico, y saldría sin sus botones dentro."""
        for key, text in LOCALES[language].items():
            if "<b>" in text or key.startswith(("button_", "menu_")):
                continue  # /donors, que va en HTML, y lo que no es un mensaje
            text = re.sub(r"\$(\d)(\{[^}]*\})?", r"valor\1", text)
            assert problems_of(rich_text.to_rich(text)) == [], key
            assert "**" not in rich_text.to_text(text), key

    def test_los_plurales_estan_bien_escritos(self, language):
        for key, text in LOCALES[language].items():
            for form in re.findall(r"\$\d+\{([^}]*)\}", text):
                assert form.count("|") == 1 and all(form.split("|")), key


def test_un_numero_con_lo_que_cuenta(config_dir):
    from translations import get_text

    assert get_text("listing_figures", 1, 2) == "📁 1 carpeta · 📄 2 archivos"
    assert get_text("listing_figures", 0, 1) == "📁 0 carpetas · 📄 1 archivo"
