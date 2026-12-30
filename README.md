# 👁️ ASCII Wallpaper — All Dojutsu

![Python](https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white)
![Ubuntu Wayland](https://img.shields.io/badge/Ubuntu-Wayland-E95420?style=flat-square&logo=ubuntu&logoColor=white)
![37 Dojutsu](https://img.shields.io/badge/Dojutsu-37-AD2041?style=flat-square)
[![MIT License](https://img.shields.io/badge/License-MIT-208A55?style=flat-square)](./LICENSE)

A ray-cast ASCII eye for the Ubuntu desktop. It follows your cursor, blinks, and changes its iris when you click. All 37 Naruto-inspired designs are drawn with procedural geometry and shaded with monospace glyphs.

## How it looks

| Three-Tomoe Sharingan | Itachi Mangekyo | Rinnegan |
| :---: | :---: | :---: |
| ![Three dark tomoe in a red ASCII iris](./assets/preview_sharingan.png) | ![A black Mangekyo pinwheel against a red ASCII iris](./assets/preview_mangekyo.png) | ![Concentric rings in a violet ASCII iris](./assets/preview_rinnegan.png) |

## Features

- **37 procedural eyes** grouped into the `all`, `evolution`, `sharingan`, `rinnegan`, and `otsutsuki` packs.
- **3D ray casting** with cursor-driven gaze, corneal highlights, radial iris fibers, fanned lashes, branching veins, and optional animated blood tears.
- **7×11-pixel glyph cells** at 1920×1080, with five material ramps, optical bloom, click ripples, and a fading eye name. Override the grid with `--cell-size W H`.
- **Wayland desktop mode** with a GNOME Shell extension that polls the global pointer at 50 Hz and places the eye behind desktop icons and windows. The manifest lists GNOME Shell 45–51. Start, restart, and stop were tested on GNOME Shell 50.1.
- **Standalone pygame, PNG stills, and silent H.264 export** from the same renderer.

## Quick start on Ubuntu

```bash
git clone https://github.com/Prohith45/ascii-wallpaper-all-dojutsu.git
cd ascii-wallpaper-all-dojutsu
sudo apt install python3-venv python3-gi gir1.2-gtk-3.0 fonts-dejavu-core
/usr/bin/python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install numpy scipy pillow pygame-ce
```

Use the system Python so the virtual environment can import Ubuntu’s GTK 3 bindings.

### Standalone window

```bash
.venv/bin/python eye_engine.py --live --pack evolution --start tomoe3
```

### GNOME Wayland wallpaper

Install the extension into your user extension directory.

```bash
extension_dir="$HOME/.local/share/gnome-shell/extensions/dojutsu-wallpaper@prohith45"
mkdir -p "$extension_dir"
cp gnome-extension/{extension.js,metadata.json} "$extension_dir/"
```

Log out and back in to a GNOME Wayland session so GNOME Shell discovers the extension. Then start the wallpaper from the project directory.

```bash
./start_wallpaper.sh --start tomoe3
```

Run the launcher again to restart the wallpaper. Stop it with `.venv/bin/python eye_engine.py --stop`.

## Controls

| Input | Effect | Mode |
| --- | --- | --- |
| Move mouse | Steer the gaze | Both |
| Left click / `Space` | Next Dojutsu | Click in both modes, key in standalone |
| Right click / `Backspace` | Previous Dojutsu | Click in both modes, key in standalone |
| Middle click / `B` | Blink | Click in both modes, key in standalone |
| `T` | Toggle blood tears | Standalone |
| `Esc` or `Q` | Quit | Standalone |

Wallpaper mouse controls track the pointer across the desktop. Keyboard shortcuts work in the focused standalone window. Desktop commands can also be sent as newline-delimited JSON to `$XDG_RUNTIME_DIR/dojutsu_wallpaper.sock`. Send `{"type":"cmd","cmd":"toggle_tears"}` to toggle tears in wallpaper mode.

## Render stills or video

```bash
.venv/bin/python eye_engine.py --list-eyes
.venv/bin/python eye_engine.py --preview 1 5 9
sudo apt install ffmpeg
.venv/bin/python eye_engine.py --video --output dojutsu_showcase.mp4
```

The default showcase cuts to a new eye every four seconds. The timestamps above capture Sharingan, Mangekyo, and Rinnegan in that order. Use `--pack` or `--start` to change the sequence.

## Project files

| Path | Role |
| --- | --- |
| [`dojutsu.py`](./dojutsu.py) | Iris geometry, colors, and packs |
| [`eye_engine.py`](./eye_engine.py) | Ray caster, ASCII rasterizer, input bridge, and app entry points |
| [`gnome-extension/`](./gnome-extension/) | GNOME desktop-layer integration and pointer polling |
| [`start_wallpaper.sh`](./start_wallpaper.sh) | Detached launcher for Ubuntu Wayland |
| [`assets/`](./assets/) | Full-resolution PNGs from the renderer |

The code and generated previews are available under the [MIT License](./LICENSE).
