// Generated with AI for personal use. Do NOT upload to extensions.gnome.org (EGO) unless you understand JavaScript

import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Graphene from 'gi://Graphene';
import St from 'gi://St';

import * as Animation from 'resource:///org/gnome/shell/ui/animation.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const BAR_COUNT = 18;
const BAR_MIN_SCALE = 0.15;
// Scribe's level is 0 at -60 dBFS and 1 at full scale, and speech mostly sits
// between these two. Stretching that span over the bars' height keeps the
// waveform from reading as a row of near-equal bars.
const LEVEL_FLOOR = 0.2;
const LEVEL_CEILING = 0.9;
const FADE_TIME = 150;
const NOTICE_TIME = {info: 2500, error: 5000};
// Distance from the bottom of the work area in the default position, in
// logical pixels. Close to where GNOME's own OSDs sit.
const BOTTOM_MARGIN = 64;

const BUSY_LABEL = {
    transcribing: 'Transcribing…',
    delivering: 'Inserting…',
};

/**
 * The pill that shows what Scribe is doing.
 *
 * It lives in the shell's chrome, so clicking or dragging it never moves the
 * keyboard focus away from the window the transcript is meant for.
 */
export const ScribeIndicator = GObject.registerClass({
    Signals: {
        'stop': {},
        'cancel': {},
    },
}, class ScribeIndicator extends St.BoxLayout {
    constructor(settings) {
        super({
            style_class: 'scribe-indicator',
            reactive: true,
            visible: false,
            opacity: 0,
        });

        this._settings = settings;
        this._state = 'idle';
        this._noticeId = 0;
        this._drag = null;

        this._dot = new St.Widget({
            style_class: 'scribe-indicator-dot',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this.add_child(this._dot);

        this._spinner = new Animation.Spinner(16, {hideOnStop: true});
        this._spinner.y_align = Clutter.ActorAlign.CENTER;
        this.add_child(this._spinner);

        this._icon = new St.Icon({
            style_class: 'scribe-indicator-icon',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this.add_child(this._icon);

        this._waveform = new St.BoxLayout({
            style_class: 'scribe-indicator-waveform',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this.add_child(this._waveform);

        for (let i = 0; i < BAR_COUNT; i++) {
            const bar = new St.Widget({
                style_class: 'scribe-indicator-bar',
                y_align: Clutter.ActorAlign.CENTER,
                pivot_point: new Graphene.Point({x: 0.5, y: 0.5}),
            });
            this._waveform.add_child(bar);
        }

        this._label = new St.Label({
            style_class: 'scribe-indicator-label',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this.add_child(this._label);

        this._cancelButton = new St.Button({
            style_class: 'scribe-indicator-cancel',
            child: new St.Icon({icon_name: 'window-close-symbolic'}),
            accessible_name: 'Cancel',
            y_align: Clutter.ActorAlign.CENTER,
        });
        this._cancelButton.connect('clicked', () => this.emit('cancel'));
        this.add_child(this._cancelButton);

        this.connect('destroy', () => this._onDestroy());
    }

    setState(state) {
        if (state === this._state)
            return;
        this._state = state;

        if (state === 'idle') {
            // A notice may follow straight away; it brings the pill back
            // before this fade has got far.
            this._fadeOut();
            return;
        }

        this._clearNotice();
        const recording = state === 'recording';
        this._showParts({
            dot: recording,
            waveform: recording,
            spinner: !recording,
            label: !recording,
            cancel: state !== 'delivering',
        });
        if (recording)
            this._resetBars();
        else
            this._label.text = BUSY_LABEL[state] ?? '';
        this._fadeIn();
    }

    pushLevel(level) {
        if (this._state !== 'recording')
            return;
        // The waveform scrolls to the left, newest reading on the right.
        const bars = this._waveform.get_children();
        for (let i = 0; i < bars.length - 1; i++)
            bars[i].scale_y = bars[i + 1].scale_y;
        const span = (level - LEVEL_FLOOR) / (LEVEL_CEILING - LEVEL_FLOOR);
        const height = Math.min(Math.max(span, 0), 1);
        bars[bars.length - 1].scale_y = BAR_MIN_SCALE + (1 - BAR_MIN_SCALE) * height;
    }

    showNotice(kind, text) {
        if (this._state !== 'idle')
            return;
        this._clearNotice();
        this._showParts({icon: true, label: true});
        this._icon.icon_name = kind === 'error'
            ? 'dialog-error-symbolic' : 'dialog-information-symbolic';
        if (kind === 'error')
            this._icon.add_style_class_name('error');
        else
            this._icon.remove_style_class_name('error');
        this._label.text = text;
        this._fadeIn();

        this._noticeId = GLib.timeout_add(GLib.PRIORITY_DEFAULT,
            NOTICE_TIME[kind] ?? NOTICE_TIME.info, () => {
                this._noticeId = 0;
                this._fadeOut();
                return GLib.SOURCE_REMOVE;
            });
    }

    _clearNotice() {
        if (this._noticeId) {
            GLib.source_remove(this._noticeId);
            this._noticeId = 0;
        }
    }

    _showParts({dot = false, waveform = false, spinner = false, icon = false,
        label = false, cancel = false}) {
        this._dot.visible = dot;
        this._waveform.visible = waveform;
        this._icon.visible = icon;
        this._label.visible = label;
        this._cancelButton.visible = cancel;
        if (cancel)
            this.add_style_class_name('has-button');
        else
            this.remove_style_class_name('has-button');
        if (spinner)
            this._spinner.play();
        else
            this._spinner.stop();
    }

    _resetBars() {
        for (const bar of this._waveform.get_children())
            bar.scale_y = BAR_MIN_SCALE;
    }

    _fadeIn() {
        if (!this._drag)
            this._place();
        this.remove_all_transitions();
        this.show();
        this.ease({
            opacity: 255,
            duration: FADE_TIME,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
        });
    }

    _fadeOut() {
        this._clearNotice();
        this.remove_all_transitions();
        this.ease({
            opacity: 0,
            duration: FADE_TIME,
            mode: Clutter.AnimationMode.EASE_OUT_QUAD,
            onStopped: isFinished => {
                if (isFinished)
                    this.hide();
            },
        });
    }

    // -- position ---------------------------------------------------------

    _place() {
        const monitor = global.display.get_current_monitor();
        const workArea = Main.layoutManager.getWorkAreaForMonitor(monitor);
        const [, width] = this.get_preferred_width(-1);
        const [, height] = this.get_preferred_height(width);
        const [fx, fy] = this._settings.get_value('position').deepUnpack();

        let cx, cy;
        if (fx < 0 || fy < 0) {
            const {scaleFactor} = St.ThemeContext.get_for_stage(global.stage);
            cx = workArea.x + workArea.width / 2;
            cy = workArea.y + workArea.height - BOTTOM_MARGIN * scaleFactor - height / 2;
        } else {
            cx = workArea.x + fx * workArea.width;
            cy = workArea.y + fy * workArea.height;
        }

        const x = Math.min(Math.max(cx - width / 2, workArea.x),
            workArea.x + workArea.width - width);
        const y = Math.min(Math.max(cy - height / 2, workArea.y),
            workArea.y + workArea.height - height);
        this.set_position(Math.round(x), Math.round(y));
    }

    _savePosition() {
        const monitor = Main.layoutManager.findIndexForActor(this);
        const workArea = Main.layoutManager.getWorkAreaForMonitor(monitor);
        const fx = (this.x + this.width / 2 - workArea.x) / workArea.width;
        const fy = (this.y + this.height / 2 - workArea.y) / workArea.height;
        this._settings.set_value('position', new GLib.Variant('(dd)', [
            Math.min(Math.max(fx, 0), 1),
            Math.min(Math.max(fy, 0), 1),
        ]));
    }

    // -- click and drag ---------------------------------------------------

    vfunc_button_press_event(event) {
        if (event.get_button() !== Clutter.BUTTON_PRIMARY)
            return Clutter.EVENT_PROPAGATE;
        // The press on the cancel button bubbles up to here too; grabbing it
        // would take the release from the button and turn it into a stop.
        if (this._cancelButton.contains(global.stage.get_event_actor(event)))
            return Clutter.EVENT_PROPAGATE;
        const [x, y] = event.get_coords();
        this._drag = {
            startX: x,
            startY: y,
            originX: this.x,
            originY: this.y,
            moved: false,
            grab: global.stage.grab(this),
        };
        return Clutter.EVENT_STOP;
    }

    vfunc_motion_event(event) {
        if (!this._drag)
            return Clutter.EVENT_PROPAGATE;
        const [x, y] = event.get_coords();
        const dx = x - this._drag.startX;
        const dy = y - this._drag.startY;
        if (!this._drag.moved) {
            const threshold = St.Settings.get().drag_threshold;
            if (Math.abs(dx) < threshold && Math.abs(dy) < threshold)
                return Clutter.EVENT_STOP;
            this._drag.moved = true;
        }
        this.set_position(
            Math.round(this._drag.originX + dx),
            Math.round(this._drag.originY + dy));
        return Clutter.EVENT_STOP;
    }

    vfunc_button_release_event(event) {
        if (!this._drag || event.get_button() !== Clutter.BUTTON_PRIMARY)
            return Clutter.EVENT_PROPAGATE;
        const {moved} = this._drag;
        this._endDrag();
        if (moved)
            this._savePosition();
        else if (this._state === 'recording')
            this.emit('stop');
        return Clutter.EVENT_STOP;
    }

    _endDrag() {
        this._drag?.grab.dismiss();
        this._drag = null;
    }

    _onDestroy() {
        this._clearNotice();
        this._endDrag();
    }
});
