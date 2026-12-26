"""Las carpetas en las que hay algo a medio escribir, para limpiarlas al arrancar.

Mover entre discos y descomprimir escriben en un oculto de la carpeta de destino
y le dan su nombre al acabar. Si el bot se para a mitad, el oculto se queda: en
las carpetas de descarga lo borra el arranque, que las mira todas, pero el
destino puede ser cualquier subcarpeta de una biblioteca, y recorrerla entera
al arrancar tardaría minutos en un disco de red. Allí se quedaba para siempre,
ocupando sitio sin que se viera. Aquí se apunta dónde se está escribiendo.
"""

import json
import os
import threading
from collections import Counter
from contextlib import contextmanager
from urllib.parse import quote_from_bytes, unquote_to_bytes

import store

FILE = "unfinished.json"

_lock = threading.Lock()
# Cuántos trabajos hay a la vez en cada carpeta
_folders = Counter()


def _path():
    return os.path.join(store.state_dir(), FILE)


def _save():
    # Un nombre que no es UTF-8 no cabe tal cual en un JSON
    store.write_document(_path(), {"folders": [quote_from_bytes(os.fsencode(folder)) for folder in _folders]})


@contextmanager
def writing_in(folder):
    """Mientras dure, si el bot se para, el siguiente arranque limpia `folder`."""
    with _lock:
        _folders[folder] += 1
        _save()
    try:
        yield
    finally:
        with _lock:
            _folders[folder] -= 1
            if not _folders[folder]:
                del _folders[folder]
            _save()


def left_by_last_run():
    """Las carpetas en las que estaba escribiendo el bot cuando se paró."""
    try:
        with open(_path(), encoding="utf-8") as handle:
            return [os.fsdecode(unquote_to_bytes(folder)) for folder in json.load(handle)["folders"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []
