#!/bin/sh
# Vuelve a dibujar en assets/ las imágenes del README: para cuando cambie un
# mensaje que sale en alguna. Mirarlas antes de hacer el commit.
#
#   dev/readme_images.sh
#
# Los textos y los botones son los del bot, de su propio código y con ficheros
# inventados (readme_images/screens.py); el chat de alrededor es un dibujo
# (readme_images/page.html). El bot se ejecuta en Docker, sin red una vez
# instalado y con sus carpetas vacías y en memoria. Dibuja Chrome, y en un Mac,
# para que los emojis y la letra sean los de un iPhone.
set -eu

ROOT=$(cd "$(dirname "$0")/.." && pwd)
CHROME=${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}
LOGO=https://raw.githubusercontent.com/dgongut/pictures/main/dropbot/dropbot.png
IMAGE=dropbot-readme-images
[ -x "$CHROME" ] || { echo "Chrome no está en $CHROME: di dónde con CHROME" >&2; exit 1; }

WORK=$(mktemp -d)
trap 'rm -rf "$WORK"; docker image rm "$IMAGE" >/dev/null 2>&1 || true' EXIT INT TERM

echo "== Las pantallas del bot"
docker build -q -t "$IMAGE" -f - "$ROOT" >/dev/null <<DOCKERFILE
FROM python:3.14-alpine
RUN apk add --no-cache -q tzdata oxipng
COPY requirements.txt /
RUN pip install --no-cache-dir -q --root-user-action=ignore -r /requirements.txt
DOCKERFILE
docker run --rm --network none -v "$ROOT":/app:ro -v "$WORK":/out -w /tmp -e TZ=Europe/Madrid -e PYTHONDONTWRITEBYTECODE=1 \
	--tmpfs /config --tmpfs /downloads --tmpfs /video --tmpfs /audio --tmpfs /media \
	"$IMAGE" python3 -W ignore /app/dev/readme_images/screens.py /out/screens.js >"$WORK/log" 2>&1 || { cat "$WORK/log" >&2; exit 1; }
curl -sSfL -o "$WORK/logo.png" "$LOGO"
cp "$ROOT/dev/readme_images/page.html" "$WORK/"
mkdir "$WORK/images"
mkdir -p "$ROOT/assets"

# Cada uno con su perfil: dos a la vez con el mismo fallan.
chrome() {
	name=$1; shift
	"$CHROME" --headless=new --disable-gpu --no-first-run --hide-scrollbars --allow-file-access-from-files \
		--user-data-dir="$WORK/profile-$name" --virtual-time-budget=3000 "$@" "file://$WORK/page.html#$name" 2>/dev/null
}

draw() {
	# La página dice su tamaño en el título, una vez dibujada.
	size=$(chrome "$1" --window-size=1280,1400 --dump-dom | sed -n 's/.*<title>\([0-9]*,[0-9]*\)<.*/\1/p')
	[ -n "$size" ] || { echo "No se ha podido dibujar $1" >&2; return 1; }
	chrome "$1" --window-size="$size" --force-device-scale-factor=2 --default-background-color=00000000 \
		--screenshot="$WORK/images/$1.png" >/dev/null
	[ -s "$WORK/images/$1.png" ] && echo "   $1 ($size)"
}

echo "== Dibujando"
for name in cover manage find settings links files rename series; do
	draw "$name-es" &
	es=$!
	draw "$name-en" &
	wait $! && wait $es
done

docker run --rm --network none -v "$WORK/images":/images "$IMAGE" sh -c 'oxipng -q -o 3 --strip safe /images/*.png'
cp "$WORK"/images/*.png "$ROOT/assets/"
echo "== Hecho, en assets/"
