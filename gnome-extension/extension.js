import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const TITLE = 'DojutsuLiveWallpaper';
const BUTTONS = [
    [Clutter.ModifierType.BUTTON1_MASK, 1],
    [Clutter.ModifierType.BUTTON2_MASK, 2],
    [Clutter.ModifierType.BUTTON3_MASK, 3],
];

export default class DojutsuWallpaper extends Extension {
    enable() {
        this._cancel = new Gio.Cancellable();
        this._client = new Gio.SocketClient();
        this._address = new Gio.UnixSocketAddress({
            path: GLib.build_filenamev([GLib.get_user_runtime_dir(), 'dojutsu_wallpaper.sock']),
        });
        this._windows = new Map();
        this._signals = [];
        this._input = null;
        this._connection = null;
        this._busy = false;
        this._attempt = 0;
        this._move = null;
        this._clicks = [];
        this._repairId = 0;
        this._encoder = new TextEncoder();
        this._watch(global.display, 'window-created', (_display, win) => this._watchWindow(win));
        this._watch(global.display, 'restacked', () => this._repair());
        this._watch(global.window_manager, 'map', (_manager, actor) => {
            this._watchWindow(actor.get_meta_window());
            this._repair();
        });
        for (const win of global.display.list_all_windows())
            this._watchWindow(win);
        this._pollId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 20, () => {
            this._pollPointer();
            return GLib.SOURCE_CONTINUE;
        });
    }

    disable() {
        this._cancel.cancel();
        this._cancel = null;
        GLib.source_remove(this._pollId);
        if (this._repairId)
            GLib.source_remove(this._repairId);
        this._repairId = 0;
        for (const [object, id] of this._signals)
            object.disconnect(id);
        for (const [win, entry] of this._windows)
            this._forgetWindow(win, entry, true);
        this._windows.clear();
        this._signals = [];
        this._disconnectInput();
        this._client = null;
        this._address = null;
        this._encoder = null;
    }

    _watch(object, signal, callback) {
        this._signals.push([object, object.connect(signal, callback)]);
    }

    _watchWindow(win) {
        if (!win || this._windows.has(win))
            return;
        const entry = {actor: null, actorSignals: [], titleId: 0, unmanagedId: 0};
        this._windows.set(win, entry);
        entry.titleId = win.connect('notify::title', () => this._repair());
        entry.unmanagedId = win.connect('unmanaged', () => {
            this._forgetWindow(win, entry, false);
            this._windows.delete(win);
        });
        if (win.get_title() === TITLE)
            this._repair();
    }

    _repair() {
        if (!this._cancel || this._repairId || this._placing)
            return;
        this._repairId = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._repairId = 0;
            this._placing = true;
            try {
                for (const [win, entry] of this._windows) {
                    if (win.get_title() === TITLE)
                        this._placeWindow(win, entry);
                    else if (entry.actor)
                        this._releaseActor(win, entry, true);
                }
            } finally {
                this._placing = false;
            }
            return GLib.SOURCE_REMOVE;
        });
    }

    _placeWindow(win, entry) {
        const actor = win.get_compositor_private();
        const background = Main.layoutManager._backgroundGroup;
        if (!actor || !background)
            return;

        if (entry.actor !== actor) {
            this._releaseActor(win, entry, false);
            entry.actor = actor;
            entry.parent = actor.get_parent();
            entry.reactive = actor.reactive;
            entry.type = win.get_window_type();
            entry.sticky = win.is_on_all_workspaces();
            entry.frame = win.get_frame_rect();
            entry.actorSignals = [
                actor.connect('notify::visible', () => this._repair()),
                actor.connect('parent-set', () => this._repair()),
                actor.connect('destroy', () => {
                    entry.actor = null;
                    entry.actorSignals = [];
                }),
            ];
        }

        if (win.get_window_type() !== Meta.WindowType.DESKTOP && typeof win.set_type === 'function')
            win.set_type(Meta.WindowType.DESKTOP);
        if (!win.is_on_all_workspaces())
            win.stick();
        if (win.minimized)
            win.unminimize();
        const monitor = Main.layoutManager.primaryMonitor;
        const bounds = win.get_frame_rect();
        if (monitor && (bounds.x !== monitor.x || bounds.y !== monitor.y))
            win.move_frame(false, monitor.x, monitor.y);
        actor.set_reactive(false);
        if (actor.get_parent() !== background) {
            actor.get_parent()?.remove_child(actor);
            background.add_child(actor);
        }
        if (monitor && (actor.x !== monitor.x || actor.y !== monitor.y))
            actor.set_position(monitor.x, monitor.y);
        if (background.get_last_child() !== actor)
            background.set_child_above_sibling(actor, null);
        if (!actor.visible)
            actor.show();
    }

    _releaseActor(win, entry, restore) {
        const actor = entry.actor;
        if (!actor)
            return;
        for (const id of entry.actorSignals)
            actor.disconnect(id);
        entry.actorSignals = [];
        entry.actor = null;
        if (!restore)
            return;
        const parent = entry.parent ?? global.window_group;
        if (parent && actor.get_parent() !== parent) {
            actor.get_parent()?.remove_child(actor);
            parent.add_child(actor);
        }
        actor.set_reactive(entry.reactive);
        if (typeof win.set_type === 'function' && win.get_window_type() !== entry.type)
            win.set_type(entry.type);
        if (!entry.sticky)
            win.unstick();
        const bounds = win.get_frame_rect();
        if (bounds.x !== entry.frame.x || bounds.y !== entry.frame.y)
            win.move_frame(false, entry.frame.x, entry.frame.y);
    }

    _forgetWindow(win, entry, restore) {
        win.disconnect(entry.titleId);
        win.disconnect(entry.unmanagedId);
        this._releaseActor(win, entry, restore);
    }

    _pollPointer() {
        const [x, y, mods] = global.get_pointer();
        const previous = this._input;
        this._input = {x, y, mods};
        if (!this._connection) {
            this._connectInput();
            return;
        }
        if (!previous || previous.x !== x || previous.y !== y)
            this._move = {type: 'move', x, y};
        const pressed = mods & ~(previous?.mods ?? mods);
        for (const [mask, button] of BUTTONS) {
            if ((pressed & mask) && this._clicks.length < 16)
                this._clicks.push({type: 'click', button, x, y});
        }
        this._flushInput();
    }

    _connectInput() {
        const now = GLib.get_monotonic_time();
        if (this._busy || now < this._attempt)
            return;
        this._attempt = now + 500_000;
        this._busy = true;
        const cancel = this._cancel;
        this._client.connect_async(this._address, cancel, (client, result) => {
            let connection;
            try {
                connection = client.connect_finish(result);
            } catch (error) {
                if (this._cancel === cancel)
                    this._busy = false;
                return;
            }
            if (this._cancel !== cancel) {
                connection.close_async(GLib.PRIORITY_DEFAULT, null, null);
                return;
            }
            this._connection = connection;
            this._busy = false;
            const {x, y} = this._input;
            this._move = {type: 'move', x, y};
            this._flushInput();
        });
    }

    _flushInput() {
        if (!this._connection || this._busy || (!this._move && !this._clicks.length))
            return;
        const messages = this._clicks.splice(0);
        if (this._move)
            messages.push(this._move);
        this._move = null;
        const bytes = this._encoder.encode(messages.map(message => JSON.stringify(message)).join('\n') + '\n');
        const cancel = this._cancel;
        const stream = this._connection.get_output_stream();
        this._busy = true;
        stream.write_all_async(bytes, GLib.PRIORITY_DEFAULT, cancel, (output, result) => {
            try {
                output.write_all_finish(result);
            } catch (error) {
                if (this._cancel === cancel)
                    this._disconnectInput();
                return;
            }
            if (this._cancel === cancel) {
                this._busy = false;
                this._flushInput();
            }
        });
    }

    _disconnectInput() {
        this._connection?.close_async(GLib.PRIORITY_DEFAULT, null, null);
        this._connection = null;
        this._busy = false;
        this._move = null;
        this._clicks = [];
    }
}
