"""Las pantallas a las que se vuelve desde cualquier otra.

Aparte de home.py para que los demás módulos de handlers puedan poner el botón
sin importarlo: home importa a todos, y sería un ciclo.
"""

from utils.buttons import leave_row

# El menú principal, el de /start (ver handlers/home.py)
HOME = "home:main"
# El explorador de /manage: las carpetas del servidor (ver handlers/files.py)
MANAGE_ROOT = "fm:r"


def exit_row():
    """La última fila de una pantalla de primer nivel: al menú principal, o cerrar."""
    return leave_row(HOME)
