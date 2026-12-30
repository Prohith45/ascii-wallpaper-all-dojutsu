#!/usr/bin/env bash
set -euo pipefail

project_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
python="$project_dir/.venv/bin/python"
runtime_dir="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"

if [[ ! -x "$python" ]]; then
    printf 'Create the project virtual environment first. See %s/README.md\n' "$project_dir" >&2
    exit 1
fi

exec 9>"$runtime_dir/dojutsu-wallpaper-launch.lock"
flock 9

uuid=dojutsu-wallpaper@prohith45
if command -v gnome-extensions >/dev/null && gnome-extensions info "$uuid" >/dev/null 2>&1; then
    gnome-extensions enable "$uuid"
fi

"$python" "$project_dir/eye_engine.py" --stop
log="$runtime_dir/dojutsu-wallpaper.log"
nohup "$python" "$project_dir/eye_engine.py" --wallpaper "$@" </dev/null >"$log" 2>&1 9>&- &
wallpaper_pid=$!
for ((attempt = 0; attempt < 100; attempt++)); do
    if ! kill -0 "$wallpaper_pid" 2>/dev/null; then
        cat "$log" >&2
        exit 1
    fi
    if [[ -S "$runtime_dir/dojutsu_wallpaper.sock" ]]; then
        printf 'Wallpaper started (PID %s). Log %s\n' "$wallpaper_pid" "$log"
        exit 0
    fi
    sleep .05
done
printf 'Wallpaper socket did not appear. See %s\n' "$log" >&2
exit 1
