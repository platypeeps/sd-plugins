"""The HOA and Home plugins serve the pages the dashboard core served (sd:13691).

Each plugin is checked against the core it plugs into, found through `SD_PACK`
or the installed `sd`: its manifest registers through the real `sd plugin add`,
its pages load through the dashboard's own `plugins.load` with no skipped row,
every import its code makes resolves, every file its HTML links exists, and
the HOA download's runner starts the plugin's copy, not the core's.
"""

from __future__ import annotations

import ast
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
#: Each plugin, its routes and its rail section, as the core pages had them.
PLUGINS = {"hoa": ("HOA", ("/hoa",)), "home": ("Home", ("/home",)), "work": ("Work report", ("/work/report",)),
           "research": ("Research", ("/research",)), "demo": ("Demo", ("/demo",))}


def pack() -> Path:
    """The sd-workflow checkout whose dashboard loads the plugins."""
    named = os.environ.get("SD_PACK")
    if named:
        return Path(named).resolve()
    sd = shutil.which("sd")
    if sd is None:
        raise RuntimeError("set SD_PACK to an sd-workflow checkout: no sd on PATH")
    return Path(sd).resolve().parent.parent


PACK = pack()
for part in ("lib", "dashboard"):
    if str(PACK / part) not in sys.path:
        sys.path.insert(0, str(PACK / part))

from sd_dashboard import v2  # noqa: E402
from sd_dashboard.v2 import plugins  # noqa: E402


def entries() -> list[dict]:
    """`sd plugin list --json`'s entries for this checkout's plugins."""
    return [{"prefix": prefix, "root": str(ROOT / prefix), "readable": True,
             "pages": str(ROOT / prefix / "pages")} for prefix in PLUGINS]


def core_without_ours():
    """The core pages once sd:11260 drops HOA and Home from it."""
    ours = {route for _, routes in PLUGINS.values() for route in routes}
    return tuple(page for page in v2.CORE if not ours & set(page.routes))


class ThePlugins(unittest.TestCase):
    def test_each_manifest_registers_through_sd_plugin_add(self):
        with tempfile.TemporaryDirectory() as tmp:
            environ = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=str(Path(tmp) / "config"))
            for prefix in PLUGINS:
                with self.subTest(prefix=prefix):
                    added = subprocess.run([sys.executable, str(PACK / "bin" / "sd"), "plugin", "add",
                                            str(ROOT / prefix)], capture_output=True, text=True, env=environ,
                                           timeout=60)
                    self.assertEqual(added.returncode, 0, added.stderr)

    def test_sd_plugin_list_describes_every_plugin(self):
        """sd:15648: `add` refuses a description that is not one line of 300 characters at most; `list` shows it."""
        manifests = sorted(ROOT.glob("*/sd-plugin.json"))
        self.assertGreater(len(manifests), len(PLUGINS), "every page plugin, and mail, which has no page")
        with tempfile.TemporaryDirectory() as tmp:
            environ = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=str(Path(tmp) / "config"))

            def sd(*args):
                done = subprocess.run([sys.executable, str(PACK / "bin" / "sd"), "plugin", *args],
                                      capture_output=True, text=True, env=environ, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
                return done.stdout

            for manifest in manifests:
                sd("add", str(manifest.parent))
            listed = {row["prefix"]: row["description"] for row in json.loads(sd("list", "--json"))}
        self.assertEqual(set(listed), {manifest.parent.name for manifest in manifests})
        for prefix, description in listed.items():
            with self.subTest(prefix=prefix):
                self.assertTrue(description, "No description")

    def test_the_pages_load_with_nothing_skipped(self):
        core_assets = {name: kind for name, kind in v2.ASSETS.items() if name not in v2.PLUGIN_ASSETS}
        pages, assets, _, loaded, skipped = plugins.load(entries(), core_without_ours(), v2.TYPES, core_assets)
        self.assertEqual(skipped, [])
        self.assertEqual({row["prefix"] for row in loaded}, set(PLUGINS))
        for prefix, (section, routes) in PLUGINS.items():
            with self.subTest(prefix=prefix):
                page = next(page for page in pages if page.routes[0] == routes[0])
                self.assertEqual((page.section, page.routes), (section, routes))
                self.assertTrue(page.api, "its API routes came along")
                self.assertTrue(any(name.startswith(f"{prefix}/") for name in assets), "its static files serve")

    def test_every_import_resolves(self):
        """A moved module's `from . import x` names a sibling in `lib/`; any other import is the core's and exists."""
        files = sorted(ROOT.glob("*/pages/**/*.py"))
        self.assertGreater(len(files), len(PLUGINS), "each plugin has a page and its code")
        for path in files:
            pages = next(parent for parent in path.parents if parent.name == "pages")
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.ImportFrom):
                    continue
                with self.subTest(file=str(path.relative_to(ROOT)), line=node.lineno):
                    if node.level:
                        base = path.parent.joinpath(*[".."] * (node.level - 1)).resolve()
                        target = base.joinpath(*(node.module or "").split(".")) if node.module else base
                        for alias in node.names:
                            self.assertTrue((target / f"{alias.name}.py").is_file() or target.with_suffix(".py").is_file()
                                            or (target / alias.name).is_dir(),
                                            f"{alias.name} from {node.module or '.'} is not in {pages.parent.name}")
                        self.assertIn(pages, [base, *base.parents], "a relative import stays inside the plugin")
                    elif node.module == "__future__":
                        continue
                    else:
                        module = importlib.import_module(node.module)
                        for alias in node.names:
                            self.assertTrue(hasattr(module, alias.name) or importlib.util.find_spec(
                                f"{node.module}.{alias.name}") is not None, f"{node.module}.{alias.name}")

    def test_every_file_the_html_links_exists(self):
        core = set(v2.ASSETS) | {"sections.js"}  # the server builds the rail's script from the pages
        for prefix in PLUGINS:
            static = ROOT / prefix / "pages" / "static"
            pages = sorted((ROOT / prefix / "pages").glob("*.html"))
            self.assertTrue(pages, f"{prefix} has its page's HTML")
            for html in pages:
                for name in re.findall(r'(?:src|href)="/ui/([^"?#]+)"', html.read_text(encoding="utf-8")):
                    with self.subTest(html=html.name, name=name):
                        if name.startswith(f"{prefix}/"):
                            self.assertTrue((static / name.removeprefix(f"{prefix}/")).is_file(), name)
                        else:
                            self.assertTrue(name in core, f"/ui/{name} is not a core asset")

    def test_the_download_runner_starts_the_plugins_copy(self):
        """The core ran `-m sd_dashboard.hoa_download`, the core's copy; the plugin runs its own file."""
        script = ROOT / "hoa" / "pages" / "lib" / "hoa_download.py"
        self.assertTrue(script.is_file(), "the download moved into the plugin")
        plugins.load(entries()[:1], core_without_ours(), v2.TYPES, {})
        download = importlib.import_module("sd_plugin_pages_hoa.lib.hoa_download")
        argv = download.runner("--help")
        self.assertIn(str(script), argv)
        done = subprocess.run(argv, capture_output=True, text=True, cwd=str(ROOT), timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("run mission", done.stdout)


#: The core's HOA and Home modules, which the plugins copied: plugin code calls none of them.
CORE_HOA = frozenset({"hoa_screen", "hoa_attach", "hoa_download", "hoa_phone", "home_screen", "home_map", "home_koi"})
#: The HOA and Home parts of core modules that stay: `sweep`'s hoa realm, `places`' votes, the core tables.
HOA_PARTS = {"sd_dashboard.sweep": {"start", "request", "status", "_runner", "_place", "COMMAND", "SCRIPT", "SECONDS"},
             "sd_dashboard.places": {"write_vote", "votes"}, "sd_db": {"votes", "assets"}}
#: Each use left until its own item lands, with that item. The plugins own the vote and home_asset store (sd:13736).
DEFERRED: dict[tuple[str, str], str] = {}


def core_uses(path: Path) -> set[tuple[str, str]]:
    """Each `(core module, name)` a plugin file uses: imported names, `module.name` reads, and `place_views` kinds."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    bound: dict[str, str] = {}
    uses: set[tuple[str, str]] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and not node.level and node.module and node.module.split(".")[0] in (
                "sd_dashboard", "sd_db"):
            for alias in node.names:
                uses.add((node.module, alias.name))
                bound[alias.asname or alias.name] = f"{node.module}.{alias.name}"
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in ("sd_dashboard", "sd_db"):
                    bound[alias.asname or alias.name] = alias.name
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in bound:
            uses.add((bound[node.value.id], node.attr))
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "place_views":
            kinds = {c.value for arg in node.args for c in ast.walk(arg) if isinstance(c, ast.Constant)}
            uses |= {("sd_dashboard.places", kind) for kind in kinds}
    return uses


class TheCutover(unittest.TestCase):
    """Review of build/sd-3596: the plugins called the core's HOA code (the sweep's hoa realm, `hoa_attach`), so the
    cutover broke the sweep and the attachments. Plugin code calls none of it but `DEFERRED`."""

    def test_plugin_code_calls_no_core_hoa_or_home_code(self):
        files = sorted(ROOT.glob("*/pages/**/*.py"))
        self.assertTrue(files)
        for path in files:
            for module, name in sorted(core_uses(path)):
                where = f"{path.relative_to(ROOT)}: {module}.{name}"
                with self.subTest(use=where):
                    self.assertFalse(module.removeprefix("sd_dashboard.") in CORE_HOA
                                     or (module == "sd_dashboard" and name in CORE_HOA), f"{where} is core HOA code")
                    if name in HOA_PARTS.get(module, ()):
                        self.assertIn((module, name), DEFERRED, f"{where} is the core's HOA part")

    def test_the_tests_need_no_core_hoa_or_home_module(self):
        """Pack sd:11260 deletes the core's copies: a test that imports one fails at import once it lands (sd:14966)."""
        files = sorted((ROOT / "tests").glob("*.py"))
        self.assertTrue(files)
        for path in files:
            for module, name in sorted(core_uses(path)):
                with self.subTest(use=f"{path.relative_to(ROOT)}: {module}.{name}"):
                    self.assertFalse(module.removeprefix("sd_dashboard.") in CORE_HOA
                                     or (module == "sd_dashboard" and name in CORE_HOA))

    def test_no_plugin_names_the_deleted_koi_sync(self):
        """Pack sd:11260 deletes `dashboard.sh koi-sync`; the Koi view's sync is the page's alone (sd:14966)."""
        for path in sorted(ROOT.glob("*/pages/**/*.py")):
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertFalse("koi-sync" in path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
