"""El explorador de /manage, las acciones sobre varios elementos y /find.

Entrar en una carpeta y moverse por ella, mover un elemento, renombrarlo con la
sugerencia, renombrar de una vez todo lo que lleva una carpeta (con vista
previa) y las acciones sobre todo un listado: moverlo, renombrarlo o eliminarlo
entero. La ficha de un elemento y lo que se hace desde ella está en manage.py.

Todos los botones llevan `fm:` delante y los atiende un solo handler:

    fm:r                   el explorador: las carpetas por las que se entra
    fm:o:<id>[:<página>]   abre una carpeta
    fm:nf:<id>             crea una carpeta dentro de esa (pide el nombre)
    fm:mv:<id>             mover un elemento (abre el selector de carpeta)
    fm:rs:<id>             renombrar con la sugerencia
    fm:ra:<id>             renombrar una carpeta y todo lo que lleva: vista previa
    fm:ma:<listado>        acciones con todo un listado
    fm:mm:<listado>        moverlo todo        fm:mr:<listado>  renombrarlo todo
    fm:md:<listado>        eliminarlo todo
    fm:mdc:<confirmación>  sí, eliminarlo      fm:rc:<confirmación>  sí, renombrarlo
    fm:f:<búsqueda>[:<página>]  resultados de /find

Un listado es `q.<búsqueda>` (los resultados de un /find) o el id de una carpeta.

Lo que se confirma es lo que se enseñó: antes de eliminar, mover o renombrar
varios elementos se guarda la lista, y la confirmación de ese mensaje actúa
sobre esa lista y no sobre lo que haya en la carpeta al pulsar.
"""

import asyncio
import os
from collections import Counter

from telethon import Button, events

import fileops
import folders
import settings
import stats
from basic import MAX_FILENAME_BYTES, has_invisible_chars, md_code
from handlers import inputs, manage, pages, picker, trail
from handlers.navigation import HOME, MANAGE_ROOT, exit_row
from logger import debug, error, warning
from state import (
    claim, confirmations, find_queries, pending_file_actions, press_button, register_manage_action,
    repoint, short_id, was_claimed,
)
from translations import PARSE_MODE, get_text
from utils import rich_text
from utils.buttons import DELETE, ON, SUGGESTED, leave_row, opened_row, parent_name, shorten, shorten_path
from utils.file_helpers import format_file_size, item_icon, short_size
from utils.telegram_helpers import (
    check_admin_and_warn, outlive_handler, safe_answer, safe_edit, safe_send_message,
)

# Elementos por página
PAGE_SIZE = 10
# De una lista larga, lo que se ve sin desplegarla y lo que lleva como mucho
LISTED_IN_SIGHT = 3
LISTED_AT_MOST = 40

# Confirmaciones que se guardan a la vez: de sobra para los mensajes abiertos
CONFIRMATIONS_MAX = 200


def init(bot):
    bot.on(events.CallbackQuery(pattern=b"fm:(.+)"))(handle_files_callback)
    inputs.register("manage_new_folder", handle_new_folder_name, _new_folder_cancelled)
    picker.register("move", _move_chosen, _move_left)
    picker.register("massmove", _mass_move_chosen, _mass_move_left)
    pages.register("fm", run)


async def handle_files_callback(event):
    if await check_admin_and_warn(event):
        return
    action, _, rest = event.pattern_match.group(1).decode(errors="replace").partition(":")
    # Las confirmaciones contestan ellas: si han caducado, con un aviso
    if action not in SELF_ANSWERED:
        await safe_answer(event)
    await run(event, f"{action}:{rest}")


async def run(event, call):
    """Hace lo que dice un callback, sin el `fm:` de delante."""
    action, _, rest = call.partition(":")
    handler = ACTIONS.get(action)
    if handler is None:
        warning(f"[MANAGE] Unknown action fm:{action}")
        return
    await handler(event, rest)


async def _show(event, text, buttons):
    await safe_edit(event, text, buttons=buttons, parse_mode=PARSE_MODE)


async def _folder_or_gone(event, file_id):
    """La ruta de la carpeta de un botón, o None (y se dice) si ya no está."""
    path = pending_file_actions.get(file_id)
    if path and os.path.isdir(path):
        return path
    await manage.show_gone(event, path)
    return None


def _to_confirm(event, listing, **data):
    """Guarda lo que se enseña antes de confirmar; devuelve el id para el botón."""
    token = short_id("k")
    confirmations[token] = {"user_id": event.sender_id, "listing": listing, **data}
    while len(confirmations) > CONFIRMATIONS_MAX:
        confirmations.pop(next(iter(confirmations)))
    return token


async def _claim_confirmation(event, token):
    """Lo que se enseñó antes de confirmar, o None si ya no vale.

    Contesta al botón: sin nada si se atiende ahora o es el segundo toque de
    un doble toque, y con un aviso si es de antes de reiniciar el bot, que
    antes se quedaba sin hacer nada ni decir por qué. Solo vale para quien lo
    pidió: en un grupo puede haber varios admins.
    """
    pending = confirmations.get(token)
    if pending and pending["user_id"] == event.sender_id:
        claim(confirmations, token)
        await safe_answer(event)
        return pending
    if pending or not was_claimed(confirmations, token):
        await safe_answer(event, get_text("picker_expired"), alert=True)
    else:
        await safe_answer(event)
    return None


# ---------------------------------------------------------------------------
# Listados
# ---------------------------------------------------------------------------

def _listing_rows(infos, page, base):
    """Las filas de una página de un listado, y la página en la que ha quedado.

    Un fichero abre su ficha y una carpeta se abre. `base` es el callback del
    listado, sin la página.
    """
    shown, page, count = pages.page_of(infos, page, PAGE_SIZE)
    # Los que se llaman igual (en dos carpetas: pasa en /find) llevan la suya, o
    # no había forma de distinguirlos
    repeated = {name for name, times in Counter(info["name"] for info in infos).items() if times > 1}
    rows = []
    for info in shown:
        parent = os.path.basename(os.path.dirname(info["path"]))
        action = "fm:o" if info["type"] == "folder" else "fileact"
        rows.append(opened_row(item_icon(info["name"], info["type"] == "folder"), info["name"],
                               short_size(info["size"]), f"{action}:{register_manage_action(info['path'])}",
                               note=f"📁 {shorten(parent)}" if info["name"] in repeated else ""))
    if count > 1:
        rows.append(pages.page_row(page, count, base))
    return rows, page, count


def _figures(infos, page, count):
    """Cuánto hay en un listado. Con varias páginas no cabe en una línea."""
    in_folders = sum(info["type"] == "folder" for info in infos)
    held = get_text("listing_figures", in_folders, len(infos) - in_folders)
    # Una búsqueda encuentra una carpeta y también lo que lleva: solo ocupa una vez
    sizes = {info["path"]: info["size"] for info in infos}
    size = f"💾 {format_file_size(sum(sizes[path] for path in fileops.outermost(sizes)))}"
    return f"{held}\n{size} · {get_text('listing_page', page + 1, count)}" if count > 1 else f"{held} · {size}"


# ---------------------------------------------------------------------------
# Abrir una carpeta
# ---------------------------------------------------------------------------

async def open_folder(event, rest):
    file_id, _, page = rest.partition(":")
    path = await _folder_or_gone(event, file_id)
    if path is None:
        return
    text, buttons, page = await _folder_screen(event, path, int(page) if page.isdecimal() else 0)
    # De aquí en adelante, «Volver» desde lo que se abra regresa a esta página
    trail.enter(event, path, page)
    await _show(event, text, buttons)


async def _folder_screen(event, path, page):
    """El texto y los botones de una carpeta abierta, y la página que enseña."""
    title = get_text("folder_view_title", path)
    leave = leave_row(trail.origin(event))
    try:
        infos, to_rename = await asyncio.to_thread(_read_folder, path)
    except OSError as e:
        error(f"[FILE_MANAGE] Cannot read {path}: {e}")
        return f"{title}\n\n{get_text('error_manage_files')}", [leave], 0

    data = trail.folder_data(path)
    file_id = register_manage_action(path)
    buttons, page, count = _listing_rows(infos, page, data)
    above = trail.up(event, path)
    if above:
        # La primera, en todas las páginas, como en cualquier explorador
        buttons.insert(0, opened_row("📁", parent_name(above[1]), "", above[0]))
    row = [Button.inline(get_text("button_picker_new"), data=f"fm:nf:{file_id}")] if folders.is_allowed(path) else []
    if not folders.is_protected(path):
        row.insert(0, Button.inline(get_text("manage_button_this_folder"), data=f"fileact:{file_id}"))
    if row:
        buttons.append(row)
    if to_rename:
        buttons.append([Button.inline(get_text("manage_button_rename_here"), data=f"fm:mr:{file_id}", style=SUGGESTED)])
    if infos:
        buttons.append([Button.inline(get_text("manage_button_mass"), data=f"fm:ma:{file_id}")])
    buttons.append(leave)
    return f"{title}\n\n{_figures(infos, page, count) if infos else get_text('folder_empty')}", buttons, page


def _read_folder(path):
    """Lo que hay en una carpeta, las subcarpetas primero, y si dentro hay algo
    que renombrar."""
    infos = manage.scan_directory(path)
    infos.sort(key=lambda info: (info["type"] != "folder", info["name"].lower()))
    return infos, fileops.anything_to_rename(path)


# ---------------------------------------------------------------------------
# Nueva carpeta
# ---------------------------------------------------------------------------

async def new_folder(event, file_id):
    """Pide el nombre de la carpeta que se va a crear dentro de la abierta."""
    path = await _folder_or_gone(event, file_id)
    if path is not None:
        await _ask_folder_name(event, file_id, path)


async def _ask_folder_name(event, file_id, path, problem=None):
    text = "\n\n".join(filter(None, (get_text("manage_new_folder_ask", path), problem, inputs.hint(event))))
    # Al cancelar, a la página en la que se estaba
    await _show(event, text, [[Button.inline(get_text("button_cancel"), data=trail.back(event, path))]])
    inputs.ask(event, "manage_new_folder", file_id=file_id)


def _new_folder_problem(path, name):
    """Por qué no se puede crear `name` dentro de `path`, o None si se ha creado."""
    # Las mismas reglas que al renombrar: ni rutas, ni ocultas, ni invisibles
    if not name or "/" in name or "\\" in name or name.startswith(".") or has_invisible_chars(name):
        return get_text("rename_invalid_chars")
    if len(name.encode("utf-8")) > MAX_FILENAME_BYTES:
        return get_text("rename_too_long")
    target = os.path.join(path, name)
    if os.path.lexists(target):
        return get_text("rename_already_exists", name)
    try:
        folders.check(target, create=True)
    except folders.FolderError as e:
        return get_text(f"folder_error_{e.code}")
    debug(f"[FILE_MANAGE] Folder created: {target}")
    return None


async def handle_new_folder_name(event, text, pending, topic):
    """El nombre escrito: se crea y se vuelve a la carpeta, por la página en la que sale."""
    file_id, message = pending["data"]["file_id"], pending["message"]
    path = await _folder_or_gone(message, file_id)
    if path is None:
        return
    problem = await asyncio.to_thread(_new_folder_problem, path, text)
    if problem:
        # Se sigue esperando: lo normal es corregirlo y volver a mandarlo
        await _ask_folder_name(message, file_id, path, problem)
        return
    stats.count("btn_manage_new_folder")
    # Las carpetas van las primeras de la suya, y por orden alfabético
    names = [os.path.basename(folder) for folder in await asyncio.to_thread(folders.subfolders, path)]
    await open_folder(message, f"{file_id}:{names.index(text) // PAGE_SIZE if text in names else 0}")


async def _new_folder_cancelled(message, data):
    await open_folder(message, data["file_id"])


# ---------------------------------------------------------------------------
# El explorador: por dónde se entra
# ---------------------------------------------------------------------------

async def explorer_root(event, rest=""):
    """La primera pantalla de /manage, en el mensaje del botón."""
    trail.forget(event)
    text, buttons, folder = await _explorer_screen(event)
    _enter_explorer(event, folder)
    await _show(event, text, buttons)


async def send_explorer(event, topic):
    """`/manage`: la misma pantalla, en un mensaje nuevo."""
    text, buttons, folder = await _explorer_screen(None)
    sent = await safe_send_message(event.chat_id, text, buttons=buttons, parse_mode=PARSE_MODE,
                                   wait_for_result=True, reply_to=topic)
    if sent is not None:
        _enter_explorer(event, folder, message_id=sent.id)


async def _explorer_screen(event):
    """Las carpetas por las que se entra, o la única que hay ya abierta: (texto,
    botones, esa carpeta o None)."""
    tops = trail.top_folders()
    if len(tops) == 1:
        text, buttons, _ = await _folder_screen(event, tops[0], 0)
        return text, buttons, tops[0]
    counts = await asyncio.to_thread(lambda: [_visible_count(path) for path in tops])
    favorites = folders.favorites()
    buttons = [opened_row("⭐" if path in favorites else "📂", shorten_path(path), count, trail.folder_data(path))
               for path, count in zip(tops, counts)]
    return get_text("manage_select_folder"), buttons + [exit_row()], None


def _enter_explorer(event, folder, message_id=None):
    trail.start(event, MANAGE_ROOT, message_id)
    if folder:
        trail.enter(event, folder, 0, message_id)


def _visible_count(path):
    try:
        return get_text("listing_count", sum(not name.startswith(".") for name in os.listdir(path)))
    except OSError:
        return "-"


# ---------------------------------------------------------------------------
# Mover un elemento
# ---------------------------------------------------------------------------

def move_error_text(e, name):
    """Por qué no se ha movido algo, para enseñarlo."""
    if isinstance(e, fileops.MoveError):
        return get_text(f"move_error_{e.code}", e.detail or name)
    return get_text("move_error_os", getattr(e, "strerror", None) or e)


async def start_move(event, file_id):
    path = await manage.actionable(event, file_id)
    if path is None:
        return
    stats.count("btn_manage_move")
    # Si es un episodio, la carpeta donde ya están los demás va la primera
    suggested = await asyncio.to_thread(fileops.series_folders, path) if settings.series_suggest() else []
    folder = os.path.dirname(path)
    title = get_text("move_title", manage.item_label(path), folder)
    if suggested:
        title += f"\n\n{get_text('move_series_hint')}"
    await picker.show(event, picker.open_picker("move", title, payload={"file_id": file_id},
                                                suggested=suggested, exclude=folder))


async def _move_left(event, chosen):
    await manage.show_file_actions(event, chosen["payload"]["file_id"])


async def _move_chosen(event, chosen, target):
    file_id = chosen["payload"]["file_id"]
    path = await manage.actionable(event, file_id)
    if path is None:
        return
    name = manage.item_name(path)
    await safe_edit(event, get_text("moving", name, target), parse_mode=PARSE_MODE)

    async def move():
        try:
            new_path = await asyncio.to_thread(fileops.move_item, path, target)
        except (fileops.MoveError, OSError) as e:
            warning(f"[MOVE] Could not move {path} to {target}: {e}")
            text = f"{get_text('move_error_title')}\n\n{move_error_text(e, os.path.basename(path))}"
        else:
            repoint(path, new_path)
            text = get_text("move_done", name, target)
        # Haya ido bien o mal, de vuelta a su ficha, donde esté ahora
        await _show(event, text, [leave_row(f"fileact:{file_id}")])

    # Fuera del handler: entre dispositivos es una copia, que puede tardar
    await outlive_handler(move())


# ---------------------------------------------------------------------------
# Renombrar con la sugerencia
# ---------------------------------------------------------------------------

async def rename_suggested(event, file_id):
    if not press_button(event, f"rs:{file_id}"):
        return
    path = await manage.actionable(event, file_id)
    if path is None:
        return
    stats.count("btn_manage_rename_suggested")
    suggested = await asyncio.to_thread(fileops.suggest_for, path)
    if suggested:
        text, _ = await manage.rename_to(path, suggested)
    else:
        text = get_text("rename_all_nothing")
    await _show(event, text, [leave_row(f"fileact:{file_id}")])


# ---------------------------------------------------------------------------
# Acciones con todo un listado
# ---------------------------------------------------------------------------

class _FolderListing:
    """Lo que lleva una carpeta abierta."""

    def __init__(self, ref):
        self.path = pending_file_actions.get(ref)
        self.data = f"fm:o:{ref}"

    def exists(self):
        return bool(self.path) and os.path.isdir(self.path)

    def label(self):
        return f"📂 {md_code(self.path)}"

    def paths(self):
        try:
            names = os.listdir(self.path)
        except OSError:
            return []
        return [os.path.join(self.path, name) for name in sorted(names, key=str.lower) if not name.startswith(".")]

    def plan(self):
        return fileops.build_plan(self.path, include_top=False)


class _SearchListing:
    """Los resultados de un /find."""

    path = None

    def __init__(self, ref):
        query_id = ref.partition(".")[2]
        self.query = find_queries.get(query_id)
        self.data = f"fm:f:{query_id}"

    def exists(self):
        return self.query is not None

    def label(self):
        return f"🔍 {md_code(self.query)}"

    def paths(self):
        return fileops.search(self.query, folders.known())

    def plan(self):
        return fileops.merge_plans([fileops.build_plan(path) for path in _actionable_items(self)[0]])


def _actionable_items(listing):
    """Los elementos de un listado sobre los que se puede actuar, y cuántos se
    quedan fuera por ser carpetas a las que apuntan los ajustes. Bloqueante."""
    known = folders.known()
    found = listing.paths()
    items = [path for path in found if not folders.is_protected(path, known)]
    return fileops.outermost(items), len(found) - len(items)


def _listing(ref):
    return (_SearchListing if ref.startswith("q.") else _FolderListing)(ref)


def _back_to(event, listing):
    """El callback que vuelve a ese listado, a la página en la que estaba."""
    shown = trail.back(event)
    return shown if not listing.exists() or shown.startswith(f"{listing.data}:") else listing.data


async def _read_listing(event, ref):
    """El listado con lo que se puede hacer algo, como (listado, elementos,
    cuántos se quedan fuera). Sin nada, se dice, y los elementos van vacíos."""
    listing = _listing(ref)
    items, protected = await asyncio.to_thread(_actionable_items, listing) if listing.exists() else ([], 0)
    if not items:
        text = get_text("mass_protected", protected) if protected else get_text("mass_nothing")
        await _show(event, text, [leave_row(_back_to(event, listing))])
    return listing, items, protected


async def mass_menu(event, ref):
    listing, items, protected = await _read_listing(event, ref)
    if not items:
        return
    plan = await asyncio.to_thread(listing.plan)
    lines = [get_text("mass_title", listing.label(), len(items)), "", get_text("mass_help")]
    if protected:
        lines += ["", get_text("mass_protected", protected)]
    buttons = [[Button.inline(get_text("mass_button_move"), data=f"fm:mm:{ref}")]]
    if plan.files or plan.folders:
        buttons.append([Button.inline(get_text("mass_button_rename"), data=f"fm:mr:{ref}", style=SUGGESTED)])
    buttons += [
        [Button.inline(get_text("mass_button_delete"), data=f"fm:md:{ref}", style=DELETE)],
        leave_row(_back_to(event, listing)),
    ]
    await _show(event, "\n".join(lines), buttons)


async def _mass_done(event, listing, text, failed):
    """El resultado de una acción con todo un listado, con los que han fallado."""
    if failed:
        text += "\n\n" + _listed([move_error_text(e, name) for name, e in failed])
    await _show(event, text, [leave_row(_back_to(event, listing))])


def _for_each(items, action):
    """Hace `action` con cada elemento; devuelve (hechos, [(nombre, error)])."""
    done = 0
    failed = []
    for path in items:
        try:
            action(path)
            done += 1
        except (fileops.MoveError, OSError) as e:
            failed.append((os.path.basename(path), e))
    return done, failed


def _listed(items):
    """Una lista que, si es larga, enseña cómo empieza y pliega el resto."""
    cut = get_text("and_more", len(items) - LISTED_AT_MOST) if len(items) > LISTED_AT_MOST else ""
    items = items[:LISTED_AT_MOST]
    # Plegar uno solo ocuparía lo mismo que enseñarlo
    if len(items) <= LISTED_IN_SIGHT + 1:
        return rich_text.bullets(items)
    rest = len(items) - LISTED_IN_SIGHT
    body = rich_text.bullets(items[LISTED_IN_SIGHT:]) + (f"\n\n{cut}" if cut else "")
    return f"{rich_text.bullets(items[:LISTED_IN_SIGHT])}\n{rich_text.folded(get_text('and_more', rest), body)}"


# Mover -----------------------------------------------------------------------

async def mass_move(event, ref):
    listing, items, _ = await _read_listing(event, ref)
    if not items:
        return
    stats.count("btn_manage_mass_move")
    title = get_text("mass_move_title", listing.label(), len(items))
    await picker.show(event, picker.open_picker("massmove", title, payload={"ref": ref, "items": items},
                                                exclude=listing.path))


async def _mass_move_left(event, chosen):
    await mass_menu(event, chosen["payload"]["ref"])


async def _mass_move_chosen(event, chosen, target):
    listing, items = _listing(chosen["payload"]["ref"]), chosen["payload"]["items"]
    await safe_edit(event, get_text("mass_moving", len(items), target), parse_mode=PARSE_MODE)

    def move(path):
        repoint(path, fileops.move_item(path, target))

    async def move_all():
        moved, failed = await asyncio.to_thread(_for_each, items, move)
        await _mass_done(event, listing, get_text("mass_move_done", moved, target), failed)

    await outlive_handler(move_all())


# Eliminar --------------------------------------------------------------------

async def mass_delete(event, ref):
    listing, items, protected = await _read_listing(event, ref)
    if not items:
        return
    size = await asyncio.to_thread(lambda: sum(map(fileops.tree_size, items)))
    lines = [get_text("mass_delete_title", len(items)), listing.label(),
             get_text("listing_size", format_file_size(size)), "", get_text("mass_delete_warning")]
    if protected:
        lines += ["", get_text("mass_protected", protected)]
    token = _to_confirm(event, listing, items=items)
    await _show(event, "\n".join(lines), [
        [Button.inline(get_text("button_yes_delete_all"), data=f"fm:mdc:{token}", style=DELETE)],
        leave_row(f"fm:ma:{ref}"),
    ])


async def mass_delete_confirmed(event, token):
    confirmed = await _claim_confirmation(event, token)
    if confirmed is None:
        return
    items = confirmed["items"]
    stats.count("btn_manage_mass_delete")
    await safe_edit(event, get_text("mass_deleting", len(items)), parse_mode=PARSE_MODE)

    def delete(path):
        try:
            fileops.delete_item(path)
        except FileNotFoundError:
            # Ya no está, que es lo que se pedía
            pass

    async def delete_all():
        deleted, failed = await asyncio.to_thread(_for_each, items, delete)
        debug(f"[FILE_DELETE] {deleted} of {len(items)} items deleted at once")
        await _mass_done(event, confirmed["listing"], get_text("mass_delete_done", deleted), failed)

    await outlive_handler(delete_all())


# Renombrar -------------------------------------------------------------------

async def rename_folder_preview(event, file_id):
    path = await manage.actionable(event, file_id)
    if path is None:
        return
    plan = await asyncio.to_thread(fileops.build_plan, path)
    await _preview(event, plan, None, f"fileact:{file_id}")


async def mass_rename_preview(event, ref):
    listing, items, _ = await _read_listing(event, ref)
    if items:
        await _preview(event, await asyncio.to_thread(listing.plan), listing, _back_to(event, listing))


async def _preview(event, plan, listing, back):
    """Enseña lo que se va a renombrar y pide confirmarlo."""
    skipped = get_text("rename_all_skipped", plan.skipped) if plan.skipped else ""
    if not plan.files and not plan.folders:
        await _show(event, "\n\n".join(filter(None, (get_text("rename_all_nothing"), skipped))), [leave_row(back)])
        return
    entries = [("📁 ", *entry) for entry in sorted(plan.folders, key=lambda entry: entry[0].lower())]
    entries += [("", *entry) for entry in plan.files]
    renames = [f"{icon}{md_code(os.path.basename(path))}\n→ {md_code(new_name)}" for icon, path, new_name in entries]
    text = "\n\n".join(filter(None, (
        get_text("rename_all_title", _rename_count(len(plan.files), len(plan.folders))), _listed(renames), skipped)))
    token = _to_confirm(event, listing, plan=plan, back=back)
    await _show(event, text, [[Button.inline(get_text("button_confirm"), data=f"fm:rc:{token}", style=ON)], leave_row(back)])


def _rename_count(files, in_folders):
    """«1 carpeta y 40 archivos», o solo lo que haya de los dos."""
    if not in_folders:
        return get_text("rename_count_files", files)
    return get_text("rename_count_both", in_folders, files) if files else get_text("rename_count_folders", in_folders)


async def rename_confirmed(event, token):
    confirmed = await _claim_confirmation(event, token)
    if confirmed is None:
        return
    stats.count("btn_manage_rename_all")
    await safe_edit(event, get_text("rename_all_doing"), parse_mode=PARSE_MODE)

    async def rename_all():
        files_done, folders_done, errors = await asyncio.to_thread(fileops.apply_plan, confirmed["plan"], repoint)
        debug(f"[FILE_RENAME] Renamed at once: {files_done} files and {folders_done} folders, {len(errors)} errors")
        text = get_text("rename_all_done", _rename_count(files_done, folders_done))
        if errors:
            text += "\n\n" + _listed([md_code(line) for line in errors])
        await _show(event, text, [leave_row(confirmed["back"])])

    # Fuera del handler: muchos, en un volumen de red, tardan
    await outlive_handler(rename_all())


# ---------------------------------------------------------------------------
# /find
# ---------------------------------------------------------------------------

def _search_infos(query):
    infos = []
    for path in fileops.search(query, folders.known()):
        try:
            infos.append(manage.item_info(path))
        except OSError:
            continue
    return infos


async def _find_screen(query_id, page):
    """Los resultados de una búsqueda: (texto, botones, página que enseñan)."""
    query = find_queries.get(query_id)
    if query is None:
        return get_text("picker_expired"), [exit_row()], 0
    title = get_text("find_title", query)
    infos = await asyncio.to_thread(_search_infos, query)
    if not infos:
        return f"{title}\n\n{get_text('find_none')}", [exit_row()], 0
    rows, page, count = _listing_rows(infos, page, f"fm:f:{query_id}")
    lines = [title, "", _figures(infos, page, count)]
    if len(infos) >= fileops.SEARCH_MAX_RESULTS:
        lines.append(get_text("find_truncated", fileops.SEARCH_MAX_RESULTS))
    mass = [Button.inline(get_text("manage_button_mass"), data=f"fm:ma:q.{query_id}")]
    return "\n".join(lines), [*rows, mass, leave_row(HOME)], page


def _new_query(query):
    query_id = short_id("q")
    find_queries[query_id] = query
    return query_id


async def send_find(event, query, topic):
    """`/find texto`: lo que hay en el servidor con ese nombre."""
    if not query:
        await safe_send_message(event.chat_id, get_text("find_usage"), parse_mode=PARSE_MODE, reply_to=topic)
        return
    query_id = _new_query(query)
    text, buttons, page = await _find_screen(query_id, 0)
    sent = await safe_send_message(event.chat_id, text, buttons=buttons, parse_mode=PARSE_MODE,
                                   wait_for_result=True, reply_to=topic)
    # Para que «Volver» desde un resultado regrese a la búsqueda
    if sent is not None:
        trail.start(event, f"fm:f:{query_id}:{page}", message_id=sent.id)


async def show_find(message, query):
    """Los resultados de una búsqueda, pintados en `message` (el botón Buscar del menú)."""
    await find_page(message, _new_query(query))


async def find_page(event, rest):
    query_id, _, page = rest.partition(":")
    text, buttons, page = await _find_screen(query_id, int(page) if page.isdecimal() else 0)
    trail.start(event, f"fm:f:{query_id}:{page}")
    await _show(event, text, buttons)


ACTIONS = {
    "r": explorer_root,
    "o": open_folder,
    "nf": new_folder,
    "mv": start_move,
    "rs": rename_suggested,
    "ra": rename_folder_preview,
    "ma": mass_menu,
    "mm": mass_move,
    "mr": mass_rename_preview,
    "md": mass_delete,
    "mdc": mass_delete_confirmed,
    "rc": rename_confirmed,
    "f": find_page,
}

# Las que contestan ellas al botón (ver _claim_confirmation)
SELF_ANSWERED = {"mdc", "rc"}
