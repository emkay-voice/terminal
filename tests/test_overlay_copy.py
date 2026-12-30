"""A package that can't be written (Emkay's read-only bundle) is copied to the overlay."""
import os
import stat
import sys

from emkay_terminal.overlay import Overlay


def _ro_dist(tmp_path, monkeypatch):
    site = tmp_path / "bundle"
    pkg = site / "ro_skill"
    (pkg / "locale").mkdir(parents=True)
    (pkg / "__init__.py").write_text("WORD = 'original'\n")
    (pkg / "locale" / "hi.dialog").write_text("hello\n")
    info = site / "ro_skill-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: ro-skill\nVersion: 1.0\n")
    (info / "RECORD").write_text("ro_skill/__init__.py,,\nro_skill/locale/hi.dialog,,\n")
    for d in (pkg, pkg / "locale"):
        os.chmod(d, stat.S_IRUSR | stat.S_IXUSR)
    for f in (pkg / "__init__.py", pkg / "locale" / "hi.dialog"):
        os.chmod(f, stat.S_IRUSR)
    monkeypatch.syspath_prepend(str(site))
    return site, pkg, info


def _writable_again(pkg):
    for root, dirs, files in os.walk(pkg):
        os.chmod(root, 0o755)
        for f in files:
            os.chmod(os.path.join(root, f), 0o644)


def test_read_only_package_is_copied(tmp_path, monkeypatch):
    site, pkg, info = _ro_dist(tmp_path, monkeypatch)
    ov = Overlay(str(tmp_path / "ov"))
    try:
        target = ov.before_write(str(pkg / "locale" / "hi.dialog"))
        assert target == os.path.join(ov.site, "ro_skill", "locale", "hi.dialog")
        assert sys.path[0] == ov.site
        with open(target, "w") as f:
            f.write("hi there\n")
        ov.after_write(target)
        assert (pkg / "locale" / "hi.dialog").read_text() == "hello\n"     # the bundle is untouched
        assert "+hi there" in ov.diff("ro-skill")
        # the next file of the same package goes into the same copy
        assert ov.before_write(os.path.join(ov.site, "ro_skill", "__init__.py")).startswith(ov.site)
        # a new start: the copy is used again
        sys.path.remove(ov.site)
        fresh = Overlay(str(tmp_path / "ov"))
        assert fresh.apply()["applied"] == 2
        assert sys.path[0] == fresh.site
        # reset: the copy goes, the bundle's package is used again
        assert fresh.reset("ro-skill") == 2
        assert not os.path.exists(os.path.join(fresh.site, "ro_skill"))
    finally:
        _writable_again(pkg)
        while ov.site in sys.path:
            sys.path.remove(ov.site)


def test_diff_of_a_file_without_a_last_line_break(tmp_path, monkeypatch):
    # the new line is a line of its own, not the end of the one that went
    site, pkg, info = _ro_dist(tmp_path, monkeypatch)
    original = pkg / "locale" / "hi.dialog"
    os.chmod(original, 0o644)
    original.write_text("hello\ngood day")
    os.chmod(original, 0o444)
    ov = Overlay(str(tmp_path / "ov"))
    try:
        target = ov.before_write(str(original))
        with open(target, "w") as f:
            f.write("hi there")
        ov.after_write(target)
        assert ov.diff("ro-skill").splitlines()[-3:] == ["-hello", "-good day", "+hi there"]
    finally:
        _writable_again(pkg)
        while ov.site in sys.path:
            sys.path.remove(ov.site)


def test_copy_of_an_old_version_goes(tmp_path, monkeypatch):
    site, pkg, info = _ro_dist(tmp_path, monkeypatch)
    ov = Overlay(str(tmp_path / "ov"))
    try:
        target = ov.before_write(str(pkg / "locale" / "hi.dialog"))
        with open(target, "w") as f:
            f.write("mine\n")
        ov.after_write(target)
        os.chmod(info, 0o755)
        (info / "METADATA").write_text("Metadata-Version: 2.1\nName: ro-skill\nVersion: 2.0\n")
        res = Overlay(str(tmp_path / "ov")).apply()
        assert res["applied"] == 0 and len(res["stale"]) == 1
        assert not os.path.exists(os.path.join(ov.site, "ro_skill"))
        assert "+mine" in ov.diff()
    finally:
        _writable_again(pkg)
        while ov.site in sys.path:
            sys.path.remove(ov.site)


def test_owner_without_reading_every_package(tmp_path):
    # in a browser, reading every package's file list takes minutes: the package
    # named like the folder is looked at first
    import pluggy
    ov = Overlay(store=str(tmp_path))
    ov._packages = lambda: (_ for _ in ()).throw(AssertionError("read every package"))
    package, _, _, path = ov.owner(pluggy.__file__)
    assert package.lower() == "pluggy" and path.startswith("pluggy" + os.sep)


def test_a_new_file_in_a_read_only_package(tmp_path, monkeypatch):
    # echo … >> a file that isn't in the skill yet: it goes into the copy
    from emkay_terminal.fs import FS
    site, pkg, info = _ro_dist(tmp_path, monkeypatch)
    ov = Overlay(str(tmp_path / "ov"))
    try:
        import ro_skill  # noqa: F401 – Emkay has the skill imported (from the bundle) before
        fs = FS(type("Host", (), {"skill_dirs": lambda self: {}})(), overlay=ov)
        fs.write_text(str(pkg / "locale" / "probe.dialog"), "Probe was here\n", append=True)
        copy = os.path.join(ov.site, "ro_skill", "locale", "probe.dialog")
        assert open(copy).read() == "Probe was here\n"
        assert not (pkg / "locale" / "probe.dialog").exists()      # the bundle is untouched
        assert "+Probe was here" in ov.diff("ro-skill")
        # the skill's folder is the copy now, even though it was imported from the bundle
        from emkay_terminal.host import _module_dir
        assert _module_dir("ro_skill") == os.path.join(ov.site, "ro_skill")
    finally:
        sys.modules.pop("ro_skill", None)
        _writable_again(pkg)
        while ov.site in sys.path:
            sys.path.remove(ov.site)


def test_folder_that_only_looks_writable_is_copied(tmp_path, monkeypatch):
    """Emkay's bundle: the mode says writable, a new file is refused all the same."""
    import builtins
    from emkay_terminal import overlay as overlay_mod
    site, pkg, info = _ro_dist(tmp_path, monkeypatch)
    _writable_again(pkg)                      # the mode says yes …
    real_open = builtins.open
    bundle = str(pkg)

    def refusing_open(file, mode="r", *a, **kw):   # … the file system says no
        if str(file).startswith(bundle) and any(c in mode for c in "wa"):
            raise PermissionError(1, "Operation not permitted", str(file))
        return real_open(file, mode, *a, **kw)

    monkeypatch.setattr(builtins, "open", refusing_open)
    ov = Overlay(str(tmp_path / "ov"))
    try:
        new_file = str(pkg / "locale" / "probe.dialog")
        assert not overlay_mod._writable(new_file)
        assert not overlay_mod._writable(str(pkg / "locale" / "hi.dialog"))
        target = ov.before_write(new_file)
        assert target == os.path.join(ov.site, "ro_skill", "locale", "probe.dialog")
    finally:
        monkeypatch.undo()
        while ov.site in sys.path:
            sys.path.remove(ov.site)


def test_writable_folder_is_written_in_place(tmp_path):
    from emkay_terminal import overlay as overlay_mod
    (tmp_path / "a").mkdir()
    assert overlay_mod._writable(str(tmp_path / "a" / "new.txt"))
    assert not os.listdir(tmp_path / "a")      # the try leaves nothing behind


def test_a_file_that_opens_but_refuses_the_first_byte(tmp_path, monkeypatch):
    # Emkay's bundle opens a skill's file for writing, and says no (EIO) when something
    # is written: the package is copied, as with a folder that can't be written
    site, pkg, info = _ro_dist(tmp_path, monkeypatch)
    os.chmod(pkg / "__init__.py", 0o644)          # opens, but its folder takes no new file
    ov = Overlay(str(tmp_path / "ov"))
    try:
        assert ov.before_write(str(pkg / "__init__.py")) == os.path.join(ov.site, "ro_skill", "__init__.py")
    finally:
        _writable_again(pkg)
        while ov.site in sys.path:
            sys.path.remove(ov.site)


def test_the_next_edit_builds_on_the_last_one(tmp_path, monkeypatch):
    # the bundle's file is still there, as it came: its path must give the edited file,
    # or the second edit starts from the original and the first one is lost
    from emkay_terminal.fs import FS
    site, pkg, info = _ro_dist(tmp_path, monkeypatch)
    ov = Overlay(str(tmp_path / "ov"))
    path = str(pkg / "locale" / "hi.dialog")
    try:
        fs = FS(type("Host", (), {"skill_dirs": lambda self: {}})(), overlay=ov)
        assert fs.read_text(path) == "hello\n"
        fs.write_text(path, "hello\nfirst\n")
        assert fs.read_text(path) == "hello\nfirst\n"
        # another terminal, or Emkay Code's editor, with an overlay of its own
        other = FS(type("Host", (), {"skill_dirs": lambda self: {}})(), overlay=Overlay(str(tmp_path / "ov")))
        other.write_text(path, other.read_text(path) + "second\n")
        assert fs.read_text(path) == "hello\nfirst\nsecond\n"
        assert fs.read_text(str(pkg / "__init__.py")) == "WORD = 'original'\n"     # not edited, the same
        assert (pkg / "locale" / "hi.dialog").read_text() == "hello\n"             # the bundle is untouched
        # taken back: the original again
        ov.reset("ro-skill")
        assert fs.read_text(path) == other.read_text(path) == "hello\n"
    finally:
        _writable_again(pkg)
        while ov.site in sys.path:
            sys.path.remove(ov.site)
