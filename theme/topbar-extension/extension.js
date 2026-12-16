import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import * as Background from 'resource:///org/gnome/shell/ui/background.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {WorkspaceBackground} from 'resource:///org/gnome/shell/ui/workspace.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {QuickMenuToggle, SystemIndicator} from 'resource:///org/gnome/shell/ui/quickSettings.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

// Most of the look lives in stylesheet.css. This file adds the style classes those rules
// hang on, and gives Ubuntu Dock's background a real frosted-glass blur (GNOME's own
// Shell.BlurEffect, the same effect the lock screen uses), which CSS alone can't do.
// It also gives the Super overview a Mission Control feel: the wallpaper behind it is
// blurred and dimmed, and each workspace's sharp wallpaper fades out as the overview
// opens, so windows float over frosted glass.

const BLUR = 'macwidgets-glass';
const BACKDROP_BLUR = {radius: 60, brightness: 0.55};

// Quick Settings tile "Dock". Click it to show or hide the dock completely (Ubuntu Dock's
// manualhide). Its menu picks how a shown dock behaves:
//   Always shown - floats on top of every window (except fullscreen ones), takes no space
//   Auto-hide    - slides away when a window touches it, back on bottom-edge hover
// Both use Ubuntu Dock's intellihide; only the windows it treats as "in the way" differ.
// (With every hide mode off, Ubuntu Dock would hide itself for good.)
const DOCK_SCHEMA = 'org.gnome.shell.extensions.dash-to-dock';
const DOCK_MODES = [
    {label: 'Always shown', intellihideMode: 'ALWAYS_ON_TOP', autohide: false},
    {label: 'Auto-hide', intellihideMode: 'ALL_WINDOWS', autohide: true},
];

const DockToggle = GObject.registerClass(
class DockToggle extends QuickMenuToggle {
    _init(settings) {
        super._init({title: 'Dock', iconName: 'user-desktop-symbolic', toggleMode: true,
            menuEnabled: true});
        this._settings = settings;
        this.menu.setHeader('user-desktop-symbolic', 'Dock');
        this._items = DOCK_MODES.map(mode => {
            const item = new PopupMenu.PopupMenuItem(mode.label);
            item.connect('activate', () => this._setMode(mode));
            this.menu.addMenuItem(item);
            return item;
        });
        for (const key of ['manualhide', 'autohide', 'intellihide', 'intellihide-mode', 'dock-fixed'])
            settings.connectObject(`changed::${key}`, () => this._sync(), this);
        // toggleMode flips `checked` before 'clicked' fires, so it already holds the new state
        this.connect('clicked', () => settings.set_boolean('manualhide', !this.checked));
        this._sync();
    }

    _setMode(mode) {
        const s = this._settings;
        s.set_boolean('dock-fixed', false);
        s.set_boolean('intellihide', true);
        s.set_string('intellihide-mode', mode.intellihideMode);
        s.set_boolean('autohide', mode.autohide);
        s.set_boolean('manualhide', false);   // picking a mode also shows the dock
    }

    _currentMode() {
        const s = this._settings;
        return DOCK_MODES.find(m => s.get_boolean('intellihide') &&
            s.get_string('intellihide-mode') === m.intellihideMode) ?? null;
    }

    _sync() {
        const hidden = this._settings.get_boolean('manualhide');
        const mode = this._currentMode();
        this.checked = !hidden;
        this.subtitle = hidden ? 'Hidden' : mode?.label ?? 'Custom';
        DOCK_MODES.forEach((m, i) => this._items[i].setOrnament(
            m === mode ? PopupMenu.Ornament.CHECK : PopupMenu.Ornament.NONE));
    }
});

const DockIndicator = GObject.registerClass(
class DockIndicator extends SystemIndicator {
    _init(settings) {
        super._init();
        this.quickSettingsItems.push(new DockToggle(settings));
    }
});

function findDockBackgrounds(actor, found = []) {
    if (actor.has_style_class_name?.('dash-background'))
        found.push(actor);
    for (const child of actor.get_children())
        findDockBackgrounds(child, found);
    return found;
}

export default class MacWidgetsShellLook extends Extension {
    enable() {
        Main.panel.add_style_class_name('macwidgets-translucent');
        Main.layoutManager.uiGroup.add_style_class_name('macwidgets-mirror');
        this._blurred = new Set();
        this._redirects = new Map();
        this._timeouts = new Set();
        // The dock is rebuilt when its settings or the monitors change: re-apply on new chrome.
        this._addedId = Main.layoutManager.uiGroup.connect('child-added', () => this._scanSoon());
        this._scanSoon();
        this._enableOverview();
        this._enableDockToggle();
    }

    _enableDockToggle() {
        const source = Gio.SettingsSchemaSource.get_default();
        if (!source.lookup(DOCK_SCHEMA, true))   // no Ubuntu Dock / Dash to Dock: no tile
            return;
        this._dockIndicator = new DockIndicator(new Gio.Settings({schema_id: DOCK_SCHEMA}));
        Main.panel.statusArea.quickSettings.addExternalIndicator(this._dockIndicator);
    }

    // ---------------------------------------------------------------- overview
    _enableOverview() {
        // A blurred copy of the wallpaper behind everything in the overview.
        this._backdrop = new Meta.BackgroundGroup({name: 'macwidgets-overview-backdrop'});
        Main.layoutManager.overviewGroup.insert_child_at_index(this._backdrop, 0);
        this._bgManagers = [];
        this._buildBackdrop();
        this._monitorsId = Main.layoutManager.connect('monitors-changed', () => this._buildBackdrop());

        // Fade each workspace card's sharp wallpaper as the overview opens. GNOME calls
        // _updateBorderRadius() on every step of the open/close animation, with the
        // progress in _stateAdjustment (0 = desktop, 1 = overview).
        this._cards = new Set();
        const cards = this._cards;
        const original = WorkspaceBackground.prototype._updateBorderRadius;
        this._originalUpdate = original;
        WorkspaceBackground.prototype._updateBorderRadius = function () {
            original.call(this);
            if (!cards.has(this)) {   // GNOME rebuilds the cards on every overview: let them go
                cards.add(this);
                this.connect('destroy', () => cards.delete(this));
            }
            const progress = Math.min(1, Math.max(0, this._stateAdjustment.value));
            this._bin.opacity = Math.round(255 * (1 - progress));
        };
    }

    _buildBackdrop() {
        for (const manager of this._bgManagers)
            manager.destroy();
        this._bgManagers = [];
        Main.layoutManager.monitors.forEach((_monitor, monitorIndex) => {
            const manager = new Background.BackgroundManager({
                container: this._backdrop,
                monitorIndex,
                controlPosition: true,
            });
            // The background actor is replaced when the wallpaper changes: blur the new one.
            const blur = () => manager.backgroundActor.add_effect_with_name(
                BLUR, new Shell.BlurEffect({mode: Shell.BlurMode.ACTOR, ...BACKDROP_BLUR}));
            blur();
            manager.connect('changed', blur);
            this._bgManagers.push(manager);
        });
    }

    _disableOverview() {
        WorkspaceBackground.prototype._updateBorderRadius = this._originalUpdate;
        for (const card of this._cards) {
            if (card._bin)
                card._bin.opacity = 255;
        }
        Main.layoutManager.disconnect(this._monitorsId);
        for (const manager of this._bgManagers)
            manager.destroy();
        this._backdrop.destroy();
        this._cards = this._bgManagers = this._backdrop = this._originalUpdate = null;
    }

    _scanSoon() {
        for (const ms of [0, 1500]) {   // the dock may still be assembling its children
            const id = GLib.timeout_add(GLib.PRIORITY_DEFAULT, ms, () => {
                this._timeouts?.delete(id);
                this._blurDocks();
                return GLib.SOURCE_REMOVE;
            });
            this._timeouts.add(id);
        }
    }

    _blurDocks() {
        for (const container of Main.layoutManager.uiGroup.get_children()) {
            if (container.get_name() !== 'dashtodockContainer')
                continue;
            for (const background of findDockBackgrounds(container)) {
                if (background.get_effect(BLUR))
                    continue;
                // Ubuntu Dock draws #dash into a private offscreen buffer (redirect ALWAYS). A
                // background blur inside it would only see that empty buffer, so use Clutter's
                // default instead: offscreen only while the dock fades. Restored on disable.
                const dash = background.get_parent();
                if (dash && !this._redirects.has(dash)) {
                    this._redirects.set(dash, dash.offscreen_redirect);
                    dash.offscreen_redirect = Clutter.OffscreenRedirect.AUTOMATIC_FOR_OPACITY;
                    dash.connect('destroy', () => this._redirects?.delete(dash));
                }
                // brightness 1: the tint comes from CSS, which respects the rounded corners
                background.add_effect_with_name(BLUR, new Shell.BlurEffect({
                    mode: Shell.BlurMode.BACKGROUND,
                    radius: 40,
                    brightness: 1.0,
                }));
                this._blurred.add(background);
                background.connect('destroy', () => this._blurred?.delete(background));
                console.log(`${this.uuid}: frosted-glass blur attached to the dock`);
            }
        }
    }

    disable() {
        this._disableOverview();
        if (this._dockIndicator) {
            this._dockIndicator.quickSettingsItems.forEach(item => item.destroy());
            this._dockIndicator.destroy();
            this._dockIndicator = null;
        }
        Main.panel.remove_style_class_name('macwidgets-translucent');
        Main.layoutManager.uiGroup.remove_style_class_name('macwidgets-mirror');
        Main.layoutManager.uiGroup.disconnect(this._addedId);
        for (const id of this._timeouts)
            GLib.source_remove(id);
        for (const background of this._blurred)
            background.remove_effect_by_name(BLUR);
        for (const [dash, redirect] of this._redirects)
            dash.offscreen_redirect = redirect;
        this._blurred = null;
        this._redirects = null;
        this._timeouts = null;
    }
}
