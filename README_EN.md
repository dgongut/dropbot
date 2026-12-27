# dropbot
[![](https://badgen.net/badge/icon/github?icon=github&label)](https://github.com/dgongut/dropbot)
[![](https://badgen.net/badge/icon/docker?icon=docker&label)](https://hub.docker.com/r/dgongut/dropbot)
[![Docker Pulls](https://badgen.net/docker/pulls/dgongut/dropbot?icon=docker&label=pulls)](https://hub.docker.com/r/dgongut/dropbot/)
[![Docker Stars](https://badgen.net/docker/stars/dgongut/dropbot?icon=docker&label=stars)](https://hub.docker.com/r/dgongut/dropbot/)
[![Docker Image Size](https://badgen.net/docker/size/dgongut/dropbot?icon=docker&label=image%20size)](https://hub.docker.com/r/dgongut/dropbot/)
![Github stars](https://badgen.net/github/stars/dgongut/dropbot?icon=github&label=stars)
![Github forks](https://badgen.net/github/forks/dgongut/dropbot?icon=github&label=forks)
![Github last-commit](https://img.shields.io/github/last-commit/dgongut/dropbot)
![Github license](https://badgen.net/github/license/dgongut/dropbot)

<h3 align="center">
  <a href="./README.md">ReadMe en Español</a>
  <span> | </span>
  ReadMe in English
</h3>

![DropBot](assets/cover-en.png)

Download files straight to your server, each into its own folder

<table>
  <tr>
    <th width="33%">🗂️ <code>/manage</code></th>
    <th width="33%">🔎 <code>/find</code></th>
    <th width="33%">⚙️ <code>/settings</code></th>
  </tr>
  <tr>
    <td><img src="assets/manage-en.png" alt="File explorer with a folder open"></td>
    <td><img src="assets/find-en.png" alt="Results of a search"></td>
    <td><img src="assets/settings-en.png" alt="Settings screen"></td>
  </tr>
</table>

- ✅ Send it a file and it stores it in its folder: video, audio (voice notes too), photos, torrents, books or everything else
- ✅ Send it a YouTube, Instagram, TikTok, Twitter or 1800+ other sites link and it downloads the video or the audio
- ✅ Direct links to a file (a PDF, a ZIP...) are downloaded as they are
- ✅ Choose the quality of what you download from a link: maximum resolution, MP3 or M4A without re-encoding, and title, artist and cover art inside the audio
- ✅ Removes sponsors and self-promotion from YouTube videos with SponsorBlock
- ✅ Whole playlists or only the first video, with a video cap and a maximum size per download
- ✅ Sends what it downloaded back to Telegram, converted only if Telegram cannot play it, with hardware acceleration (VAAPI, NVENC, QSV)
- ✅ Fast transfers with several connections per file
- ✅ `/manage` to see, rename, delete, extract (zip, tar and rar) and send back to Telegram what is on the server
- ✅ File browser in `/manage`: go into folders, move files and folders between them and act on a whole list (move, rename or delete everything)
- ✅ `/find` to search by name or by path in all your folders
- ✅ Smart renaming of movies and series (`The.Matrix.1999.1080p.mkv` → `The Matrix (1999) - 1080p.mkv`), with templates, a whole folder at once and taking the subtitles along; optionally automatic on download
- ✅ Series folder: a new episode is offered (or sent straight, if you turn it on) to the folder where you already have the previous ones
- ✅ Replace a previous version: when the name a download should take already belongs to another file, it offers to keep the new one
- ✅ Everything is set from the bot itself with `/settings`, without touching the docker-compose or restarting
- ✅ Each type of file to its own folder just by mounting it, or to the one you choose from `/settings`, with favourite folders and the option to ask for the destination of each download
- ✅ Spanish and English

Looking for it on [![](https://badgen.net/badge/icon/docker?icon=docker&label)](https://hub.docker.com/r/dgongut/dropbot)?

🖼️ If you want to give the Telegram bot its icon, [here](https://raw.githubusercontent.com/dgongut/pictures/main/dropbot/dropbot.png) it is in high resolution. Download it and send it to @BotFather in the BotPic option.

## Getting started

```yaml
services:
  dropbot:
    environment:
      - TELEGRAM_TOKEN=
      - TELEGRAM_ADMIN=
      - TELEGRAM_API_HASH=
      - TELEGRAM_API_ID=
    volumes:
      - /path/to/config:/config
      - /path/to/download/general:/downloads
    image: dgongut/dropbot:latest
    container_name: dropbot
    restart: always
    network_mode: host
```

```bash
docker compose up -d
```

Open Telegram, send `/start` to your bot and send it a file or a link. Everything else is set from `/settings`.

> [!WARNING]
> Always map a volume on `/config`: that is where the settings and the bot's Telegram session are kept, and the session moves there on its own if it was in `/app`. Without it they are lost when the container is recreated, and the bot reminds you on startup. The session gives the same access as the token: do not share that folder or use it in two containers at once.
>
> If you revoke the token in @BotFather, putting the new one in `TELEGRAM_TOKEN` is enough: the bot starts a new session. If Telegram stops accepting the session, the bot moves it aside as `.bad` and creates another on restart. If the log still shows session errors after that, delete `/config/state/dropbot-*.session` and restart.
>
> Mount `/downloads` too: if it is not a volume, what is downloaded stays inside the container and is lost when it is recreated. The bot warns you on startup and in `/settings`.

| KEY                            | REQUIRED    | VALUE |
|---------------------------------|:------------:|-------|
| TELEGRAM_TOKEN                 |✅            | Bot token |
| TELEGRAM_ADMIN                 |✅            | ChatId of the administrator (you can get it by sending /id privately to the Rose bot). Several administrators can be given, separated by commas. For example 12345,54431,55944. Only a person's id works: the id of a group or a channel, or of an anonymous admin, is ignored |
| TELEGRAM_API_HASH              |✅            | Telegram API hash (you get it when creating your application at https://my.telegram.org) |
| TELEGRAM_API_ID                |✅            | Telegram API ID (you get it when creating your application at https://my.telegram.org) |
| TELEMETRY                      |❌            | `false` to turn the anonymous statistics off without going through `/settings`. The usual way is to turn them off from `/settings`; this is for whoever prefers to have it fixed in the compose |

Only the variables the bot needs **before** it can read its own settings are left here: how to reach Telegram and who may talk to it. If getting it wrong can lock you out of the bot, it goes in the docker-compose, because what stops the chat from working cannot be fixed from the chat.

## Commands

| COMMAND | WHAT IT DOES |
|:------------- | :-------------|
| `/start` | The main menu: a button for each thing |
| `/manage` | The file browser: what is on the server with its size, folders open and each item has its actions (move, rename, delete, extract or send it to Telegram). `/list` does the same |
| `/find text` | Searches by name or by path in all your folders |
| `/settings` | The bot settings |
| `/version` | The installed version |
| `/donate` · `/donors` | How to support the project, and who already has |

Downloading needs no command: just send it the file or the link.

Careful with links from third parties: for direct links, the bot does not follow a redirect from a public site to your local network, but yt-dlp follows redirects on its own, and also the links it finds in the page. A crafted link can thus make the container send a request to a device on your network (the router, a NAS). The only way to fully prevent it is to limit the container's network: a firewall rule or a Docker network that does not let it reach private addresses (`10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16` and `169.254.0.0/16`), or an egress proxy. In exchange, the bot will not be able to download from your local network either.

## Settings and more

<details>
<summary>⚙️ <code>/settings</code></summary>

![Settings for links and their quality](assets/links-en.png)

They are kept in `settings.json`, inside `/config`, and apply at once, without restarting the container.

| SETTING | VALUE |
|:------------- | :-------------|
| Language | Español or English. Spanish by default |
| Links → Download as | What to do when a link arrives: ask whether you want video or audio (default), or always download as video or always as audio |
| Links → After downloading a link | What to do with what was downloaded from a link, whole playlists included: ask (default), send and keep, send and delete from the server, or keep only. It does not affect the files you send the bot from Telegram. Anything over 2000 MB does not fit in Telegram and stays on the server only. Long videos still offer to cancel the conversion or send the original |
| Links → Quality → Video | Maximum resolution: best available (default), 2160p, 1440p, 1080p, 720p, 480p or 360p. It counts the short side, so a 1080×1920 vertical video is 1080p. If a video has nothing below the limit, the smallest one available is downloaded |
| Links → Quality → Prefer Telegram-compatible | Asks for H.264 video and AAC audio, which Telegram plays as they are: the video is sent in seconds instead of going through the conversion. Since YouTube does not offer H.264 above 1080p, with this on a 4K video is downloaded in 1080p. On by default |
| Links → Quality → Audio format | MP3 (default) or M4A, which keeps the AAC audio as it comes, without re-encoding: it sounds like the original, is smaller and takes less time |
| Links → Quality → MP3 quality | Standard (~128 kbps, default), high (192 kbps) or best (~245 kbps). MP3 only |
| Links → Quality → Tags and cover in the audio | Puts the title, the artist and the video thumbnail as cover art into the audio. On by default |
| Links → Playlists | On a playlist: ask whether you want all of it or only the first video (default), or always do the same. And a video cap when downloading all of it (10, 25, 50, 100 or 200; no cap by default) |
| Links → SponsorBlock | Removes from YouTube videos the segments marked by the [SponsorBlock](https://sponsor.ajay.app) community: off (default), sponsors, sponsors and self-promotion, or everything that is not content (also intros, outros, previews, filler and whatever is not music in music videos) |
| Links → Maximum size | Anything bigger is not downloaded, and the bot tells you so: 512 MB, 1 GB, 2000 MB (the most that can be sent through Telegram), 5 or 10 GB, or no limit (default). In a playlist that video is skipped and the rest carry on |
| Simultaneous downloads | Files transferred at once. 2 by default |
| Connections per file | Parallel connections per file to speed up the transfer (FastTelethon style). 1 = Telethon's standard method. 4-8 recommended. 8 by default |
| Video conversion → Encoder | CPU (`libx264`, default), VAAPI (Intel/AMD, recommended), NVENC (NVIDIA) or QSV (Intel Quick Sync, experimental: it needs Intel's runtime, which is not in the image). If the hardware encoder fails, it is retried with `libx264` automatically. See the hardware acceleration section |
| Video conversion → Quality | One of the menu values (18-35), or each encoder's own (default). Higher values lower quality and size. `23` is a good starting point |
| After extracting | What to do with the compressed file after extracting it from `/manage`: ask (default), delete it (with all its parts, for a multi-part RAR) or keep it |
| Folders | Where each type of file goes: tap a type to choose its folder, or leave it on the one it gets from the volumes. See the folders section |
| Folders → Favourites | Folders that come first when moving a file or choosing a destination |
| Folders → Ask for the folder | When each download ends, asks which folder to keep it in. Off by default |
| Folders → Warn when it may not fit | Warns when the incoming file is larger than the free space. On by default |
| Renaming | Rename on download (off by default), replace without asking when the name exists, and the templates. See the renaming section |
| Series to their folder | Suggest the series folder (on by default) and send episodes straight to it (off by default). See the series folder section |
| Anonymous statistics | Once a day it sends anonymous usage figures. On by default. See the statistics section |

</details>

<details>
<summary>📁 Each type of file to its own folder</summary>

Everything goes to `/downloads` unless you mount a type's folder: then it goes there. There is nothing else to turn on. And if you prefer another one, choose it from `/settings` (below).

| FOLDER | WHAT GOES THERE |
|:------------- | :-------------|
| `/video` | Videos |
| `/audio` | Audio |
| `/photo` | Images |
| `/torrent` | `.torrent` files |
| `/ebook` | E-books |
| `/url_video` | Videos downloaded from links. If you do not mount it, they go wherever the other videos go |
| `/url_audio` | Audio downloaded from links. If you do not mount it, it goes wherever the other audio goes |

```yaml
    volumes:
      - /path/to/config:/config
      - /path/to/download/general:/downloads
      - /path/to/download/video:/video
      - /path/to/download/audio:/audio
```

In `/settings` → **📁 Folders** you see where each type is going and you can change it: tap a type and find the folder the same way as when moving a file, create a new one or type the path. Any folder inside a mounted volume is accepted (a subfolder of `/downloads`, another volume such as `/media/movies`...); outside one it is not, because it would be lost when the container is updated. It applies at once, and ↩️ puts it back to the default. If you ever remove from the compose the volume of a chosen folder, the bot says so in the log and goes back to the default one.

In `/manage` each folder opens like in a file browser: one that sits inside another (for example `/downloads/Videos`) shows up as a folder inside it, not mixed with the rest.

</details>

<details>
<summary>🗂️ Managing what is on the server: move, rename, search</summary>

![Actions on a file, and choosing the folder to move it to](assets/files-en.png)

`/manage` is a browser for what is in your folders:

- **Folders.** Tapping a folder opens it and tapping a file opens its card; the first row, `..`, goes to the folder above, ◀️ Back to where you came from and 🔧 This folder opens its card. Long lists are paginated, and tapping the number lets you type the page to go to.
- **📦 Move.** A file or a whole folder to another folder. You find it just like in the explorer: tapping one of your volumes (📂), with your favourites (⭐) first, opens it, `..` goes to the one above and ✅ Choose this folder moves it to the one you have open. You can also create one with ➕ New folder, or 📝 Type a path. It never overwrites: if the destination already holds something with that name, nothing is moved and it tells you. Across disks it copies to a hidden item and only deletes the original once the copy is complete.
- **✏️ Rename.** When the bot recognises a movie or an episode, the card shows the name it suggests and 🪄 Use suggestion applies it (see *Smart renaming*); with ✍️ Type a name you give it any other. The subtitles of a video are renamed with it.
- **🪄 Rename everything.** From the card of a folder, the folder and what it holds; with the folder open, 🪄 Rename everything here leaves its own name alone. Always with a preview before confirming.
- **🧰 Actions on all.** On a whole list (a folder or a search): move, rename or delete them at once. It acts on what was shown when confirming, not on anything that arrives later.
- **🔒 What the settings use.** The download and favourite folders, and the ones holding any of them, cannot be renamed, moved or deleted from here.
- **`/find text`.** Searches by name in all your folders, ignoring case and accents, with the words in any order (`/find money heist` finds `Money.Heist`). In quotes, the exact phrase; anything starting with `/` is looked for in the path (`/find /video 1080p`).

The bot only saves and moves inside mounted volumes: a folder outside one would be lost when the container is updated, so it is neither offered nor accepted when typed. To use another folder (for example `/media/series`), mount it in the docker-compose: it will show up when moving. To open it from `/manage` too, add it to the favourites in `/settings` → **📁 Folders**.

</details>

<details>
<summary>✏️ Smart renaming</summary>

![Renaming a film with the suggestion, and a whole series](assets/rename-en.png)

The card of a file or a folder suggests a clean name:

- **Movies**: `The.Matrix.1999.1080p.BluRay.x264.mkv` → `The Matrix (1999) - 1080p.mkv`
- **Series**: `Special Ops Lioness [HDTV 1080p][Cap.103]` → `1x03 - Special Ops Lioness - 1080p` (it understands `Cap.103`, `S01E03`, `T01E03`, `3x05`, `Season 1 Episode 3`, ranges and season packs)

On the one of a folder, 🪄 Rename everything does it all at once:

```
Mad.Men.2007.COMPLETE.1080p.NF.WEB-DL/                  Mad Men (2007) - 1080p/
├── Mad.Men.2007.S01.NF.WEB-DL.1080P.AV1-Txv2/    →    ├── S1 - Mad Men - 1080p/
│   └── Mad.Men.S01E01.1080p.mkv                        │   └── 1x01 - Mad Men - 1080p.mkv
└── Extras/                                             └── Extras/
```

Files take from their folder whatever they lack (title, year and season, never the episode), so `01.mkv` inside `Show.Name.S02.1080p` becomes `2x01 - Show Name - 1080p.mkv`. When the folder does not say what it holds (`Series`, `Pending`), the name of the file itself is what counts. Folders that identify nothing (`Extras`, `Subs`) and sample clips (`sample.mkv`) are left alone.

In `/settings` → **✏️ Renaming**:

- **Rename on download** gives the suggestion, without asking, to every video that arrives.
- **Replace without asking when the name exists**: if you download a better copy of something you already had, the old file holds the name the new one should take. Off (default), the bot offers 🔁 Replace the previous one; on, it deletes the old one and keeps the new one. It never replaces a folder.
- **Templates** for movies, episodes and season packs, with fields such as `{title}`, `{year}`, `{season}`, `{episode.2}` (zero-padded), `{resolution}`, `{episode_title}`... `[ ... ]` is an optional block, dropped when any field inside is missing. The screen shows an example for each template.

It is the same engine as [Torrent-Controller-Bot](https://github.com/dgongut/torrent-controller-bot), which holds the full template reference.

</details>

<details>
<summary>🧭 Series folder</summary>

![An episode offered to go with the others, and another sent straight there](assets/series-en.png)

When an episode or a season pack arrives, the bot looks in your folders for others of the same series. It compares the title ignoring case, accents and punctuation (`Chicago.Fire.S14E04`, `14x03 - Chicago Fire.mkv` and `chicago fire s14e02` are the same), and when both names carry a year it has to match. It never matches partially: `Chicago Fire` and `Chicago Med` are different shows.

- **Suggest** (default): when the download ends it offers to move it with the others, and when moving from `/manage` that folder comes first, marked with ✨.
- **Direct** (off by default): it sends it without asking when there is no doubt (a single folder named after the series, or one that holds nothing but its episodes), and the notice carries an ↩️ Undo button. When in doubt, it suggests instead of deciding for you.

If you keep seasons in subfolders (`Mad Men/Season 01`), an episode of the next one is suggested in `Mad Men/Season 02`, even if that folder does not exist yet. The download folders, where everything lands before being sorted, are never suggested unless they are named after the series. The search goes up to four levels below the download folders and your favourites.

</details>

<details>
<summary>🎞️ Video conversion and hardware acceleration</summary>

Only what Telegram cannot play is converted. An MP4 with H.264 (8-bit) or HEVC (8/10-bit, what phones record) video and AAC/MP3 audio is sent as it is; if the video is fine but the container (MKV, MOV...), the audio (Opus...) or the HEVC tag (`hev1` instead of the `hvc1` Apple devices need) is not, the video track is copied without re-encoding and it takes seconds. Only VP9, AV1 and the like go through the full conversion, which on the CPU always gives 8-bit 4:2:0 H.264, the only kind every Telegram client plays.

What you download from links is requested as H.264 and AAC by default (see *Prefer Telegram-compatible* in the settings), so it usually does not need converting at all.

The full conversion runs on the CPU unless you pick another encoder in `/settings` → **🎞️ Video conversion**. To use the GPU, give the container access to it:

```yaml
    # For VAAPI/QSV, give access to the `/dev/dri` device:
    devices:
      - /dev/dri:/dev/dri
    # For NVENC you need the NVIDIA Container Toolkit and to give access to the GPU:
    deploy:
      resources:
        reservations:
          devices:
            - driver: nvidia
              count: all
              capabilities: [gpu]
```

You can check which encoder is in use in the logs (`[CONVERSION] Encoder mode: ...`). If the hardware encoder fails with a video, it is retried on the CPU automatically.

</details>

<details>
<summary>🍪 Optional cookies for yt-dlp</summary>

For sites that need a logged-in session, create `cookies/cookies.txt` and
mount the folder on `/app/cookies`. It can be read-only (`:ro`): yt-dlp works
on a copy. If it is writable, the cookies yt-dlp renews are saved into the
file, unless you changed it in the meantime: a freshly exported `cookies.txt`
is not overwritten. If the file does not exist, DropBot keeps using yt-dlp
without cookies.

```yaml
    volumes:
      - /path/to/cookies:/app/cookies
```

</details>

<details>
<summary>🔄 Coming from 4.0.0?</summary>

- `TELEGRAM_ADMIN` only takes ids of people. If you had the id of a group or a channel (they start with `-`) to control the bot as an anonymous admin, it is now ignored: the bot starts with the other ids and tells you so in the startup message. If it was the only one, the bot does not start and explains why in the log. Put your own id, which the Rose bot gives you if you send it `/id` privately (in a group it gives you the group's).

</details>

<details>
<summary>🔄 Coming from 3.x? You lose nothing</summary>

- On the first start the bot imports into `settings.json` the values of your variables (`LANGUAGE`, `PARALLEL_DOWNLOADS`, `FAST_CONNECTIONS`, `AUTO_DOWNLOAD_FORMAT`, `AUTO_SEND`, `FFMPEG_HW` and `FFMPEG_QUALITY`) and keeps them as they were. From then on `/settings` rules and those variables are no longer read: the log tells you which ones you can remove from the docker-compose.
- **Add the `/config` volume.** Without it the import repeats on every recreation of the container and whatever you change in `/settings` is not kept.
- **The `FILTER_*` variables are no longer needed.** Before, you had to mount the folder *and also* turn its variable on; now mounting it is enough. If you had `FILTER_VIDEO=1` and `/video` mounted, everything stays the same. If you had a `FILTER_*=1` without mounting its folder, those files were stored inside the container and lost on every update: now they go to `/downloads`.
- An invalid value in one of those variables no longer stops the bot from starting: it is ignored with a warning in the log and the default is used, which you can fix from `/settings`.
- What you download from links is now requested as H.264 and AAC by default, which Telegram plays without converting. It is sent much sooner, but a 4K YouTube video arrives in 1080p. If you prefer the old behaviour, turn off *Prefer Telegram-compatible* in `/settings` → *Links* → *Quality*.
- Links to web pages (`.html`) are no longer downloaded as a file: they go through yt-dlp like any other link.
- `tty: true` is not needed. You can remove it, or keep it: it does no harm.
- Nor is `init: true`: the image already starts with tini, which passes the stop signal on to the bot so it shuts down cleanly. You can remove it, or keep it: it does no harm either.

</details>

<details>
<summary>📊 Anonymous statistics</summary>

Since 4.0.0 the bot sends once a day a few anonymous figures to know how many people use it and which features are used most. That tells me where to put the effort. The statistics are public: [stats.dgongut.com/dropbot](https://stats.dgongut.com/dropbot).

**What is sent:** which settings are on, which types of file have their own folder (yes or no, never the path), whether cookies or a GPU are available, the bot version, the architecture, and how many times a day each command, each button and each kind of download and conversion was used. The full list, field by field, is on [the privacy page](https://stats.dgongut.com/dropbot/privacy). The server drops anything that is not on it.

**What is never sent:** file names, links, paths, Telegram IDs or anything you write. Your IP is not stored.

**How to turn them off:** from `/settings` → *Anonymous statistics*, or with `TELEMETRY=false`. Turning them off also deletes the installation identifier. With *👀 See what is sent* you see exactly what the next send would carry.

They are on by default. Nothing is sent until the bot has been running for at least 10 minutes. Nor is anything sent if `/config` is not on a volume, because without it every recreation of the container would count as a new installation.

</details>

---

## Developers only - Running with local code

To run it locally and try code changes, rename the `.env_example` file to `.env` and fill in the values it needs. The test settings are kept in `./config`, which git ignores.
You need a `TELEGRAM_TOKEN` and a `TELEGRAM_ADMIN` that are correct and different from the ones of your normal installation.

The folder structure should be:

```
dropbot/
    ├── .env                       # a copy of .env_example with your values
    ├── .env_example
    ├── .dockerignore
    ├── .gitignore
    ├── .github/workflows/ci.yml   # tests, pyflakes and, on every tag, the image
    ├── LICENSE
    ├── README.md
    ├── README_EN.md
    ├── requirements.txt
    ├── requirements-dev.txt
    ├── Dockerfile
    ├── Dockerfile_local
    ├── docker-compose.yaml
    ├── yt-dlp.conf
    ├── src                        # the code of the bot
    │   ├── dropbot.py
    │   ├── config.py              # environment variables and constants
    │   ├── settings.py            # /settings values, validated
    │   ├── store.py               # settings.json in /config
    │   ├── migration.py           # imports the 3.x variables
    │   ├── stats.py               # what is counted for the statistics
    │   ├── state.py
    │   ├── basic.py
    │   ├── fileops.py             # move, rename, delete and search on disk
    │   ├── folders.py             # which folders the bot can save in
    │   ├── logger.py
    │   ├── translations.py
    │   ├── message_queue.py
    │   ├── handlers
    │   │   ├── arrivals.py        # what is done with a download that just arrived
    │   │   ├── files.py           # the browser, the actions on all and /find
    │   │   ├── home.py            # the /start menu
    │   │   ├── inputs.py          # the texts the bot asks for
    │   │   ├── manage.py          # the card of an item
    │   │   ├── navigation.py
    │   │   ├── pages.py           # lists with several pages
    │   │   ├── picker.py          # the folder picker
    │   │   ├── settings.py        # the /settings screens
    │   │   └── trail.py           # where Back goes
    │   ├── services
    │   │   ├── donors_service.py
    │   │   ├── extraction_service.py
    │   │   └── video_service.py
    │   ├── utils
    │   │   ├── buttons.py         # the buttons, their colours and the rows of a list
    │   │   ├── fast_telethon.py
    │   │   ├── file_helpers.py
    │   │   ├── limiter.py
    │   │   ├── mounts.py
    │   │   ├── rich_client.py     # sends the messages with their buttons inside
    │   │   ├── rich_text.py       # from the Markdown of the texts to Telegram's HTML
    │   │   ├── telegram_helpers.py
    │   │   └── unfinished.py      # what to clean after stopping halfway
    │   └── locale
    │       ├── en.json
    │       └── es.json
    ├── dev
    │   └── readme_images.sh       # draws the images of this README again
    └── tests                      # pytest; see below
```

To start it, run in that folder: `docker compose up -d`

To stop and remove it, along with the image it builds: `docker compose down --rmi local`

### Tests

```bash
pip install -r requirements-dev.txt
python -m pytest
```

The tests need neither network nor a real token: they replace the Telegram
client, redirect the download folders and `/config` to a temporary directory,
and yt-dlp and wget with scripts that mimic their output. They run
automatically on every push to `main` and on every pull request, along with
pyflakes; the image is built on every tag.

Conversions, thumbnails and RAR files are tested with real `ffmpeg` and
`unrar`; if they are not installed, those tests are skipped. To run them all
without installing anything, inside the development image (`docker compose build`):

```bash
docker run --rm --entrypoint sh -v "$PWD":/src:ro -w /src dropbot-dropbot -c "pip install -q --break-system-packages -r requirements-dev.txt && python3 -m pytest -q -p no:cacheprovider"
```

With `--cov=src --cov-report=term-missing` you see what is left uncovered. The
fake yt-dlp and wget run from pytest's temporary directory: if `/tmp` is
mounted `noexec`, give it another one with `--basetemp`.
