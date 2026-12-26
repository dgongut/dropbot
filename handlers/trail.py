"""Por dónde se ha ido en cada mensaje de /manage o /find.

Un mensaje enseña una pantalla detrás de otra, y «Volver» tiene que regresar al
listado del que se venía, con su página. De cada mensaje se recuerda un rastro:

    [de dónde se partió, carpeta, carpeta de dentro, …]

De dónde se partió es el explorador (`fm:r`) o los resultados de un /find
(`fm:f:…`); las demás son las carpetas abiertas, cada una dentro de la
anterior. Vive en memoria: tras reiniciar el bot no hay rastro, y se vuelve a
la carpeta que contiene lo que se está viendo.
"""

import os

import folders
from handlers.navigation import HOME, MANAGE_ROOT
from state import manage_trails, pending_file_actions, register_manage_action

# Mensajes de los que se recuerda el rastro: de sobra para lo que hay abierto
TRAILS_MAX = 200

_FOLDER = "fm:o:"


def _key(event, message_id=None):
    message_id = getattr(event, "message_id", None) if message_id is None else message_id
    return None if message_id is None else (event.chat_id, message_id)


def _folder_of(entry):
    """La ruta de la carpeta de una entrada del rastro, o None si no es una carpeta."""
    return pending_file_actions.get(entry.split(":")[2]) if entry.startswith(_FOLDER) else None


def _origin_of(trail):
    return trail[:1] if trail and not trail[0].startswith(_FOLDER) else []


def top_folders():
    """Por dónde se entra al explorador: las carpetas de descarga y las
    favoritas, sin las que ya están dentro de otra. A esas se llega entrando:
    juntas, lo de dentro salía mezclado con la carpeta que lo lleva."""
    found = [path for path in dict.fromkeys(folders.roots() + folders.favorites()) if os.path.isdir(path)]
    return [path for path in found
            if not any(path != other and path.startswith(other.rstrip("/") + "/") for other in found)]


def folder_data(path, page=None):
    """El callback que abre una carpeta."""
    data = f"{_FOLDER}{register_manage_action(path)}"
    return data if page is None else f"{data}:{page}"


def start(event, data, message_id=None):
    """El mensaje enseña ahora un punto de partida: el explorador o una búsqueda."""
    _save(_key(event, message_id), [data])


def enter(event, path, page, message_id=None):
    """El mensaje enseña ahora la carpeta `path`, por esa página.

    Se quedan las del rastro que la contienen: al subir, las de más abajo
    sobran, y así «Volver» no lleva otra vez abajo.
    """
    key = _key(event, message_id)
    trail = manage_trails.get(key, [])
    above = [entry for entry in trail
             if (_folder_of(entry) or path) != path and path.startswith(_folder_of(entry).rstrip("/") + "/")]
    _save(key, _origin_of(trail) + above + [folder_data(path, page)])


def _save(key, trail):
    if key is None:
        return
    manage_trails.pop(key, None)
    manage_trails[key] = trail
    while len(manage_trails) > TRAILS_MAX:
        manage_trails.pop(next(iter(manage_trails)))


def forget(event):
    manage_trails.pop(_key(event), None)


def back(event, path=None):
    """A dónde vuelve lo que se abre desde un listado: a él, con su página. Sin
    rastro, a la carpeta que contiene `path`. Una carpeta que ya no está se
    salta: «Volver» llevaba a ella una y otra vez."""
    for entry in reversed(manage_trails.get(_key(event), [])):
        if not entry.startswith(_FOLDER) or os.path.isdir(_folder_of(entry) or ""):
            return entry
    parent = os.path.dirname(path) if path else ""
    return folder_data(parent) if os.path.isdir(parent) and folders.root_of(parent) else MANAGE_ROOT


def up(event, path):
    """El callback y el nombre de la carpeta que contiene a `path`, la abierta
    («..»); None si es una de las de entrada, que no tienen a dónde subir."""
    parent = os.path.dirname(path)
    if path in top_folders() or folders.root_of(parent) is None:
        return None
    seen = [entry for entry in manage_trails.get(_key(event), []) if _folder_of(entry) == parent]
    return seen[-1] if seen else folder_data(parent), os.path.basename(parent)


def origin(event):
    """De dónde se partió. Con una sola carpeta por la que entrar, el
    explorador es ella misma: entonces, el menú principal."""
    found = _origin_of(manage_trails.get(_key(event), []))
    start_data = found[0] if found else MANAGE_ROOT
    return HOME if start_data == MANAGE_ROOT and len(top_folders()) <= 1 else start_data
