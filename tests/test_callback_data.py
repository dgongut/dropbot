"""Telegram limita el payload de un botón inline a 64 bytes.

Pasarse del límite no degrada nada: Telegram rechaza el mensaje entero
(ButtonDataInvalidError), así que el usuario se queda sin los botones. Estos
tests recorren los botones que construye el bot y comprueban el límite.
"""

import pytest

from button_data import button_data

CALLBACK_DATA_LIMIT = 64


def _walk(buttons):
    """Aplana la matriz de botones de Telethon y devuelve los `data`."""
    for row in buttons or []:
        for button in row if isinstance(row, (list, tuple)) else [row]:
            data = button_data(button)
            if data is not None:
                yield data


def test_the_buttons_after_an_extraction_fit(quiet_manage, sent_messages, make_event, run_async, tmp_path):
    """El flujo de /manage usa ids cortos; se comprueba que sigue así."""
    import zipfile

    from state import register_manage_action

    archive = tmp_path / ("Un.Nombre.De.Fichero.Deliberadamente.Larguisimo.2026." * 4 + "zip")
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("dentro.txt", "hola")
    file_id = register_manage_action(str(archive))

    run_async(quiet_manage.handle_extract_file(make_event(groups=(file_id.encode(),))))

    payloads = list(_walk(sent_messages[-1][2]["buttons"]))
    assert f"delcompressed:{file_id}".encode() in payloads
    for data in payloads:
        assert len(data) <= CALLBACK_DATA_LIMIT, f"{data!r} ocupa {len(data)} bytes"


@pytest.mark.parametrize("outcome", [False, "missing_parts", "corrupted", "password", "no_space"])
def test_every_failed_extraction_says_why(quiet_manage, outcome):
    """Todos los resultados posibles de extract_file()."""
    text = quiet_manage.extraction_failed_text(outcome, "Comprimido.rar")

    assert "Comprimido.rar" in text and "MISSING" not in text
