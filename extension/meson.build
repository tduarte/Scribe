# A copy of the extension inside the app, which Scribe's preferences install
# into ~/.local/share/gnome-shell/extensions (src/shell_extension.py).
# build-aux/pack-extension.sh makes the zip for installing it by hand.
ext_uuid = 'scribe-indicator@tduarte.github.io'
ext_dir  = pkgdatadir / 'extension' / ext_uuid

install_data(
  [
    'extension.js',
    'indicator.js',
    'metadata.json',
    'prefs.js',
    'scribe.js',
    'stylesheet.css',
  ],
  install_dir: ext_dir,
)

ext_schema = 'schemas/org.gnome.shell.extensions.scribe-indicator.gschema.xml'
install_data(ext_schema, install_dir: ext_dir / 'schemas')

# The extension reads its settings from schemas/gschemas.compiled.
custom_target('extension-schemas',
  input:       ext_schema,
  output:      'gschemas.compiled',
  command:     [find_program('glib-compile-schemas'), '--strict',
                '--targetdir=@OUTDIR@', '@CURRENT_SOURCE_DIR@' / 'schemas'],
  install:     true,
  install_dir: ext_dir / 'schemas',
)
