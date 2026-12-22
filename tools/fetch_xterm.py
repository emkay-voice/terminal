#!/usr/bin/env python3
"""Fetch xterm.js into emkay_terminal/web/xterm/: the window a page shows the terminal in (emkay_terminal.web).

xterm.js and two of its addons (MIT), the versions Emkay has (its package.json),
from npm; their sha256 is checked and the house serves them itself. The images
run this when they are built, as tools/fetch_gui_web.py.

Usage: python tools/fetch_xterm.py [dest]
"""
import hashlib
import io
import pathlib
import shutil
import sys
import tarfile
import urllib.request

#: package -> (version, sha256 of its tarball, {file in it: name here})
PACKAGES = {
    "xterm": ("6.0.0", "908e66e04af6c8dc6b00dd3b54de088e2e81e5ed866284fd6c2fb3c2d1c7a3f6",
              {"lib/xterm.mjs": "xterm.mjs", "css/xterm.css": "xterm.css", "LICENSE": "LICENSE"}),
    "addon-fit": ("0.11.0", "26003b4517a132b64e4ff228fd88a5fda3fff5e606c76093f6dcff772e9ecec0", {"lib/addon-fit.mjs": "addon-fit.mjs"}),
    "addon-web-links": ("0.12.0", "bf463cfff1af4bb1903509830c62ed06bcd0589039f15ea5fba71d7bae5a86da", {"lib/addon-web-links.mjs": "addon-web-links.mjs"}),
}
REPO = pathlib.Path(__file__).resolve().parent.parent


def main():
    dest = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else REPO / "emkay_terminal/web/xterm"
    shutil.rmtree(dest, ignore_errors=True)
    dest.mkdir(parents=True)
    for name, (version, sha256, files) in PACKAGES.items():
        url = f"https://registry.npmjs.org/@xterm/{name}/-/{name}-{version}.tgz"
        with urllib.request.urlopen(url) as answer:
            blob = answer.read()
        got = hashlib.sha256(blob).hexdigest()
        if got != sha256:
            sys.exit(f"xterm: {url} has sha256 {got}, expected {sha256}")
        with tarfile.open(fileobj=io.BytesIO(blob)) as tar:
            for path, to in files.items():
                (dest / to).write_bytes(tar.extractfile(f"package/{path}").read())
        print(f"xterm: {name} {version} -> {dest}")


if __name__ == "__main__":
    main()
