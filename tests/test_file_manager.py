"""La operativa de archivos desde Telegram: el selector de carpetas, /manage
con carpetas, mover, renombrar todo, las acciones sobre un listado, /find, lo
que se hace con una descarga recién llegada y sus ajustes."""

import os

import pytest

import config
import folders
import settings
from button_data import button_data
from conftest import ButtonPress, TextMessage, buttons_of, shown_text
from utils.buttons import OpenedRow

CALLBACK_DATA_LIMIT = 64


def _touch(path, size=4):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(b"\0" * size)
    return path


@pytest.fixture
def press(library, run_async):
    """Pulsa un botón por su callback data, en el handler que le toca."""
    handlers = {b"pk": library.picker.handle_picker, b"fm": library.files.handle_files_callback,
                b"arr": library.arrivals.handle_arrival_callback, b"cfg": library.settings.handle_settings_callback,
                b"fileact": library.manage.handle_file_action, b"rename": library.manage.handle_rename_file,
                b"home": library.home.handle_home, b"goto": library.pages.handle_goto,
                b"noop": library.pages.handle_noop, b"delete": library.manage.handle_delete_file,
                b"confirmdelete": library.manage.handle_confirm_delete}

    def do(data, **kwargs):
        event = ButtonPress(data, **kwargs)
        run_async(handlers[data.split(b":")[0]](event))
        return event
    return do


@pytest.fixture
def tap(press, sent_messages):
    """Pulsa, del último mensaje con botones, el que lleva ese texto."""
    def do(label):
        matches = [data for text, data in buttons_of(sent_messages) if label in text]
        assert matches, f"no hay ningún botón con {label!r}: {[t for t, _ in buttons_of(sent_messages)]}"
        return press(matches[0])
    return do


@pytest.fixture
def write(library, run_async):
    """El admin escribe un texto: lo atiende quien lo esté esperando."""
    def do(text, **kwargs):
        message = TextMessage(text, **kwargs)
        if not library.inputs.is_input_answer(message):
            return False
        run_async(library.inputs.handle_input(message))
        return True
    return do


@pytest.fixture
def choose(tap):
    """Entra en esas carpetas del selector, una detrás de otra, y elige la última."""
    def do(*names):
        for name in names:
            tap(name)
        return tap("✅")
    return do


def _last(sent_messages):
    return sent_messages[-1][1]


def _back(library, sent_messages):
    """A dónde lleva el «Volver» del último mensaje."""
    return [data for text, data in buttons_of(sent_messages) if text == library.manage.get_text("button_back")]


def _up(library, sent_messages):
    """A dónde lleva la fila «..»."""
    return [data for text, data in buttons_of(sent_messages) if text.startswith("📁 .. (")]


def _register(library, path):
    return library.state.register_manage_action(path).encode()


class TestSelector:
    def _open(self, library, run_async, chosen, **kwargs):
        async def on_choose(event, picker, path):
            chosen.append(path)

        async def on_leave(event, picker):
            chosen.append(None)

        library.picker.register("test", on_choose, on_leave)
        picker_id = library.picker.open_picker("test", "¿Dónde?", **kwargs)
        run_async(library.picker.show(ButtonPress(b"x:1"), picker_id))
        return picker_id

    def _labels(self, sent_messages):
        return [text for text, _ in buttons_of(sent_messages)]

    def test_empieza_por_las_favoritas_y_los_volumenes(self, library, run_async, sent_messages):
        """Todo lo montado, sea o no de descarga. Lo que está dentro de otra
        carpeta solo sale aquí si es favorita: a lo demás se llega entrando."""
        folders.add_favorite(os.path.join(library.media, "Series"))
        folders.set_kind_folder("photo", os.path.join(library.base, "Fotos"))
        _touch(os.path.join(library.video, "peli.mkv"))
        _touch(os.path.join(library.video, ".oculto"))

        self._open(library, run_async, [])

        name = library.picker.shorten_path
        assert self._labels(sent_messages) == [
            f"⭐ {name(os.path.join(library.media, 'Series'))} · 0 elementos",
            f"📂 {name(library.base)} · 1 elemento",
            f"📂 {name(library.video)} · 1 elemento",
            f"📂 {name(library.media)} · 1 elemento",
            "📝 Escribir ruta", "◀️ Volver", "❌ Cerrar",
        ]
        assert library.picker.get_text("picker_enter") in _last(sent_messages)
        assert all(len(data) <= CALLBACK_DATA_LIMIT for _, data in buttons_of(sent_messages))

    def test_las_carpetas_van_en_una_tabla_como_en_manage(self, library, run_async):
        os.makedirs(os.path.join(library.base, "Series"))
        picker_id = library.picker.open_picker("test", "¿Dónde?")
        _, start = library.picker.build(picker_id)
        library.state.pickers[picker_id]["current"] = library.base
        _, opened = library.picker.build(picker_id)

        assert [isinstance(row, OpenedRow) for row in start] == [True, True, True, False, False]
        # «..» y la subcarpeta; luego elegir, crear o escribir, y salir
        assert [isinstance(row, OpenedRow) for row in opened] == [True, True, False, False, False]

    def test_tocar_una_carpeta_entra_y_se_elige_con_su_boton(self, library, run_async, sent_messages, tap):
        """Tocar la de descargas movía a su raíz, que rara vez es a donde se quiere."""
        os.makedirs(os.path.join(library.video, "Cine"))
        chosen = []
        self._open(library, run_async, chosen)

        tap("video")
        assert chosen == [] and "📁 Cine · 0 elementos" in self._labels(sent_messages)
        tap("Cine")
        tap("✅")

        assert chosen == [os.path.join(library.video, "Cine")] and library.state.pickers == {}

    def test_con_una_sola_carpeta_se_empieza_dentro(self, library, run_async, sent_messages, tap, volumes):
        """Como /manage: una lista con una sola carpeta era un paso de más."""
        volumes.clear()
        folders.apply()
        os.makedirs(os.path.join(library.base, "Series"))
        chosen = []
        self._open(library, run_async, chosen, suggested=[os.path.join(library.base, "Series", "Mad Men")])

        assert f"`{library.base}`" in _last(sent_messages)
        labels = self._labels(sent_messages)
        assert labels[0].startswith("✨") and labels[1] == "📁 Series · 0 elementos"
        assert not any(".." in label for label in labels), "encima no hay nada"
        tap("📁 Series")
        assert self._labels(sent_messages)[0] == "📁 .. (base)"
        tap("..")
        tap("◀️")

        assert chosen == [None]

    def test_lo_que_propone_el_bot_se_elige_de_un_toque_y_solo_sale_al_empezar(
        self, library, run_async, sent_messages, tap
    ):
        show = os.path.join(library.video, "Mad Men")
        os.makedirs(show)
        chosen = []
        self._open(library, run_async, chosen, suggested=[show, library.base], hint="Mira", exclude=[library.base])
        assert "Mira" in _last(sent_messages)
        assert sum(label.startswith("✨") for label in self._labels(sent_messages)) == 1, "en la otra ya está"

        tap("/video ·")
        assert "Mira" not in _last(sent_messages)
        assert not any(label.startswith("✨") for label in self._labels(sent_messages))
        tap("..")
        tap("✨")

        assert chosen == [show]

    def test_una_propuesta_que_aun_no_existe_lo_dice_y_se_crea_al_elegirla(self, library, run_async, tap):
        season = os.path.join(library.video, "Mad Men", "T2")
        chosen = []
        self._open(library, run_async, chosen, suggested=[season])

        tap(library.picker.get_text("picker_new_folder", "").strip())

        assert chosen == [season] and os.path.isdir(season)

    @pytest.mark.parametrize("button", ["✨", "✅"])
    def test_un_doble_toque_elige_una_vez_y_no_dice_nada_mas(
        self, library, run_async, press, tap, sent_messages, monkeypatch, button
    ):
        chosen = []
        self._open(library, run_async, chosen, suggested=[library.media])
        if button == "✅":
            tap("video")
        answers = []

        async def answer(event, *args, **kwargs):
            answers.append(args)

        monkeypatch.setattr(library.picker, "safe_answer", answer)
        data = next(data for text, data in buttons_of(sent_messages) if text.startswith(button))

        press(data)
        press(data)

        assert len(chosen) == 1
        assert answers == [(), ()], "el segundo toque no puede decir que ha caducado"

    def test_se_sube_carpeta_a_carpeta_hasta_la_lista(self, library, run_async, sent_messages, tap):
        """También desde una favorita, que es un atajo a una de dentro."""
        series = os.path.join(library.media, "Series")
        os.makedirs(os.path.join(series, "Mad Men"))
        folders.add_favorite(series)
        self._open(library, run_async, [])
        tap("⭐")
        tap("Mad Men")

        shown = []
        while any(".." in label for label in self._labels(sent_messages)):
            shown.append(self._labels(sent_messages)[0])
            tap("..")

        assert shown == ["📁 .. (Series)", "📁 .. (media)", "📁 .. (todas)"]
        assert library.picker.get_text("picker_enter") in _last(sent_messages)

    def test_al_subir_se_vuelve_a_la_pagina_en_la_que_se_estaba(self, library, run_async, sent_messages, tap):
        for index in range(15):
            os.makedirs(os.path.join(library.base, f"c{index:02d}"))
        self._open(library, run_async, [])
        tap("base")
        tap("➡️")
        tap("c12")
        tap("..")

        assert "2/2" in self._labels(sent_messages) and "📁 c12 · 0 elementos" in self._labels(sent_messages)

    def test_volver_deja_de_elegir_desde_cualquier_carpeta(self, library, run_async, tap):
        """Como en /manage: a la de encima se va por «..»."""
        chosen = []
        self._open(library, run_async, chosen)
        tap("video")
        tap("◀️")

        assert chosen == [None] and library.state.pickers == {}

    def test_un_toque_de_otra_pantalla_no_entra_ni_elige(self, library, run_async, sent_messages, tap, press):
        """Los botones señalan por posición: el segundo toque de un doble toque
        llegaba con otra lista a la vista, y entraba (o elegía) otra carpeta."""
        os.makedirs(os.path.join(library.base, "A", "dentro"))
        chosen = []
        picker_id = self._open(library, run_async, chosen)
        tap("base")
        found = {text[0]: data for text, data in buttons_of(sent_messages) if text.startswith(("📁 A", "✅"))}

        press(found["📁"])
        press(found["📁"])
        press(found["✅"])

        assert library.state.pickers[picker_id]["current"] == os.path.join(library.base, "A")
        assert chosen == [], "elegía la de ahora, y no la que se tocó"

    def test_no_deja_elegir_la_carpeta_donde_ya_esta_pero_si_entrar(
        self, library, run_async, sent_messages, tap, press
    ):
        os.makedirs(os.path.join(library.base, "Series"))
        chosen = []
        picker_id = self._open(library, run_async, chosen, exclude=[library.base])
        tap("base")

        assert library.picker.get_text("picker_already_here") in _last(sent_messages)
        assert not any("✅" in label for label in self._labels(sent_messages))
        press(f"pk:{picker_id}:ok:{library.state.pickers[picker_id]['screen']}".encode())
        assert chosen == []
        tap("Series")
        tap("✅")
        assert chosen == [os.path.join(library.base, "Series")]

    def test_una_carpeta_borrada_mientras_tanto_se_crea_al_elegirla(self, library, run_async, sent_messages, tap):
        folder = os.path.join(library.base, "Series")
        os.makedirs(folder)
        chosen = []
        self._open(library, run_async, chosen)
        tap("base")
        os.rmdir(folder)
        tap("Series")

        assert library.picker.get_text("picker_will_create") in _last(sent_messages)
        tap("✅")
        assert chosen == [folder] and os.path.isdir(folder)

    def test_crear_una_carpeta_escribiendo_su_nombre(self, library, run_async, sent_messages, tap, write):
        chosen = []
        self._open(library, run_async, chosen)
        tap("media")
        tap("➕")

        assert write("Series nuevas")
        assert f"`{os.path.join(library.media, 'Series nuevas')}`" in _last(sent_messages)
        tap("✅")

        assert chosen == [os.path.join(library.media, "Series nuevas")]
        assert os.path.isdir(chosen[0])

    def test_escribir_una_ruta_la_elige_desde_cualquier_carpeta(self, library, run_async, tap, write):
        chosen = []
        self._open(library, run_async, chosen)
        tap("video")
        tap("📝")

        assert write(os.path.join(library.media, "Cine"))

        assert chosen == [os.path.join(library.media, "Cine")] and os.path.isdir(chosen[0])

    def test_una_ruta_escrita_fuera_de_un_volumen_se_rechaza_y_se_puede_corregir(
        self, library, run_async, sent_messages, tap, write
    ):
        chosen = []
        self._open(library, run_async, chosen)
        tap("📝")

        assert write(os.path.join(library.outside, "x"))
        assert library.picker.get_text("folder_error_outside") in _last(sent_messages)
        assert not os.path.exists(os.path.join(library.outside, "x"))
        assert chosen == []

        assert write(library.media)
        assert chosen == [library.media]

    @pytest.mark.parametrize("how", ["botón", "texto"])
    def test_cancelar_la_ruta_vuelve_al_selector(self, library, run_async, sent_messages, tap, write, how):
        chosen = []
        self._open(library, run_async, chosen)
        tap("video")
        before = _last(sent_messages)
        tap("📝")

        if how == "botón":
            tap("❌")
        else:
            assert write("cancelar")

        assert _last(sent_messages) == before and chosen == []
        assert not write("/downloads"), "ya no se espera ninguna ruta"

    def test_un_selector_de_antes_de_reiniciar_no_hace_nada(self, library, press, sent_messages):
        press(b"pk:p999:ok")
        assert sent_messages == []

    def test_muchas_subcarpetas_van_por_paginas(self, library, run_async, sent_messages, tap, write):
        for index in range(25):
            os.makedirs(os.path.join(library.base, f"c{index:02d}"))
        self._open(library, run_async, [])
        tap("base")

        labels = self._labels(sent_messages)
        assert "1/3" in labels and sum(label.startswith("📁 c") for label in labels) == library.picker.PAGE_SIZE
        tap("➡️")
        assert "📁 c10 · 0 elementos" in self._labels(sent_messages)
        # Y a cualquiera, escribiendo su número
        tap("2/3")
        assert write("3")
        assert "📁 c20 · 0 elementos" in self._labels(sent_messages)


class TestTextoPedido:
    def test_solo_vale_en_su_chat_y_no_los_comandos_ni_los_enlaces(self, library):
        library.inputs.ask(ButtonPress(b"x:1", message_id=7), "template", kind="movie")

        assert library.inputs.is_input_answer(TextMessage("{titulo}"))
        assert library.inputs.is_input_answer(TextMessage("/downloads/Series"))
        assert not library.inputs.is_input_answer(TextMessage("/list"))
        assert not library.inputs.is_input_answer(TextMessage("/find@bot casa"))
        assert not library.inputs.is_input_answer(TextMessage("https://ejemplo.com/x"))
        assert not library.inputs.is_input_answer(TextMessage("hola", chat_id=77))
        assert not library.inputs.is_input_answer(TextMessage("hola", sender_id=5))

    def test_en_un_grupo_solo_vale_citando_el_mensaje(self, library):
        library.inputs.ask(ButtonPress(b"x:1", message_id=7), "template", kind="movie")

        assert not library.inputs.is_input_answer(TextMessage("hola", is_private=False))
        assert library.inputs.is_input_answer(TextMessage("hola", is_private=False, reply_to_msg_id=7))

    def test_caduca_salvo_que_se_cite(self, library, monkeypatch):
        library.inputs.ask(ButtonPress(b"x:1", message_id=7), "template", kind="movie")
        clock = library.inputs.time.monotonic()
        monkeypatch.setattr(library.inputs.time, "monotonic", lambda: clock + library.inputs.INPUT_TIMEOUT + 1)

        assert not library.inputs.is_input_answer(TextMessage("hola"))
        assert library.inputs.is_input_answer(TextMessage("hola", reply_to_msg_id=7))

    def test_pedir_un_texto_olvida_el_renombrado_a_medias_y_al_reves(self, library, press):
        target = _touch(os.path.join(library.base, "a.txt"))
        file_id = _register(library, target)
        press(b"rename:" + file_id)
        assert library.state.pending_renames

        library.inputs.ask(ButtonPress(b"x:1"), "template", kind="movie")
        assert not library.state.pending_renames

        press(b"rename:" + file_id)
        assert not library.state.pending_inputs


class TestCarpetasEnManage:
    def test_una_carpeta_se_abre_y_ensena_lo_que_lleva(self, library, press, sent_messages):
        folder = os.path.join(library.base, "Serie")
        _touch(os.path.join(folder, "b.mkv"))
        os.makedirs(os.path.join(folder, "Extras"))
        _touch(os.path.join(folder, ".oculto"))

        press(b"fm:o:" + _register(library, folder))

        assert f"`{folder}`" in _last(sent_messages)
        buttons = buttons_of(sent_messages)
        # Las carpetas, las primeras
        assert [text for text, _ in buttons[1:3]] == ["📁 Extras · 0 B", "🎬 b.mkv · 4 B"]
        assert buttons[1][1].startswith(b"fm:o:") and buttons[2][1].startswith(b"fileact:")
        # Subir desde una carpeta que cuelga de descargas lleva a la de descargas
        assert _up(library, sent_messages) == [b"fm:o:" + _register(library, library.base)]
        assert all(len(data) <= CALLBACK_DATA_LIMIT for _, data in buttons)

    def test_desde_dentro_se_vuelve_a_la_carpeta_de_encima(self, library, press, sent_messages):
        inner = os.path.join(library.base, "Serie", "T1")
        target = _touch(os.path.join(inner, "01.mkv"))

        press(b"fileact:" + _register(library, target))
        assert _back(library, sent_messages) == [b"fm:o:" + _register(library, inner)]

        press(b"fm:o:" + _register(library, inner))
        assert _up(library, sent_messages) == [b"fm:o:" + _register(library, os.path.join(library.base, "Serie"))]
        # La primera, como en cualquier explorador. «Subir a …» parecía subir un
        # archivo a esa carpeta
        assert buttons_of(sent_messages)[0][0] == "📁 .. (Serie)"

    def test_una_carpeta_vacia_lo_dice(self, library, press, sent_messages):
        folder = os.path.join(library.base, "Vacía")
        os.makedirs(folder)

        press(b"fm:o:" + _register(library, folder))

        assert library.files.get_text("folder_empty") in _last(sent_messages)
        assert not any(data.startswith(b"fm:ma:") for _, data in buttons_of(sent_messages))

    def test_una_carpeta_larga_va_por_paginas(self, library, press, sent_messages):
        folder = os.path.join(library.base, "Muchos")
        for index in range(45):
            _touch(os.path.join(folder, f"f{index:02d}.txt"))
        file_id = _register(library, folder)

        press(b"fm:o:" + file_id + b":4")

        labels = [text for text, _ in buttons_of(sent_messages)]
        # «..» va la primera también en las demás páginas
        assert labels[:2] == ["📁 .. (base)", "📚 f40.txt · 4 B"] and "5/5" in labels
        assert library.files.get_text("listing_page", 5, 5) in _last(sent_messages)
        assert b"fm:o:" + file_id + b":3" in [data for _, data in buttons_of(sent_messages)]

    def test_se_puede_ir_a_una_pagina_escribiendo_su_numero(self, library, press, tap, write, sent_messages):
        folder = os.path.join(library.base, "Muchos")
        for index in range(45):
            _touch(os.path.join(folder, f"f{index:02d}.txt"))
        press(b"fm:o:" + _register(library, folder))

        tap("1/5")
        assert library.pages.get_text("goto_page_ask", 5) in _last(sent_messages)
        for wrong in ("0", "6", "dos", "²"):
            assert write(wrong)
            assert library.pages.get_text("goto_page_invalid", 5) in _last(sent_messages)
        assert write("3")

        assert buttons_of(sent_messages)[1][0] == "📚 f20.txt · 4 B"
        # Y al cancelar, a la que se estaba viendo
        tap("3/5")
        tap("❌")
        assert buttons_of(sent_messages)[1][0] == "📚 f20.txt · 4 B"
        tap("3/5")
        assert write("cancelar")
        assert buttons_of(sent_messages)[1][0] == "📚 f20.txt · 4 B"

    def test_las_flechas_que_no_llevan_a_ningun_sitio_no_hacen_nada(self, library, press, sent_messages):
        press(b"noop")
        assert sent_messages == []

    def test_volver_a_la_carpeta_de_encima_es_a_la_pagina_en_la_que_se_estaba(self, library, press, sent_messages):
        for index in range(25):
            os.makedirs(os.path.join(library.base, f"c{index:02d}"))
        base = _register(library, library.base)

        press(b"fm:o:" + base + b":2")
        press(b"fm:o:" + _register(library, os.path.join(library.base, "c24")))

        assert _up(library, sent_messages) == [b"fm:o:" + base + b":2"]

    def test_nueva_carpeta_desde_la_que_esta_abierta(self, library, press, tap, write, sent_messages):
        """Para crear una carpeta había que pasar por «Mover» o por los ajustes."""
        _touch(os.path.join(library.base, "peli.mkv"))
        press(b"fm:o:" + _register(library, library.base))

        tap("➕")
        assert library.files.get_text("manage_new_folder_ask", library.base) in _last(sent_messages)
        # Un nombre que no vale se dice, y se sigue esperando otro
        assert write("a/b")
        assert library.files.get_text("rename_invalid_chars") in _last(sent_messages)
        assert write("Pantera Rosa")

        assert os.path.isdir(os.path.join(library.base, "Pantera Rosa"))
        # De vuelta en la carpeta, con la nueva ya dentro
        assert any("📁 Pantera Rosa" in text for text, _ in buttons_of(sent_messages))
        assert not write("otra"), "ya no se espera ningún nombre"

    def test_nueva_carpeta_no_pisa_una_que_ya_existe(self, library, press, tap, write, sent_messages):
        os.makedirs(os.path.join(library.base, "Series"))
        press(b"fm:o:" + _register(library, library.base))

        tap("➕")
        assert write("Series")

        assert library.files.get_text("rename_already_exists", "Series") in _last(sent_messages)

    def test_la_carpeta_nueva_sale_en_la_pagina_que_se_ensena(self, library, press, tap, write, sent_messages):
        for index in range(15):
            os.makedirs(os.path.join(library.base, f"c{index:02d}"))
        press(b"fm:o:" + _register(library, library.base))

        tap("➕")
        assert write("Zeta")

        assert any("📁 Zeta" in text for text, _ in buttons_of(sent_messages))

    def test_lo_que_ya_no_existe(self, library, press, sent_messages):
        press(b"fm:o:m999_1")
        assert library.files.get_text("error_item_not_found") in _last(sent_messages)


class TestMoverDesdeManage:
    def test_elegir_carpeta_y_mover(self, library, press, choose, sent_messages):
        target = _touch(os.path.join(library.base, "peli.mkv"))
        file_id = _register(library, target)

        press(b"fm:mv:" + file_id)
        choose("video")

        moved = os.path.join(library.video, "peli.mkv")
        assert os.path.isfile(moved) and not os.path.exists(target)
        assert "peli.mkv" in _last(sent_messages) and f"`{library.video}`" in _last(sent_messages)
        # Se vuelve a su ficha, que ya es la de la ruta nueva
        assert _back(library, sent_messages) == [b"fileact:" + file_id]
        assert library.state.pending_file_actions[file_id.decode()] == moved

    def test_cancelar_vuelve_a_las_acciones_sin_mover(self, library, press, tap, sent_messages):
        target = _touch(os.path.join(library.base, "peli.mkv"))
        press(b"fm:mv:" + _register(library, target))

        tap("◀️")

        assert os.path.exists(target)
        assert any(data.startswith(b"rename:") for _, data in buttons_of(sent_messages))

    def test_una_carpeta_no_se_ofrece_como_destino_de_si_misma(self, library, press, tap, sent_messages):
        moving = os.path.join(library.base, "Serie")
        for name in ("Serie", "Otra"):
            os.makedirs(os.path.join(library.base, name))
        press(b"fm:mv:" + _register(library, moving))
        tap("base")

        assert [text for text, _ in buttons_of(sent_messages)][:2] == ["📁 .. (todas)", "📁 Otra · 0 elementos"]

    def test_si_ya_hay_uno_igual_no_lo_pisa_y_lo_dice(self, library, press, choose, sent_messages):
        target = _touch(os.path.join(library.base, "peli.mkv"), size=1)
        _touch(os.path.join(library.video, "peli.mkv"), size=9)
        press(b"fm:mv:" + _register(library, target))

        choose("video")

        assert library.files.get_text("move_error_exists", "peli.mkv") in _last(sent_messages)
        assert os.path.getsize(os.path.join(library.video, "peli.mkv")) == 9 and os.path.exists(target)

    def test_un_episodio_lleva_delante_la_carpeta_de_su_serie(self, library, press, sent_messages):
        show = os.path.join(library.video, "Chicago Fire")
        _touch(os.path.join(show, "14x03 - Chicago Fire.mkv"))
        target = _touch(os.path.join(library.base, "Chicago.Fire.S14E04.mkv"))

        press(b"fm:mv:" + _register(library, target))

        assert buttons_of(sent_messages)[0][0] == f"✨ {library.picker.shorten_path(show)}"
        assert library.files.get_text("move_series_hint") in _last(sent_messages)

    def test_con_las_series_desactivadas_no_la_propone(self, library, press, sent_messages):
        settings.put("series.suggest", False)
        _touch(os.path.join(library.video, "Chicago Fire", "14x03 - Chicago Fire.mkv"))
        target = _touch(os.path.join(library.base, "Chicago.Fire.S14E04.mkv"))

        press(b"fm:mv:" + _register(library, target))

        assert not any(text.startswith("✨") for text, _ in buttons_of(sent_messages))


class TestRenombrarConLaSugerencia:
    def test_la_ficha_la_ofrece_y_un_toque_la_aplica(self, library, press, tap, sent_messages):
        target = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.BluRay.mkv"))
        _touch(os.path.join(library.base, "The.Matrix.1999.1080p.BluRay.srt"))
        file_id = _register(library, target)

        press(b"fileact:" + file_id)
        assert "`The Matrix (1999) - 1080p.mkv`" in _last(sent_messages)
        assert library.manage.get_text("rename_subtitles_too", 1) in _last(sent_messages)
        tap("🪄")

        assert sorted(os.listdir(library.base)) == ["The Matrix (1999) - 1080p.mkv", "The Matrix (1999) - 1080p.srt"]
        assert library.manage.get_text("rename_done_subtitles", 1) in _last(sent_messages)
        assert library.state.pending_file_actions[file_id.decode()].endswith("The Matrix (1999) - 1080p.mkv")
        # Se vuelve a la ficha, que ya no tiene nada que sugerir
        tap("◀️")
        assert not any("🪄" in text for text, _ in buttons_of(sent_messages))

    def test_sin_sugerencia_no_hay_boton(self, library, press, sent_messages):
        press(b"fileact:" + _register(library, _touch(os.path.join(library.base, "notas.txt"))))
        assert not any("🪄" in text for text, _ in buttons_of(sent_messages))

    def test_si_el_nombre_ya_existe_no_pisa(self, library, press, sent_messages):
        target = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.BluRay.mkv"), size=1)
        _touch(os.path.join(library.base, "The Matrix (1999) - 1080p.mkv"), size=9)

        press(b"fm:rs:" + _register(library, target))

        assert library.files.get_text("rename_already_exists", "The Matrix (1999) - 1080p.mkv") in _last(sent_messages)
        assert os.path.exists(target)

    def test_renombrar_a_mano_tambien_se_lleva_los_subtitulos(self, library, press, run_async, sent_messages):
        target = _touch(os.path.join(library.base, "peli.mkv"))
        _touch(os.path.join(library.base, "peli.es.srt"))
        press(b"rename:" + _register(library, target))

        message = TextMessage("Otra.mkv")
        assert library.manage.is_rename_answer(message)
        run_async(library.manage.handle_rename_input(message))

        assert sorted(os.listdir(library.base)) == ["Otra.es.srt", "Otra.mkv"]


class TestRenombrarTodo:
    @pytest.fixture
    def series(self, library):
        top = os.path.join(library.base, "Mad.Men.2007.COMPLETE.1080p.NF.WEB-DL")
        _touch(os.path.join(top, "Mad.Men.2007.S01.1080p", "Mad.Men.S01E01.1080p.mkv"))
        _touch(os.path.join(top, "Mad.Men.2007.S01.1080p", "Mad.Men.S01E02.1080p.mkv"))
        return top

    def test_vista_previa_y_confirmar(self, library, series, press, tap, sent_messages):
        file_id = _register(library, series)

        press(b"fm:ra:" + file_id)
        preview = _last(sent_messages)
        assert "¿Renombrar 2 carpetas y 2 archivos?" in preview
        assert "`Mad Men (2007) - 1080p`" in preview and "`1x01 - Mad Men - 1080p.mkv`" in preview
        assert os.path.isdir(series), "la vista previa no toca nada"
        tap("Confirmar")

        renamed = os.path.join(library.base, "Mad Men (2007) - 1080p")
        assert sorted(os.listdir(os.path.join(renamed, "T1 - Mad Men - 1080p"))) == [
            "1x01 - Mad Men - 1080p.mkv", "1x02 - Mad Men - 1080p.mkv"]
        assert library.files.get_text("rename_all_done", "2 carpetas y 2 archivos") in _last(sent_messages)
        assert library.state.pending_file_actions[file_id.decode()] == renamed

    def test_se_renombra_lo_que_se_enseño_y_no_lo_que_llegue_despues(self, library, series, press, tap):
        press(b"fm:ra:" + _register(library, series))
        late = _touch(os.path.join(series, "Mad.Men.2007.S01.1080p", "Mad.Men.S01E03.1080p.mkv"))

        tap("Confirmar")

        assert os.path.basename(late) in os.listdir(os.path.join(library.base, "Mad Men (2007) - 1080p", "T1 - Mad Men - 1080p"))

    def test_un_doble_toque_no_renombra_dos_veces(self, library, series, press, sent_messages):
        press(b"fm:ra:" + _register(library, series))
        confirm = next(data for _, data in buttons_of(sent_messages) if data.startswith(b"fm:rc:"))
        press(confirm)
        count = len(sent_messages)

        press(confirm)

        assert len(sent_messages) == count

    def test_sin_nada_que_renombrar_lo_dice(self, library, press, sent_messages):
        folder = os.path.join(library.base, "Documentos")
        _touch(os.path.join(folder, "notas.txt"))

        press(b"fm:ra:" + _register(library, folder))

        assert library.files.get_text("rename_all_nothing") in _last(sent_messages)
        assert not any(data.startswith(b"fm:rc:") for _, data in buttons_of(sent_messages))


class TestAccionesConTodos:
    @pytest.fixture
    def folder(self, library):
        path = os.path.join(library.base, "Pendientes")
        for name in ("a.mkv", "b.mkv", "Sub/c.mkv"):
            _touch(os.path.join(path, name), size=10)
        return path

    def test_moverlos_todos(self, library, folder, press, tap, choose, sent_messages):
        ref = _register(library, folder)
        _touch(os.path.join(library.video, "b.mkv"), size=99)

        press(b"fm:ma:" + ref)
        assert library.files.get_text("mass_title", f"📂 `{folder}`", 3) in _last(sent_messages)
        tap("📦")
        choose("video")

        assert sorted(os.listdir(library.video)) == ["Sub", "a.mkv", "b.mkv"]
        assert os.listdir(folder) == ["b.mkv"], "el que chocaba se queda donde estaba"
        assert os.path.getsize(os.path.join(library.video, "b.mkv")) == 99
        assert library.files.get_text("mass_move_done", 2, library.video) in _last(sent_messages)
        assert library.files.get_text("move_error_exists", "b.mkv") in _last(sent_messages)

    def test_borrarlos_pide_confirmar_y_borra_lo_que_se_enseño(self, library, folder, press, tap, sent_messages):
        ref = _register(library, folder)
        press(b"fm:md:" + ref)
        assert "¿Eliminar 3 elementos?" in _last(sent_messages) and "30 B" in _last(sent_messages)
        assert len(os.listdir(folder)) == 3
        late = _touch(os.path.join(folder, "llega_despues.mkv"))

        tap("Sí, eliminar")

        assert os.listdir(folder) == ["llega_despues.mkv"] and os.path.exists(late)
        assert library.files.get_text("mass_delete_done", 3) in _last(sent_messages)

    def test_sin_haber_visto_la_confirmacion_no_se_borra_nada(self, library, folder, press, sent_messages):
        press(b"fm:mdc:" + _register(library, folder))
        assert len(os.listdir(folder)) == 3 and sent_messages == []

    def test_una_confirmacion_caducada_avisa_y_un_doble_toque_no(
        self, library, folder, press, sent_messages, monkeypatch
    ):
        """«Sí, eliminar» de antes de reiniciar el bot no hacía nada ni decía
        por qué. El segundo toque de un doble toque sigue sin decir nada."""
        answers = []

        async def answer(event, *args, **kwargs):
            answers.append((args, kwargs))

        monkeypatch.setattr(library.files, "safe_answer", answer)
        ref = _register(library, folder)

        press(b"fm:mdc:" + ref)
        assert answers == [((library.files.get_text("picker_expired"),), {"alert": True})]
        assert len(os.listdir(folder)) == 3

        press(b"fm:md:" + ref)
        confirm = next(data for _, data in buttons_of(sent_messages) if data.startswith(b"fm:mdc:"))
        press(confirm)
        press(confirm)
        assert answers[-2:] == [((), {}), ((), {})]

    def test_un_aviso_de_llegada_caducado_lo_dice(self, library, press, monkeypatch):
        answers = []

        async def answer(event, *args, **kwargs):
            answers.append((args, kwargs))

        monkeypatch.setattr(library.arrivals, "safe_answer", answer)

        press(b"arr:undo:a1_0000")

        assert answers == [((library.arrivals.get_text("picker_expired"),), {"alert": True})]

    def test_los_ids_cortos_cambian_de_un_arranque_a_otro(self, library, monkeypatch):
        """El contador vuelve a empezar al reiniciar: sin la marca del arranque,
        el botón de un aviso viejo resolvía al aviso nuevo con ese número."""
        first = library.state.short_id("a")
        monkeypatch.setattr(library.state, "_short_seq", 0)
        monkeypatch.setattr(library.state, "_run_token", "ffff")

        assert library.state.short_id("a") != first

    def test_la_confirmacion_de_otro_admin_no_vale(self, library, folder, press, tap, run_async, sent_messages):
        press(b"fm:md:" + _register(library, folder))
        confirm = next(data for _, data in buttons_of(sent_messages) if data.startswith(b"fm:mdc:"))

        other = ButtonPress(confirm, sender_id=4242)
        run_async(library.files.mass_delete_confirmed(other, confirm.decode().rpartition(":")[2]))

        assert len(os.listdir(folder)) == 3
        tap("Sí, eliminar")
        assert os.listdir(folder) == [], "la de quien lo pidió sigue valiendo"

    @pytest.mark.parametrize("opened, confirmed", [(b"fm:md:", "Sí, eliminar"), (b"fm:mr:", "Confirmar")])
    def test_cada_mensaje_confirma_lo_que_ensena_el(self, library, press, sent_messages, opened, confirmed):
        """La confirmación era de la carpeta y no del mensaje: abierta en otro
        cuando ya había más cosas, el «Sí» del primero se las llevaba también."""
        folder = os.path.join(library.base, "Pendientes")
        first = _touch(os.path.join(folder, "Mad.Men.S01E01.720p.mkv"))
        ref = _register(library, folder)
        press(opened + ref, message_id=1)
        confirm = next(data for text, data in buttons_of(sent_messages) if confirmed in text)
        late = _touch(os.path.join(folder, "Mad.Men.S01E02.720p.mkv"))
        press(opened + ref, message_id=2)

        press(confirm, message_id=1)

        assert not os.path.exists(first) and os.path.exists(late)
        # Y la del segundo sigue valiendo para lo suyo
        press(next(data for text, data in buttons_of(sent_messages, -2) if confirmed in text)
              if any(confirmed in text for text, _ in buttons_of(sent_messages, -2)) else confirm, message_id=2)

    def test_mover_todos_lleva_lo_que_se_conto_al_abrirlo(self, library, folder, press, choose):
        press(b"fm:mm:" + _register(library, folder))
        late = _touch(os.path.join(folder, "llega_despues.mkv"))

        choose("video")

        assert os.listdir(folder) == ["llega_despues.mkv"] and os.path.exists(late)

    def test_cancelar_el_borrado_vuelve_al_menu(self, library, folder, press, tap, sent_messages):
        press(b"fm:md:" + _register(library, folder))
        tap("◀️")
        assert library.files.get_text("mass_help") in _last(sent_messages)
        assert len(os.listdir(folder)) == 3

    def test_un_listado_vacio(self, library, press, sent_messages):
        empty = os.path.join(library.base, "Vacía")
        os.makedirs(empty)
        press(b"fm:ma:" + _register(library, empty))
        assert library.files.get_text("mass_nothing") in _last(sent_messages)


class TestVolverNoDaVueltas:
    """«Volver» llevaba a una carpeta que ya no estaba, y el «Volver» de ese
    aviso, a la misma."""

    def test_tras_eliminar_la_carpeta_abierta(self, library, press, tap, sent_messages):
        inner = os.path.join(library.base, "A", "B")
        _touch(os.path.join(inner, "x.txt"))
        press(b"fm:o:" + _register(library, os.path.dirname(inner)))
        press(b"fm:o:" + _register(library, inner))
        tap("🔧")
        tap("🗑️")
        tap("Sí, eliminar")

        assert _back(library, sent_messages) == [b"fm:o:" + _register(library, os.path.dirname(inner)) + b":0"]

    def test_si_la_borran_por_fuera(self, library, press, sent_messages):
        inner = os.path.join(library.base, "A", "B")
        os.makedirs(inner)
        press(b"fm:o:" + _register(library, inner))
        os.rmdir(inner)

        press(b"fm:o:" + _register(library, inner) + b":0")

        assert _last(sent_messages) == library.manage.get_text("error_item_not_found")
        back = _back(library, sent_messages)
        press(back[0])
        assert _last(sent_messages) != library.manage.get_text("error_item_not_found")


class TestDejarDeEsperarUnTexto:
    """Una pregunta es de su mensaje: en cuanto enseña otra cosa ya no espera la
    respuesta. Tras «Cancelar» en «Ir a la página», lo siguiente que se escribía
    borraba el mensaje del usuario y tapaba la pantalla."""

    def test_en_una_busqueda(self, library, run_async, press, tap, write, sent_messages):
        for index in range(15):
            _touch(os.path.join(library.base, f"casa {index:02d}.txt"))
        run_async(library.files.send_find(ButtonPress(b"x:1"), "casa", None))
        tap("1/2")
        tap("❌")

        assert not write("hola")

    def test_en_el_selector_de_carpeta(self, library, press, tap, write, sent_messages):
        for index in range(12):
            folders.add_favorite(os.path.join(library.media, f"f{index:02d}"))
        target = _touch(os.path.join(library.base, "peli.mkv"))
        press(b"fm:mv:" + _register(library, target))
        tap("1/2")
        tap("❌")
        tap("⭐")
        tap("✅")

        assert not os.path.exists(target) and not write("gracias")

    def test_lo_que_pide_otro_mensaje_sigue_esperando(self, library, press, write):
        first = _touch(os.path.join(library.base, "a.txt"))
        press(b"rename:" + _register(library, first), message_id=1)

        press(b"fm:o:" + _register(library, library.base), message_id=2)

        assert [data["message_id"] for data in library.state.pending_renames[999]] == [1]


class TestDobleToque:
    def test_en_usar_sugerencia(self, library, press, tap, sent_messages):
        """El segundo decía que no se había podido renombrar, encima del
        «Renombrado a»."""
        target = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.BluRay.mkv"))
        file_id = _register(library, target)
        press(b"fileact:" + file_id)

        press(b"fm:rs:" + file_id)
        done = _last(sent_messages)
        press(b"fm:rs:" + file_id)

        assert _last(sent_messages) == done and "The Matrix (1999) - 1080p.mkv" in done

    def test_se_puede_volver_a_usar_desde_la_ficha(self, library, press, sent_messages):
        target = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.BluRay.mkv"))
        taken = _touch(os.path.join(library.base, "The Matrix (1999) - 1080p.mkv"))
        file_id = _register(library, target)
        press(b"fileact:" + file_id)
        press(b"fm:rs:" + file_id)
        os.remove(taken)

        press(b"fileact:" + file_id)
        press(b"fm:rs:" + file_id)

        assert os.path.exists(taken) and not os.path.exists(target)


class TestNombresQueNoSonUtf8:
    @pytest.fixture
    def folder(self, library):
        raw = os.path.join(os.fsencode(library.base), b"caf\xe9")
        try:
            os.mkdir(raw)
            with open(os.path.join(raw, b"S\xe9rie.S01E01.720p.mkv"), "wb"):
                pass
        except OSError:
            pytest.skip("este sistema de ficheros no admite nombres que no son UTF-8")
        return os.fsdecode(raw)

    @pytest.mark.parametrize("call", [b"fm:o:", b"fm:nf:", b"fm:ma:", b"fm:md:", b"fm:mm:", b"fm:mr:", b"fm:ra:",
                                      b"fm:mv:", b"fileact:", b"delete:", b"rename:"])
    def test_ninguna_pantalla_de_esa_carpeta_se_rompe(self, library, folder, press, sent_messages, call):
        press(call + _register(library, folder))
        press(b"fileact:" + _register(library, os.path.join(folder, os.listdir(folder)[0])))

        for _, text, kwargs in sent_messages:
            text.encode("utf-8")
            for row in kwargs.get("buttons") or []:
                for button in row:
                    bytes(button)  # Telethon serializa así los botones al enviarlos
        # Lo que enseña el nombre lo enseña legible; renombrar todo no tiene qué ofrecer
        nothing = library.files.get_text("rename_all_nothing")
        assert "\\xe9" in sent_messages[0][1] or sent_messages[0][1] == nothing

    def test_no_se_puede_guardar_como_favorita(self, library, folder):
        """No cabe en settings.json, y con ella dentro no se guardaba ningún ajuste."""
        with pytest.raises(folders.FolderError):
            folders.add_favorite(folder)
        settings.put("language", "EN")
        assert settings.language() == "EN" and not library.settings.store.write_error()


class TestLoQueUsanLosAjustes:
    """Las carpetas de descarga y las favoritas, a las que apuntan los ajustes
    por su ruta, no se tocan desde /manage. «Seleccionar todo» en la que las
    contenía sí las movía, las renombraba y las eliminaba: el bot se quedaba
    descargando en una carpeta que ya no existía."""

    @pytest.fixture
    def videos(self, library):
        path = os.path.join(library.base, "Cine", "HD")
        folders.set_kind_folder("video", path)
        _touch(os.path.join(path, "peli.mkv"))
        _touch(os.path.join(library.base, "suelto.txt"))
        return path

    def test_no_entran_en_las_acciones_con_todos(self, library, videos, press, tap, sent_messages):
        press(b"fm:ma:" + _register(library, library.base))
        # «Cine» no es una carpeta de descarga, pero lleva una dentro
        assert library.files.get_text("mass_title", f"📂 `{library.base}`", 1) in _last(sent_messages)
        assert library.files.get_text("mass_protected", 1) in _last(sent_messages)

        tap("🗑️")
        tap("Sí, eliminar")

        assert os.path.exists(os.path.join(videos, "peli.mkv"))
        assert not os.path.exists(os.path.join(library.base, "suelto.txt"))

    def test_su_ficha_lo_dice_y_no_ofrece_nada_que_las_cambie(self, library, videos, press, sent_messages):
        press(b"fileact:" + _register(library, os.path.dirname(videos)))

        assert library.manage.get_text("item_protected") in _last(sent_messages)
        assert [data.split(b":")[0] for _, data in buttons_of(sent_messages)] == [b"fm", b"close"]

    @pytest.mark.parametrize("action", [b"rename:", b"delete:", b"confirmdelete:", b"fm:mv:", b"fm:rs:", b"fm:ra:"])
    def test_un_boton_de_antes_tampoco_vale(self, library, videos, press, sent_messages, action):
        press(action + _register(library, videos))

        assert _last(sent_messages) == library.manage.get_text("item_protected")
        assert os.path.exists(os.path.join(videos, "peli.mkv"))
        assert not library.state.pending_renames

    def test_si_solo_hay_de_esas_lo_dice(self, library, videos, press, sent_messages):
        press(b"fm:ma:" + _register(library, os.path.dirname(videos)))

        assert _last(sent_messages) == library.files.get_text("mass_protected", 1)


    def test_en_una_busqueda_lo_de_dentro_si_cuenta(self, library, run_async, press, sent_messages):
        """La carpeta protegida se llevaba con ella, sin decirlo, lo que la
        búsqueda había encontrado dentro."""
        series = os.path.join(library.base, "series")
        for name in ("series 1.mkv", "series 2.mkv"):
            _touch(os.path.join(series, name))
        folders.add_favorite(series)
        run_async(library.files.send_find(ButtonPress(b"x:1"), "series", None))
        # Lo de dentro solo cuenta una vez en el total
        assert "📁 1 carpeta · 📄 2 archivos · 💾 8 B" in _last(sent_messages)

        press(next(data for _, data in buttons_of(sent_messages) if data.startswith(b"fm:ma:")))

        assert library.files.get_text("mass_title", "🔍 `series`", 2) in _last(sent_messages)
        assert library.files.get_text("mass_protected", 1) in _last(sent_messages)


class TestAccionesConUnaBusqueda:
    @pytest.fixture
    def found(self, library, run_async, press, sent_messages):
        """Una búsqueda que encuentra una carpeta y también lo que lleva dentro."""
        for name in ("Pioneer.One.S01/Pioneer.One.S01E01.mkv", "Pioneer.One.S01/Pioneer.One.S01E02.mkv", "pioneer.txt"):
            _touch(os.path.join(library.base, name))
        run_async(library.files.send_find(ButtonPress(b"x:1"), "pioneer", None))
        press(next(data for _, data in buttons_of(sent_messages) if data.startswith(b"fm:ma:q.")))

    def test_la_carpeta_cuenta_una_vez(self, library, found, sent_messages):
        assert library.files.get_text("mass_title", "🔍 `pioneer`", 2) in _last(sent_messages)

    def test_mover_no_da_por_perdido_lo_que_iba_dentro(self, library, found, tap, choose, sent_messages):
        tap("📦")
        choose("video")

        assert sorted(os.listdir(library.video)) == ["Pioneer.One.S01", "pioneer.txt"]
        assert _last(sent_messages) == library.files.get_text("mass_move_done", 2, library.video)

    def test_renombrar_no_repite_ninguno(self, library, found, tap, sent_messages):
        tap("🪄")
        assert "¿Renombrar 1 carpeta y 2 archivos?" in _last(sent_messages)
        tap("Confirmar")

        assert _last(sent_messages) == library.files.get_text("rename_all_done", "1 carpeta y 2 archivos")


class TestBuscar:
    def _find(self, library, run_async, query):
        run_async(library.files.send_find(ButtonPress(b"x:1"), query, None))

    def test_los_resultados_abren_sus_acciones(self, library, run_async, sent_messages, press):
        _touch(os.path.join(library.base, "Series", "La Casa de Papel", "1x02.mkv"))
        _touch(os.path.join(library.video, "Casa.Tomada.mkv"))

        self._find(library, run_async, "casa")

        buttons = buttons_of(sent_messages)
        assert [text for text, _ in buttons[:2]] == ["🎬 Casa.Tomada.mkv · 4 B", "📁 La Casa de Papel · 4 B"]
        assert buttons[0][1].startswith(b"fileact:") and buttons[1][1].startswith(b"fm:o:")
        mass = [data for _, data in buttons if data.startswith(b"fm:ma:q.")]
        press(mass[0])
        assert library.files.get_text("mass_title", "🔍 `casa`", 2) in _last(sent_messages)

    def test_sin_texto_explica_como_se_usa(self, library, run_async, sent_messages):
        self._find(library, run_async, "")
        assert _last(sent_messages) == library.files.get_text("find_usage")

    def test_sin_resultados(self, library, run_async, sent_messages):
        self._find(library, run_async, "nada de nada")
        assert "nada de nada" in _last(sent_messages) and library.files.get_text("find_none") in _last(sent_messages)

    def test_los_resultados_van_por_paginas(self, library, run_async, sent_messages, tap):
        for index in range(25):
            _touch(os.path.join(library.base, f"casa {index:02d}.txt"))
        self._find(library, run_async, "casa")

        tap("➡️")

        assert buttons_of(sent_messages)[0][0] == "📚 casa 10.txt · 4 B"


class TestDescargaRecienLlegada:
    def _arrive(self, library, run_async, path):
        arrangement = run_async(library.arrivals.arrange(path))
        run_async(library.arrivals.offer(TextMessage("x"), arrangement))
        return arrangement

    def test_sin_nada_activado_no_toca_ni_pregunta(self, library, run_async, sent_messages):
        path = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.mkv"))

        arrangement = self._arrive(library, run_async, path)

        assert arrangement.path == path and arrangement.notes == [] and sent_messages == []

    def test_renombrado_automatico(self, library, run_async, sent_messages):
        settings.put("rename.auto", True)
        path = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.mkv"))
        send_id = library.state.register_pending_send(path)

        arrangement = self._arrive(library, run_async, path)

        assert arrangement.path == os.path.join(library.base, "The Matrix (1999) - 1080p.mkv")
        assert os.path.isfile(arrangement.path) and not os.path.exists(path)
        assert arrangement.notes == [library.arrivals.get_text("arrival_renamed", "The.Matrix.1999.1080p.mkv")]
        # El botón de enviar a Telegram que ya se hubiera enseñado sigue valiendo
        assert library.state.pending_files[send_id] == arrangement.path
        assert sent_messages == []

    @pytest.mark.parametrize("name", ["foto.2024.1080p.jpg", "Ubuntu.2024.torrent", "notas.txt"])
    def test_solo_renombra_videos(self, library, run_async, name):
        settings.put("rename.auto", True)
        path = _touch(os.path.join(library.base, name))
        assert self._arrive(library, run_async, path).path == path

    def test_si_el_nombre_ya_lo_tiene_otro_pregunta_si_lo_sustituye(self, library, run_async, sent_messages, tap):
        settings.put("rename.auto", True)
        previous = _touch(os.path.join(library.base, "The Matrix (1999) - 1080p.mkv"), size=1)
        path = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.BluRay.x264.mkv"), size=9)

        arrangement = self._arrive(library, run_async, path)

        assert arrangement.path == path and os.path.getsize(previous) == 1
        assert library.arrivals.get_text("arrival_conflict", "The Matrix (1999) - 1080p.mkv") in _last(sent_messages)
        tap("🔁")
        assert os.listdir(library.base) == ["The Matrix (1999) - 1080p.mkv"]
        assert os.path.getsize(previous) == 9

    def test_no_sustituir_deja_los_dos(self, library, run_async, sent_messages, tap):
        settings.put("rename.auto", True)
        _touch(os.path.join(library.base, "The Matrix (1999) - 1080p.mkv"))
        path = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.BluRay.x264.mkv"))
        self._arrive(library, run_async, path)

        tap("❌")

        assert len(os.listdir(library.base)) == 2 and sent_messages[-1][0] == "delete"

    def test_sustituir_sin_preguntar(self, library, run_async, sent_messages):
        settings.put("rename.auto", True)
        settings.put("rename.replace", True)
        _touch(os.path.join(library.base, "The Matrix (1999) - 1080p.mkv"), size=1)
        path = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.BluRay.x264.mkv"), size=9)

        arrangement = self._arrive(library, run_async, path)

        assert os.listdir(library.base) == ["The Matrix (1999) - 1080p.mkv"]
        assert os.path.getsize(arrangement.path) == 9
        assert library.arrivals.get_text("arrival_replaced", "The Matrix (1999) - 1080p.mkv") in arrangement.notes
        assert sent_messages == []

    def test_nunca_sustituye_una_carpeta(self, library, run_async):
        settings.put("rename.auto", True)
        settings.put("rename.replace", True)
        _touch(os.path.join(library.base, "The Matrix (1999) - 1080p.mkv", "dentro.mkv"))
        path = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.BluRay.x264.mkv"))

        arrangement = self._arrive(library, run_async, path)

        assert arrangement.path == path
        assert os.path.exists(os.path.join(library.base, "The Matrix (1999) - 1080p.mkv", "dentro.mkv"))

    def test_propone_la_carpeta_de_la_serie_y_la_mueve(self, library, run_async, sent_messages, tap):
        show = os.path.join(library.video, "Chicago Fire")
        _touch(os.path.join(show, "14x03 - Chicago Fire.mkv"))
        path = _touch(os.path.join(library.base, "Chicago.Fire.S14E04.1080p.mkv"))

        arrangement = self._arrive(library, run_async, path)

        assert arrangement.path == path, "solo se propone: no se mueve nada sin pulsar"
        assert library.arrivals.get_text("arrival_series_found", "Chicago Fire") in _last(sent_messages)
        assert all(len(data) <= CALLBACK_DATA_LIMIT for _, data in buttons_of(sent_messages))
        tap("📦")
        assert os.path.isfile(os.path.join(show, "Chicago.Fire.S14E04.1080p.mkv")) and not os.path.exists(path)

    def test_un_doble_toque_no_mueve_dos_veces(self, library, run_async, sent_messages, press):
        _touch(os.path.join(library.video, "Chicago Fire", "14x03 - Chicago Fire.mkv"))
        self._arrive(library, run_async, _touch(os.path.join(library.base, "Chicago.Fire.S14E04.1080p.mkv")))
        data = buttons_of(sent_messages)[0][1]
        press(data)
        count = len(sent_messages)

        press(data)

        assert len(sent_messages) == count

    def test_directo_a_la_carpeta_de_la_serie_con_deshacer(self, library, run_async, sent_messages, tap):
        settings.put("series.direct", True)
        show = os.path.join(library.video, "Chicago Fire")
        _touch(os.path.join(show, "14x03 - Chicago Fire.mkv"))
        path = _touch(os.path.join(library.base, "Chicago.Fire.S14E04.1080p.mkv"))

        arrangement = self._arrive(library, run_async, path)

        assert arrangement.path == os.path.join(show, "Chicago.Fire.S14E04.1080p.mkv")
        assert os.path.isfile(arrangement.path)
        # Lo cuenta el aviso con el botón de deshacer, y solo él: antes salía
        # también en «Descarga completada», dos veces seguidas
        assert arrangement.notes == []
        assert library.arrivals.get_text("arrival_series_placed", show) in _last(sent_messages)
        tap("↩️")
        assert os.path.isfile(path) and not os.path.exists(arrangement.path)

    def test_directo_solo_sin_dudas(self, library, run_async, sent_messages):
        """Dos carpetas con el nombre de la serie: se propone, no se decide."""
        settings.put("series.direct", True)
        for root in (library.video, library.media):
            _touch(os.path.join(root, "Chicago Fire", "14x03 - Chicago Fire.mkv"))
        folders.add_favorite(library.media)
        path = _touch(os.path.join(library.base, "Chicago.Fire.S14E04.1080p.mkv"))

        arrangement = self._arrive(library, run_async, path)

        assert arrangement.path == path
        assert sum(1 for text, _ in buttons_of(sent_messages) if "📦" in text) == 2

    def test_con_las_series_desactivadas_no_propone_nada(self, library, run_async, sent_messages):
        settings.put("series.suggest", False)
        _touch(os.path.join(library.video, "Chicago Fire", "14x03 - Chicago Fire.mkv"))

        self._arrive(library, run_async, _touch(os.path.join(library.base, "Chicago.Fire.S14E04.1080p.mkv")))

        assert sent_messages == []

    def test_preguntar_la_carpeta_de_cada_descarga(self, library, run_async, sent_messages, choose):
        folders.add_favorite(library.media)
        settings.put("folders.ask", True)
        path = _touch(os.path.join(library.base, "documento.pdf"))

        self._arrive(library, run_async, path)
        assert "documento.pdf" in _last(sent_messages) and f"`{library.base}`" in _last(sent_messages)
        assert library.arrivals.get_text("arrival_button_stay") in [text for text, _ in buttons_of(sent_messages)]
        choose("media")

        assert os.path.isfile(os.path.join(library.media, "documento.pdf")) and not os.path.exists(path)

    def test_un_torrent_no_se_toca_ni_se_pregunta(self, library, run_async, sent_messages):
        settings.put("folders.ask", True)
        settings.put("rename.auto", True)
        path = _touch(os.path.join(library.base, "Chicago.Fire.S14E04.torrent"))

        assert self._arrive(library, run_async, path).path == path
        assert sent_messages == []

    def test_un_fallo_no_tumba_la_descarga(self, library, run_async, monkeypatch):
        settings.put("rename.auto", True)
        path = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.mkv"))

        def broken(*args):
            raise RuntimeError("boom")

        monkeypatch.setattr(library.arrivals, "_arrange", broken)

        assert run_async(library.arrivals.arrange(path)).path == path

    def test_aviso_de_poco_espacio(self, library, monkeypatch):
        from types import SimpleNamespace
        monkeypatch.setattr(library.arrivals.shutil, "disk_usage", lambda path: SimpleNamespace(free=1024))

        assert library.arrivals.low_space_note(library.base, 500) is None
        assert library.arrivals.low_space_note(library.base, None) is None
        note = library.arrivals.low_space_note(library.base, 4096)
        assert "4.00 KB" in note and "1.00 KB" in note
        settings.put("folders.low_space", False)
        assert library.arrivals.low_space_note(library.base, 4096) is None


class TestAjustes:
    def test_elegir_la_carpeta_de_un_tipo(self, library, press, tap, choose, sent_messages):
        os.makedirs(os.path.join(library.media, "Musica"))

        press(b"cfg:folders")
        tap(library.settings.get_text("settings_folder_audio"))
        tap("📂")
        choose("media", "Musica")

        chosen = os.path.join(library.media, "Musica")
        assert config.DOWNLOAD_PATHS["audio"] == chosen
        assert f"`{chosen}`" in _last(sent_messages)
        tap("↩️")
        assert config.DOWNLOAD_PATHS["audio"] == library.base and settings.folder_paths() == {}

    def test_la_pantalla_dice_de_donde_sale_cada_carpeta(self, library):
        folders.set_kind_folder("audio", os.path.join(library.media, "Musica"))

        text, buttons = library.settings.build_folders()

        assert f"✏️ {library.settings.get_text('settings_folder_audio')}" in text
        assert f"📌 {library.settings.get_text('settings_folder_video')}" in text
        assert f"📂 {library.settings.get_text('settings_folder_photo')}" in text
        assert all(len(data) <= CALLBACK_DATA_LIMIT for _, data in buttons_of([("", "", {"buttons": buttons})]))

    def test_favoritas_anadir_y_quitar(self, library, press, tap, choose, sent_messages):
        press(b"cfg:fav")
        tap("➕")
        choose("media")
        assert folders.favorites() == [library.media]
        # Una que ya lo es se puede abrir, para añadir una de dentro, pero no elegir
        tap("➕")
        tap("⭐")
        assert library.settings.get_text("settings_fav_already") in _last(sent_messages)
        assert not any(text.startswith("✅") for text, _ in buttons_of(sent_messages))
        tap("◀️")

        tap("🗑")
        assert folders.favorites() == []
        assert library.settings.get_text("settings_fav_empty") in _last(sent_messages)

    def test_un_doble_toque_no_quita_dos_favoritas(self, library, press, sent_messages):
        """El botón llevaba la posición: el segundo toque quitaba la que había
        pasado a ocupar ese sitio."""
        for name in ("A", "B"):
            folders.add_favorite(os.path.join(library.media, name))
        press(b"cfg:fav")
        data = buttons_of(sent_messages)[0][1]

        press(data)
        press(data)

        assert folders.favorites() == [os.path.join(library.media, "B")]

    @pytest.mark.parametrize("field, key, screen", [
        (b"ask", "folders.ask", b"folders"), (b"space", "folders.low_space", b"folders"),
        (b"ar", "rename.auto", b"ren"), (b"ss", "series.suggest", b"ser"), (b"sd", "series.direct", b"ser"),
    ])
    def test_los_interruptores(self, library, press, field, key, screen):
        before = settings.get(key)
        press(b"cfg:" + screen)

        press(b"cfg:set:" + field + (b":0" if before else b":1"))

        assert settings.get(key) is (not before)

    def test_sustituir_solo_sale_con_el_renombrado_automatico(self, library):
        def toggles():
            return [data for _, data in buttons_of([("", "", {"buttons": library.settings.build_rename()[1]})])]

        assert b"cfg:set:arr:1" not in toggles()
        settings.put("rename.auto", True)
        assert b"cfg:set:arr:1" in toggles()

    def test_editar_una_plantilla(self, library, press, write, sent_messages):
        press(b"cfg:tpl")
        press(b"cfg:tple:movie")

        assert write("{titulo} - {año}[ - {resolucion}]")

        assert settings.rename_template("movie") == "{titulo} - {año}[ - {resolucion}]"
        assert "`Minions and Monsters - 2026 - 1080p`" in _last(sent_messages)

    def test_una_plantilla_mal_escrita_no_se_guarda_y_se_sigue_esperando(self, library, press, write, sent_messages):
        press(b"cfg:tple:series")

        assert write("{temporada}x{inventado}")
        assert library.settings.get_text("settings_tpl_error_unknown_field", "inventado") in _last(sent_messages)
        assert settings.rename_template("series") is None

        assert write("{temporada}x{episodio.2} {titulo}")
        assert settings.rename_template("series") == "{temporada}x{episodio.2} {titulo}"

    def test_una_plantilla_no_puede_llevar_rutas(self, library, press, write):
        press(b"cfg:tple:movie")
        assert write("../{titulo}")
        assert settings.rename_template("movie") is None

    def test_restaurar_las_plantillas(self, library, press):
        settings.put("rename.template_movie", "{titulo}")
        settings.put("rename.template_season", "{titulo} T{temporada}")

        # Primero pregunta: un toque borraba las plantillas escritas a mano
        press(b"cfg:tplr")
        assert settings.rename_template("movie") == "{titulo}"

        press(b"cfg:tplrc")

        assert all(settings.rename_template(kind) is None for kind in settings.TEMPLATE_KINDS)

    def test_manage_es_un_explorador_de_carpetas(self, library, press, sent_messages):
        """«Todos» lo mezclaba todo al mismo nivel: con la carpeta de vídeos
        dentro de la general salían juntos la carpeta y lo que lleva dentro."""
        inside = os.path.join(library.base, "Vídeos")
        folders.set_kind_folder("video", inside)
        _touch(os.path.join(inside, "peli.mkv"))
        _touch(os.path.join(library.base, "suelto.mkv"))

        # La de vídeos está dentro de la general: no es otra entrada
        assert library.trail.top_folders() == [library.base]
        press(b"fm:r")

        labels = [text for text, _ in buttons_of(sent_messages)]
        assert labels[:2] == ["📁 Vídeos · 4 B", "🎬 suelto.mkv · 4 B"]
        assert not any("peli.mkv" in label for label in labels), "lo de dentro está en su carpeta"
        # De la única carpeta por la que se entra no se sube: se vuelve al menú,
        # y no se ofrece renombrarla ni eliminarla
        assert _back(library, sent_messages) == [b"home:main"]
        assert _up(library, sent_messages) == []
        assert library.manage.get_text("manage_button_this_folder") not in labels

    def test_con_varias_carpetas_manage_deja_elegir_y_se_sube_a_ellas(self, library, press, sent_messages):
        series = os.path.join(library.media, "Series")
        folders.add_favorite(series)
        tops = library.trail.top_folders()
        assert library.base in tops and series in tops

        press(b"fm:r")
        assert _last(sent_messages) == library.manage.get_text("manage_select_folder")
        opened = [data for _, data in buttons_of(sent_messages) if data.startswith(b"fm:o:")]
        assert len(opened) == len(tops)

        press(opened[0])
        assert _back(library, sent_messages) == [b"fm:r"] and _up(library, sent_messages) == []

    def test_los_que_se_llaman_igual_llevan_su_carpeta(self, library):
        """El mismo nombre en dos carpetas (en los resultados de /find) daba
        dos botones idénticos."""
        _touch(os.path.join(library.base, "peli.mkv"))
        _touch(os.path.join(library.video, "peli.mkv"))
        _touch(os.path.join(library.base, "otra.mkv"))

        buttons, _, _ = library.files._listing_rows(
            [library.manage.item_info(os.path.join(folder, name))
             for folder, name in ((library.base, "otra.mkv"), (library.base, "peli.mkv"), (library.video, "peli.mkv"))],
            0, "fm:f:x")

        labels = [button.text for row in buttons for button in row if button_data(button).startswith(b"fileact:")]
        same = [label for label in labels if "peli.mkv" in label]
        assert len(same) == 2 and len(set(same)) == 2
        assert all(" · 📁 " in label for label in same)
        assert " · 📁 " not in [label for label in labels if "otra.mkv" in label][0]

    def test_eliminar_una_carpeta_dice_cuanto_ocupa(self, library, run_async, sent_messages):
        folder = os.path.join(library.base, "Vieja")
        _touch(os.path.join(folder, "a.mkv"), size=10)
        _touch(os.path.join(folder, "Sub", "b.mkv"), size=20)
        file_id = _register(library, folder)

        run_async(library.manage.handle_delete_file(ButtonPress(b"delete:" + file_id)))

        assert library.manage.get_text("listing_size", "30 B") in _last(sent_messages)

    def test_el_menu_principal_lleva_a_cada_cosa_y_se_vuelve_a_el(self, library, press, write, sent_messages):
        """/start es un menú con botones, y las pantallas de primer nivel
        (ajustes, listados, búsqueda) llevan uno para volver a él."""
        _touch(os.path.join(library.base, "peli.mkv"))
        _, menu = library.home.build_menu()
        datas = [button_data(button) for row in menu for button in row]
        assert datas == [b"home:manage", b"home:find", b"cfg:main", b"home:about", b"close"]

        def has_home():
            return b"home:main" in [data for _, data in buttons_of(sent_messages)]

        for data in (b"home:manage", b"cfg:main", b"home:about"):
            press(data)
            assert sent_messages[-1][0] == "edit" and has_home(), data

        # Buscar pide el texto y enseña los resultados en el mismo mensaje
        press(b"home:find")
        assert library.home.get_text("find_prompt") in _last(sent_messages) and has_home()
        assert write("peli")
        assert library.files.get_text("find_title", "peli") in _last(sent_messages)
        assert sent_messages[-1][0] == "edit" and has_home()

        press(b"home:main")
        assert _last(sent_messages) == library.home.get_text("welcome_message")

    def test_volver_al_menu_deja_de_esperar_la_busqueda(self, library, press, write):
        press(b"home:find")
        press(b"home:main")

        assert not write("peli")

    def test_el_rastro_vuelve_a_la_pagina_y_a_la_busqueda(self, library, press, sent_messages, run_async):
        """«Volver» llevaba siempre a la primera página, y desde un resultado
        de /find no se podía regresar a la búsqueda."""
        for index in range(25):
            _touch(os.path.join(library.base, f"peli{index:02d}.mkv"))
        base = _register(library, library.base)
        press(b"fm:o:" + base + b":1")
        press(b"fileact:" + _register(library, os.path.join(library.base, "peli24.mkv")))
        assert _back(library, sent_messages) == [b"fm:o:" + base + b":1"]

        # Otro mensaje: una búsqueda, y una carpeta abierta desde ella
        folder = os.path.join(library.base, "Serie")
        _touch(os.path.join(folder, "01.mkv"))
        query_id = library.state.short_id("q")
        library.state.find_queries[query_id] = "peli"
        press(f"fm:f:{query_id}:1".encode(), message_id=2)
        press(b"fileact:" + _register(library, os.path.join(library.base, "peli03.mkv")), message_id=2)
        assert _back(library, sent_messages) == [f"fm:f:{query_id}:1".encode()]

        # Desde la carpeta se vuelve a la búsqueda, y se sube a la que la contiene
        press(b"fm:o:" + _register(library, folder), message_id=2)
        assert _back(library, sent_messages) == [f"fm:f:{query_id}:1".encode()]
        assert _up(library, sent_messages) == [b"fm:o:" + base]
        press(b"fm:o:" + base, message_id=2)
        assert _back(library, sent_messages) == [f"fm:f:{query_id}:1".encode()], "subir no olvida la búsqueda"

    def test_salir_de_la_plantilla_deja_de_esperar_el_texto(self, library, press, write):
        press(b"cfg:tple:movie")
        press(b"cfg:tpl")
        assert not write("{titulo}")

    def test_todos_los_callbacks_nuevos_caben_en_telegram(self, library):
        folders.add_favorite(library.media)
        for screen in ("main", "folders", "fav", "ren", "ser", "tpl"):
            _, buttons = library.settings.build_screen(screen)
            for _, data in buttons_of([("", "", {"buttons": buttons})]):
                assert len(data) <= CALLBACK_DATA_LIMIT, data


class TestEnElBot:
    """Lo anterior, enganchado en dropbot.py: el aviso de descarga y /find."""

    @pytest.fixture
    def downloaded(self, library, quiet_bot, monkeypatch):
        sent = []

        async def file_info(path):
            return {"type": "video", "size_formatted": "1 MB", "duration_formatted": None,
                    "resolution": None, "codec_video": None, "codec_audio": None, "bitrate": None}

        async def send(event, file_path, sending_msg=None, delete_after=False):
            sent.append((file_path, delete_after))

        monkeypatch.setattr(quiet_bot, "get_file_info", file_info)
        monkeypatch.setattr(quiet_bot, "send_file_to_telegram", send)
        return quiet_bot, sent

    def test_el_aviso_y_el_envio_van_con_el_nombre_nuevo(
        self, library, downloaded, sent_messages, make_event, run_async
    ):
        dropbot, sent = downloaded
        settings.put("rename.auto", True)
        settings.put("urls.auto_send", "SEND")
        path = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.BluRay.mkv"))

        run_async(dropbot.handle_success(make_event(), path))

        renamed = os.path.join(library.base, "The Matrix (1999) - 1080p.mkv")
        assert sent == [(renamed, False)]
        notice = sent_messages[0][1]
        assert "The Matrix (1999) - 1080p.mkv" in notice
        assert dropbot.get_text("arrival_renamed", "The.Matrix.1999.1080p.BluRay.mkv") in notice

    def test_si_se_va_a_enviar_y_borrar_no_se_ofrece_moverlo(
        self, library, downloaded, sent_messages, make_event, run_async
    ):
        dropbot, sent = downloaded
        settings.put("urls.auto_send", "SEND_DELETE")
        _touch(os.path.join(library.video, "Chicago Fire", "14x03 - Chicago Fire.mkv"))
        path = _touch(os.path.join(library.base, "Chicago.Fire.S14E04.1080p.mkv"))

        run_async(dropbot.handle_success(make_event(), path))

        assert sent == [(path, True)]
        assert not buttons_of(sent_messages)

    def test_el_aviso_de_descarga_dice_a_que_carpeta_ha_ido(
        self, library, downloaded, sent_messages, make_event, run_async
    ):
        """Era lo primero que se quería saber y no lo decía."""
        dropbot, _ = downloaded
        path = _touch(os.path.join(library.video, "Vacaciones.mkv"))

        run_async(dropbot.handle_success(make_event(), path, show_action_buttons=False))

        assert f"{dropbot.get_text('file_info_folder')}: {library.video}" in shown_text(sent_messages[0][1])

    def test_un_episodio_numerado_se_propone_como_suposicion(
        self, library, downloaded, sent_messages, make_event, run_async
    ):
        """Sin el nombre de la serie en el fichero, decir «ya tienes episodios
        de Pantera Rosa» afirmaba algo que el bot no sabe."""
        dropbot, _ = downloaded
        _touch(os.path.join(library.base, "Pantera Rosa", "001 - The Pink Phink (1964).mkv"))
        path = _touch(os.path.join(library.base, "002 - Pink Pajamas (1964).mkv"))

        run_async(dropbot.handle_success(make_event(), path, show_action_buttons=False))

        assert os.path.exists(path), "no se mueve sin preguntar"
        assert library.arrivals.get_text("arrival_series_guess") in _last(sent_messages)
        assert any(data.startswith(b"arr:mv:") for _, data in buttons_of(sent_messages))

    def test_lo_que_llega_por_telegram_tambien_propone_la_carpeta_de_la_serie(
        self, library, downloaded, sent_messages, make_event, run_async
    ):
        dropbot, _ = downloaded
        _touch(os.path.join(library.video, "Chicago Fire", "14x03 - Chicago Fire.mkv"))
        path = _touch(os.path.join(library.base, "Chicago.Fire.S14E04.1080p.mkv"))

        run_async(dropbot.handle_success(make_event(), path, show_action_buttons=False))

        assert any(data.startswith(b"arr:mv:") for _, data in buttons_of(sent_messages))

    def test_sin_nada_activado_el_aviso_es_el_de_siempre(
        self, library, downloaded, sent_messages, make_event, run_async
    ):
        dropbot, _ = downloaded
        path = _touch(os.path.join(library.base, "The.Matrix.1999.1080p.BluRay.mkv"))

        run_async(dropbot.handle_success(make_event(), path, show_action_buttons=False))

        assert len(sent_messages) == 1 and os.path.exists(path)

    def test_las_carpetas_elegidas_deciden_donde_se_descarga(self, library, quiet_bot):
        from types import SimpleNamespace
        chosen = os.path.join(library.media, "Pelis")
        folders.set_kind_folder("video", chosen)
        message = SimpleNamespace(file=SimpleNamespace(name="peli.mkv"), video=None, audio=None, voice=None, photo=None)

        path, _ = quiet_bot.get_download_path(SimpleNamespace(message=message))

        assert path == chosen
