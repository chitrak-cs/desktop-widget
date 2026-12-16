import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import * as Background from 'resource:///org/gnome/shell/ui/background.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {WorkspaceBackground} from 'resource:///org/gnome/shell/ui/workspace.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

// Most of the look lives in stylesheet.css. This file adds the style classes those rules
// hang on, and gives Ubuntu Dock's background a real frosted-glass blur (GNOME's own
// Shell.BlurEffect, the same effect the lock screen uses), which CSS alone can't do.
// It also gives the Super overview a Mission Control feel: the wallpaper behind it is
// blurred and dimmed, and each workspace's sharp wallpaper fades out as the overview
// opens, so windows float over frosted glass.

const BLUR = 'macwidgets-glass';
const BACKDROP_BLUR = {radius: 60, brightness: 0.55};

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
