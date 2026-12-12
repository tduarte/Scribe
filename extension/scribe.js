// Generated with AI for personal use. Do NOT upload to extensions.gnome.org (EGO) unless you understand JavaScript

import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

// Scribe exports this beside org.gtk.Actions on its application object.
// See src/indicator.py in the Scribe repository.
const BUS_NAME = 'io.github.tduarte.Scribe';
const OBJECT_PATH = '/io/github/tduarte/Scribe';

const IndicatorInterface = `
<node>
  <interface name="io.github.tduarte.Scribe.Indicator">
    <property name="State" type="s" access="read"/>
    <property name="Enabled" type="b" access="read"/>
    <signal name="Level">
      <arg name="level" type="d"/>
    </signal>
    <signal name="Notice">
      <arg name="kind" type="s"/>
      <arg name="text" type="s"/>
    </signal>
  </interface>
</node>`;

const IndicatorProxy = Gio.DBusProxy.makeProxyWrapper(IndicatorInterface);

/**
 * Follows Scribe's state over D-Bus, and asks it to stop or cancel.
 *
 * Scribe is never started from here: the proxy does not auto-start the name,
 * and until Scribe appears on the bus its state reads as idle.
 */
export class ScribeClient {
    constructor({onState, onLevel, onNotice}) {
        this._onState = onState;
        this._cancellable = new Gio.Cancellable();

        this._proxy = new IndicatorProxy(
            Gio.DBus.session, BUS_NAME, OBJECT_PATH,
            (_proxy, error) => this._onProxyReady(error),
            this._cancellable,
            Gio.DBusProxyFlags.DO_NOT_AUTO_START);

        this._proxy.connectObject(
            'g-properties-changed', () => this._update(),
            'notify::g-name-owner', () => this._update(),
            this);
        this._levelId = this._proxy.connectSignal('Level',
            (_proxy, _sender, [level]) => onLevel(level));
        this._noticeId = this._proxy.connectSignal('Notice',
            (_proxy, _sender, [kind, text]) => {
                if (this._proxy.Enabled)
                    onNotice(kind, text);
            });
    }

    _onProxyReady(error) {
        if (error) {
            if (!error.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                console.error(`Scribe Indicator: ${error.message}`);
            return;
        }
        this._update();
    }

    _update() {
        const running = this._proxy.g_name_owner !== null;
        const state = running && this._proxy.Enabled ? this._proxy.State : 'idle';
        this._onState(state ?? 'idle');
    }

    activate(action) {
        Gio.DBus.session.call(
            BUS_NAME, OBJECT_PATH, 'org.gtk.Actions', 'Activate',
            new GLib.Variant('(sava{sv})', [action, [], {}]),
            null, Gio.DBusCallFlags.NO_AUTO_START, -1, null,
            (connection, result) => {
                try {
                    connection.call_finish(result);
                } catch (e) {
                    console.error(`Scribe Indicator: could not ${action}: ${e.message}`);
                }
            });
    }

    destroy() {
        this._cancellable.cancel();
        this._proxy.disconnectSignal(this._levelId);
        this._proxy.disconnectSignal(this._noticeId);
        this._proxy.disconnectObject(this);
        this._proxy = null;
    }
}
