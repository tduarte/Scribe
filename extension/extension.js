// Generated with AI for personal use. Do NOT upload to extensions.gnome.org (EGO) unless you understand JavaScript

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

import {ScribeClient} from './scribe.js';
import {ScribeIndicator} from './indicator.js';

export default class ScribeIndicatorExtension extends Extension {
    enable() {
        this._indicator = new ScribeIndicator(this.getSettings());
        Main.layoutManager.addTopChrome(this._indicator);

        this._client = new ScribeClient({
            onState: state => this._indicator.setState(state),
            onLevel: level => this._indicator.pushLevel(level),
            onNotice: (kind, text) => this._indicator.showNotice(kind, text),
        });
        this._indicator.connect('stop', () => this._client.activate('toggle'));
        this._indicator.connect('cancel', () => this._client.activate('cancel'));
    }

    disable() {
        this._client.destroy();
        this._client = null;
        this._indicator.destroy();
        this._indicator = null;
    }
}
