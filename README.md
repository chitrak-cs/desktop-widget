# macwidgets

**macOS-style desktop widgets for Ubuntu / GNOME**, with a retro coder-gamer desktop theme to go with them.

Twelve frosted-glass widgets with a mirror finish, snapped to a tidy grid on your desktop.
There's also a pixel-art wallpaper, a translucent top bar and a real frosted-glass dock.

![Desktop](screenshots/desktop.jpg)

---

## Widgets

<img src="screenshots/widgets.png" align="right" width="420" alt="The widgets">

| Widget | What it shows |
|---|---|
| **Clock** | Analog clock with a sweeping second hand |
| **Calendar** | Month view, today highlighted |
| **Now Playing** | Current track from any MPRIS player (Spotify, browsers, VLC…), with album art and controls |
| **PairPlay** | Send each app's sound to its own output: tap an app to move it to the next device (headphones, speaker, HDMI, Bluetooth), or past the last one to **Both / All** to play it on every device at once (two Bluetooth speakers work too). With nothing playing, tap an output to make it the default |
| **Visualizer** | Live music spectrum bars, only while something is playing |
| **System** | CPU, memory, disk and battery rings |
| **To-Do** | Click to tick tasks off; backed by a plain `todo.md` you can edit anywhere |
| **Weather** | Current conditions and the next hours ([Open-Meteo](https://open-meteo.com), no API key) |
| **Screen Time** | Today's time per app and an hourly chart, like macOS Screen Time |
| **Claude** | Ask Claude, start a new chat, or open Claude Code |
| **GitHub** | Your contribution heatmap and streak (via the `gh` CLI) |
| **Net Speed** | Live download/upload speed with a one-minute graph |
| **Dev Ports** | Local dev servers and databases with status lights; click one to open it |

<br clear="right">

### Built for developers

![Net Speed and Dev Ports](screenshots/dev-pair.png)

**Dev Ports** lists servers listening on ports 1024–32767, named after the project folder they were started from.
- 🟢 **Green:** a web server. Click it to open `http://localhost:PORT`.
- 🔵 **Blue:** a database or other service.
- 🔴 **Red:** stopped in the last two minutes, so a crashed dev server doesn't vanish silently.

Docker containers are named too.

**Net Speed** counts only real network hardware (Wi-Fi, Ethernet), so VPN and Docker traffic isn't counted twice.

---

## Desktop theme (optional)

![Glass dock](screenshots/glass-dock.png)

`theme/apply_mac_look.sh` gives GNOME a matching look:

- **Wallpaper:** "Liquid Glass", glossy ribbons over glowing color, made so the frosted widgets pick up color behind them. For a darker take: `python3 theme/make_wallpaper_liquid.py --mood midnight`. Or run with `WALLPAPER=arcade` for the pixel-art one (a gamepad in code braces and a game HUD). Both are drawn at your exact screen size.
- **Glass dock:** a floating dock with a **real frosted-glass blur** behind it, done with GNOME's own `Shell.BlurEffect` in a small bundled extension. It floats over your windows without taking screen space. A **Dock** tile in Quick Settings (the top-right menu) hides or shows it; its arrow switches between *Always shown* and *Auto-hide*.
- **Mission Control overview:** press **Super** and the desktop blurs away behind your windows. The search bar, window titles and app grid get the same mirror-glass finish as the widgets.
- **Top bar:** translucent, and the **Quick Settings** menu (top right) gets the same mirror-glass finish.
- **Colors:** the blue accent on Yaru, plus the weekday in the clock.

Every setting it changes is backed up first. `theme/restore_look.sh` puts everything back.

---

## Requirements

- **Ubuntu 24.04 / GNOME 46** (other GNOME versions may work)
- **An X11 session.** On Wayland, apps can't position their own windows, so the widgets can't be placed. Choose *Ubuntu on Xorg* at the login screen.
- **Python 3** with GTK 3 bindings, cairo, Pillow and psutil:

```bash
sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-wnck-3.0 python3-pil python3-psutil
```

Optional, for the widgets that use them:

| Tool | Used by |
|---|---|
| [`gh`](https://cli.github.com) (logged in with `gh auth login`) | GitHub |
| `pw-record` (PipeWire, preinstalled on Ubuntu) | Visualizer |
| `pw-dump`, `pw-metadata`, `pw-link`, `wpctl` (PipeWire, preinstalled) | PairPlay |
| `nmcli` (NetworkManager, preinstalled) | Net Speed's network name |
| `docker` | Dev Ports' container names |
| [Claude desktop app / Claude Code](https://claude.ai/download) | Claude |

## Install

```bash
git clone https://github.com/<you>/macwidgets.git
cd macwidgets
./install.sh
```

This starts the widgets and adds them to your login startup. To apply the theme too:

```bash
./theme/apply_mac_look.sh
```

Then press **Alt+F2**, type `r` and press **Enter** to restart GNOME Shell, which loads the glass dock and top bar. Your windows stay open.

## Using it

- **Move a widget:** drag it. It snaps to the nearest free grid cell and stays there, even across GNOME Shell restarts.
- **Right-click** any widget for its own options, plus **Lock Widget Positions**, **Reset Layout**, **Appearance** (auto / light / dark) and **Edit config.json…**
- **Weather:** click the widget to set your city.
- **To-Do:** click a task to tick it off, or **+** to add one. You can also edit `todo.md` in any editor; the widget updates live.

## Configuration

`config.json` is created on first run. The main options:

| Key | Default | Meaning |
|---|---|---|
| `widgets` | all 12 | Which widgets to show; their order is the default layout |
| `appearance` | `"auto"` | `auto` follows GNOME's dark style, or force `light` / `dark` |
| `finish` | `"mirror"` | `mirror` (gloss and a chrome edge) or `glass` (plain frosted) |
| `unit` / `gap` | `170` / `18` | Size of a small widget and the gap between widgets, in px |
| `anchor` / `margin` | `"left"` / `[24, 24]` | Which screen edge the grid starts from, and its distance from it |
| `snap_to_grid` | `true` | Snap dropped widgets to the grid |
| `clock_24h` | `false` | 24-hour clock |
| `week_starts_on` | `"sunday"` | `sunday` or `monday` |
| `todo_file` | `"todo.md"` | Path to the to-do list (relative to this folder, or absolute) |
| `weather` | empty | `city`, or `latitude`/`longitude`, plus `units` (`celsius`/`fahrenheit`) |

Widget positions are saved in `~/.config/macwidgets/state.json`.

## Privacy

Everything runs locally. Nothing is sent anywhere except:
- **Weather:** your city name and coordinates go to Open-Meteo, only once you set a city.
- **GitHub:** your own `gh` CLI talks to GitHub.

Two widgets read data that stays on your machine:
- **Screen Time** samples the focused app every 5 seconds and skips time when you've been idle for 2+ minutes. It stores one small file per day in `~/.local/share/macwidgets/screentime/`.
- **Visualizer** listens to your speaker output **only while music is playing**, and never records or saves it. GNOME shows its microphone indicator while it listens.

## Uninstall

```bash
./uninstall.sh
```

```bash
./theme/restore_look.sh
```

`uninstall.sh` stops the widgets and removes them from startup. `restore_look.sh` restores your original wallpaper, dock and theme settings.

## Project layout

```
macwidgets.py            entry point
mw/                      the widgets
  base.py                glass card window, mirror finish, drag + snap, menu
  app.py                 app, grid layout, preview renderer
  glass.py               blurred-wallpaper "frosted glass" backdrop
  draw.py                text, rings, icons
  <widget>.py            one file per widget
theme/
  apply_mac_look.sh      apply the desktop theme (backs up first)
  restore_look.sh        undo it
  make_wallpaper_liquid.py   "Liquid Glass" wallpaper generator (default)
  make_wallpaper_arcade.py   pixel-art wallpaper generator
  make_glass_assets.py   draws the mirror-glass images (overview, Quick Settings)
  topbar-extension/      GNOME Shell extension: top bar, glass dock, overview
install.sh / uninstall.sh
```

Render all widgets over your wallpaper into a PNG, without opening any windows:

```bash
python3 macwidgets.py --preview preview.png
```
