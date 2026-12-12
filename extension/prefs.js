// Generated with AI for personal use. Do NOT upload to extensions.gnome.org (EGO) unless you understand JavaScript

import Adw from 'gi://Adw';
import Gtk from 'gi://Gtk';

import {ExtensionPreferences} from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';

export default class ScribeIndicatorPreferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        const settings = this.getSettings();

        const group = new Adw.PreferencesGroup({
            description: 'The indicator appears while Scribe is recording or ' +
                'transcribing. To turn it off, use Scribe’s own preferences.',
        });

        const reset = new Gtk.Button({
            label: 'Reset',
            valign: Gtk.Align.CENTER,
        });
        reset.connect('clicked', () => settings.reset('position'));

        const row = new Adw.ActionRow({
            title: 'Position',
            subtitle: 'Drag the indicator to move it',
        });
        row.add_suffix(reset);
        group.add(row);

        const page = new Adw.PreferencesPage();
        page.add(group);
        window.add(page);

        const updateReset = () => {
            reset.sensitive = settings.get_user_value('position') !== null;
        };
        const changedId = settings.connect('changed::position', updateReset);
        updateReset();
        window.connect('close-request', () => settings.disconnect(changedId));
    }
}
