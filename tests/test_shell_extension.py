import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from pathlib import Path

import shell_extension as se
from shell_extension import Status, copy_extension, is_installed, status_for


def make_source(root: Path) -> Path:
    src = root / "pkgdata" / "extension" / se.UUID
    (src / "schemas").mkdir(parents=True)
    (src / "metadata.json").write_text('{"uuid": "x"}')
    (src / "extension.js").write_text("export default class {}")
    (src / "schemas" / "gschemas.compiled").write_bytes(b"\0\1")
    return src


def tree(root: Path) -> dict:
    return {str(p.relative_to(root)): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


class TestCopy:
    def test_first_install_copies_everything(self, tmp_path):
        src = make_source(tmp_path)
        dst = tmp_path / "ext"
        assert copy_extension(src, dst) is True
        assert tree(dst) == tree(src)
        assert is_installed(dst)

    def test_an_identical_copy_is_left_alone(self, tmp_path):
        src = make_source(tmp_path)
        dst = tmp_path / "ext"
        copy_extension(src, dst)
        before = (dst / "extension.js").stat().st_mtime_ns
        assert copy_extension(src, dst) is False
        assert (dst / "extension.js").stat().st_mtime_ns == before

    def test_an_update_replaces_changed_files_and_drops_old_ones(self, tmp_path):
        src = make_source(tmp_path)
        dst = tmp_path / "ext"
        copy_extension(src, dst)
        (dst / "old.js").write_text("gone in this version")
        (dst / "olddir").mkdir()
        (dst / "olddir" / "f").write_text("x")
        (src / "extension.js").write_text("export default class { v2 }")
        assert copy_extension(src, dst) is True
        assert tree(dst) == tree(src)
        assert not (dst / "olddir").exists()

    def test_no_temporary_files_are_left(self, tmp_path):
        src = make_source(tmp_path)
        dst = tmp_path / "ext"
        copy_extension(src, dst)
        assert not [p for p in dst.rglob(".*.tmp")]

    def test_an_empty_folder_is_not_an_install(self, tmp_path):
        # Flatpak's :create makes the folder on every launch.
        (tmp_path / "ext").mkdir()
        assert not is_installed(tmp_path / "ext")

    def test_a_missing_source_raises(self, tmp_path):
        try:
            copy_extension(tmp_path / "nothing", tmp_path / "ext")
        except FileNotFoundError:
            pass
        else:
            raise AssertionError("expected FileNotFoundError")


class TestRefresh:
    def test_refreshes_only_an_existing_install(self, tmp_path, monkeypatch):
        monkeypatch.setenv("HOST_XDG_DATA_HOME", str(tmp_path / "host"))
        make_source(tmp_path)
        pkgdata = str(tmp_path / "pkgdata")

        se.refresh_installed(pkgdata)
        assert not is_installed(se.install_dir())

        se.install_dir().mkdir(parents=True)
        (se.install_dir() / "metadata.json").write_text("old")
        se.refresh_installed(pkgdata)
        assert (se.install_dir() / "metadata.json").read_text() == '{"uuid": "x"}'

    def test_install_dir_is_on_the_host(self, monkeypatch):
        monkeypatch.setenv("HOST_XDG_DATA_HOME", "/home/u/.local/share")
        assert se.install_dir() == Path(
            "/home/u/.local/share/gnome-shell/extensions") / se.UUID
        monkeypatch.delenv("HOST_XDG_DATA_HOME")
        assert se.install_dir() == Path.home() / ".local/share/gnome-shell/extensions" / se.UUID


class TestStatus:
    def test_no_answer_means_no_shell(self):
        assert status_for(None, installed=True) is Status.NO_SHELL

    def test_unknown_to_the_shell(self):
        assert status_for({}, installed=False) is Status.NOT_INSTALLED
        assert status_for({}, installed=True) is Status.NEEDS_LOGIN

    def test_loaded_but_not_enabled(self):
        info = {"state": float(se.INITIALIZED), "enabled": False}
        assert status_for(info, installed=True) is Status.OFF

    def test_enabled(self):
        info = {"state": float(se.ACTIVE), "enabled": True}
        assert status_for(info, installed=True) is Status.ON

    def test_without_the_enabled_key_the_state_decides(self):
        assert status_for({"state": 1.0}, installed=True) is Status.ON
        assert status_for({"state": 2.0}, installed=True) is Status.OFF

    def test_all_extensions_turned_off(self):
        info = {"state": float(se.INACTIVE), "enabled": True}
        assert status_for(info, installed=True, user_extensions=False) is Status.EXTENSIONS_OFF

    def test_problems(self):
        assert status_for({"state": 4.0}, installed=True) is Status.OUT_OF_DATE
        assert status_for({"state": 3.0}, installed=True) is Status.FAILED
