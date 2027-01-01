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
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
#: Each plugin, its routes and its rail section, as the core pages had them.
PLUGINS = {"hoa": ("HOA", ("/hoa",)), "home": ("Home", ("/home",)), "koi": ("Koi", ("/koi",)), "mezmo": ("Mezmo", ("/mezmo",)),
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


#: Every plugin of this checkout that serves a page: the ones above and the ones that never were core pages.
ALL = sorted({path.parents[1].name for path in ROOT.glob("*/pages/*.html")})


def entries(prefixes=PLUGINS) -> list[dict]:
    """`sd plugin list --json`'s entries for this checkout's plugins."""
    return [{"prefix": prefix, "root": str(ROOT / prefix), "readable": True,
             "pages": str(ROOT / prefix / "pages")} for prefix in prefixes]


def core_without_ours():
    """The core pages once sd:11260 drops HOA and Home from it."""
    ours = {route for _, routes in PLUGINS.values() for route in routes}
    return tuple(page for page in v2.CORE if not ours & set(page.routes))


class ThePlugins(unittest.TestCase):
    def test_each_manifest_registers_and_lists_its_description(self):
        """`sd plugin add` takes each manifest, mail's too, and `sd plugin list` shows its description (sd:15648)."""
        roots = sorted(path.parent for path in ROOT.glob("*/sd-plugin.json"))
        self.assertLess(set(PLUGINS), {root.name for root in roots}, "every page plugin, and mail")
        with tempfile.TemporaryDirectory() as tmp:
            environ = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=str(Path(tmp) / "config"))

            def sd(*args):
                return subprocess.run([sys.executable, str(PACK / "bin" / "sd"), "plugin", *args],
                                      capture_output=True, text=True, env=environ, timeout=60)

            sd("remove", "skills")  # the pack's built-in page holds the prefix until pack sd:16812
            for root in roots:
                with self.subTest(prefix=root.name):
                    added = sd("add", str(root))
                    self.assertEqual(added.returncode, 0, added.stderr)
                    named = json.loads((root / "sd-plugin.json").read_text(encoding="utf-8")).get("interface", 1)
                    self.assertGreaterEqual(named, 2, "the pack warns on interface 1 (sd:16632)")
            listed = {row["prefix"]: row["description"] for row in json.loads(sd("list", "--json").stdout)}
        for root in roots:
            with self.subTest(prefix=root.name):
                self.assertTrue(listed.get(root.name), "No description")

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

    def test_every_plugin_of_the_checkout_loads_beside_the_others(self):
        """Loaded together, as on the operator's machine: no page is skipped for a route, a section or a file that
        another plugin or the core already holds, and each page's document is a file of its own plugin."""
        self.assertLess(set(PLUGINS), set(ALL), "the plugins that never were core pages are checked too")
        core_assets = {name: kind for name, kind in v2.ASSETS.items() if name not in v2.PLUGIN_ASSETS}
        pages, _, _, loaded, skipped = plugins.load(entries(ALL), core_without_ours(), v2.TYPES, core_assets)
        self.assertEqual(skipped, [])
        self.assertEqual({row["prefix"] for row in loaded}, set(ALL))
        routes = [route for page in pages for route in page.routes]
        self.assertEqual(len(routes), len(set(routes)), "one page per address")

    #: Where each page sits in the rail (sd:15772): `(group, under, after, realm, key)`; None lists it under Plugins.
    RAIL = {"/calendar": ("", "Today", "", "", ""), "/demo": None, "/github": ("Work", "", "", "", "b"),
            "/github/checkouts": ("", "Machines", "", "", ""), "/github/repos": ("", "GitHub", "", "", ""),
            "/hoa": ("", "", "", "hoa", "h"), "/home": ("", "", "", "home", "o"), "/koi": ("", "Home", "", "", ""),
            "/lab": ("", "", "", "", ""), "/ld": None, "/mezmo": ("", "", "", "mezmo", ""), "/mws": ("", "", "", "", ""),
            "/ponytail": ("", "Today", "", "", ""), "/print": ("", "", "", "", ""), "/research": None,
            "/skills": None,  # the core's rail lists the section Skills under Knowledge itself
            "/team": ("Work", "", "", "", "")}

    def test_each_page_sits_where_the_operator_put_it_in_the_rail(self):
        """sd:15772: a page with an `Area` is a dashboard of the rail's Areas group, or its `group`'s, or a sub-entry
        of the entry `under` names; a page that stands for a realm takes that realm's place. One shortcut per page."""
        core_assets = {name: kind for name, kind in v2.ASSETS.items() if name not in v2.PLUGIN_ASSETS}
        pages, _, _, _, skipped = plugins.load(entries(ALL), core_without_ours(), v2.TYPES, core_assets)
        self.assertEqual(skipped, [])
        ours = {page.routes[0]: page for page in pages if (ROOT / page.routes[0].split("/")[1] / "sd-plugin.json").is_file()}
        found = {route: page.area and (page.area.group, page.area.under, page.area.after, page.area.realm, page.area.key)
                 for route, page in ours.items()}
        self.assertEqual(found, self.RAIL)
        for route, page in ours.items():
            with self.subTest(route=route):
                self.assertTrue(page.area is None or page.area.icon, "an area page shows an icon in the rail")
        keys = [page.area.key for page in pages if page.area and page.area.key]
        self.assertEqual(len(keys), len(set(keys)), "two pages share a `g` shortcut")
        # A sub-entry's parent, or the entry a page sits after, is a section some page registers, the core's or a plugin's,
        # the pack's built-in ones included (pack sd:16361).
        sections = {page.section for page in (*core_without_ours(), *pages)}
        sections |= {json.loads(path.read_text(encoding="utf-8"))["name"] for path in (PACK / "plugins").glob("*/sd-plugin.json")}
        for route, page in ours.items():
            for name in filter(None, (page.area.under, page.area.after) if page.area else ()):
                with self.subTest(route=route, parent=name):
                    self.assertIn(name, sections)
        # The operator's names (2026-12-24): Ponytail Board, and each realm page by its plugin's name.
        self.assertEqual({route: ours[route].section for route in ("/ponytail", "/mezmo", "/hoa", "/home", "/koi", "/calendar")},
                         {"/ponytail": "Ponytail Board", "/mezmo": "Mezmo", "/hoa": "HOA", "/home": "Home", "/koi": "Koi",
                          "/calendar": "Calendar"})

    #: What Settings calls each plugin that names itself (sd:15772), in place of its prefix.
    NAMES = {"calendar": "Calendar", "github": "GitHub", "koi": "Koi", "lab": "Gen-AI lab", "ld": "Flags", "mail": "Mail",
             "mws": "World Simulator", "print": "3D-Printing", "skills": "Skills", "team": "Team"}

    def test_a_start_view_that_sums_up_its_page_is_named_overview(self):
        """sd:16077: the sidebar lists Overview first; the ids stay, so a link and a kept view still open."""
        for page, start in (("mws/pages/mws.html", "studio"), ("print/pages/print.html", "printer")):
            with self.subTest(page=page):
                self.assertIn({"id": start, "label": "Overview"}, plugins.page_views(ROOT / page))
                self.assertRegex((ROOT / page).read_text(encoding="utf-8"), rf'<h2 id="{start}-h">Overview</h2>')

    def test_an_area_page_calls_itself_an_area_in_what_it_shows(self):
        """The word is area (sd-workflow sd:16081): no visible text says realm or place."""
        for page in ("mezmo/pages/mezmo.html",):
            text = (ROOT / page).read_text(encoding="utf-8")
            shown = re.sub(r"<!--.*?-->|<code>.*?</code>|<[^>]*>", " ", text, flags=re.S) + " ".join(re.findall(r'data-(?:empty|label)="([^"]*)"', text))
            self.assertNotRegex(shown, r"(?i)\b(realms?|places?)\b")

    def test_an_area_page_links_its_rows_on_the_core_pages_and_draws_none_of_them(self):
        """sd:16140: the core pages list an area's Tasks, Briefs and Reports by their Area pick (sd-workflow sd:15783),
        so no plugin page has a view or a route of its own for them. An area page links there with its area picked."""
        links = ["/tasks", "/decide#view=ideas", "/decide#view=followups", "/briefs?range=all", "/jobs#view=reports", "/issues"]
        rows, areas = {"tasks", "briefs", "reports"}, set()
        for html in sorted(ROOT.glob("*/pages/*.html")):
            text, name = html.read_text(encoding="utf-8"), str(html.relative_to(ROOT))
            with self.subTest(page=name):
                self.assertEqual(rows & set(re.findall(r'data-place-view="([^"]+)"', text)), set())
                area = re.search(r'<body[^>]* data-place="([^"]+)"', text)
                if area:
                    areas.add(area[1])
                    self.assertEqual(re.findall(r'<a href="([^"]+)" data-area-pick="([^"]*)">', text), [(link, area[1]) for link in links])
        self.assertEqual(areas, {"hoa", "home", "mezmo"})
        # The wall display is Home's tiles alone: `enter` hides what only the desk page shows (home.css).
        self.assertRegex((ROOT / "home/pages/home.html").read_text(encoding="utf-8"), r'<p class="why enter">Its rows are on the core pages')
        pages = plugins.load(entries(), core_without_ours(), v2.TYPES, {})[0]
        paths = [api.path for page in pages for api in page.api if api.path]
        self.assertIn("/api/hoa/votes", paths)
        self.assertEqual([path for path in paths if re.fullmatch(r"/api/[^/]+/(tasks|briefs|reports)", path)], [])

    def test_a_plugin_that_names_itself_is_listed_by_that_name(self):
        """Operator, 2026-12-24: print is 3D-Printing and mail is Mail. The manifest's `name` is what `sd plugin list`
        carries and Settings > Plugins shows; a plugin with none goes by its area page's name, else by its prefix."""
        roots = sorted(path.parent for path in ROOT.glob("*/sd-plugin.json"))
        declared = {root.name: json.loads((root / "sd-plugin.json").read_text(encoding="utf-8")).get("name") for root in roots}
        self.assertEqual({prefix: name for prefix, name in declared.items() if name}, self.NAMES)
        with tempfile.TemporaryDirectory() as tmp:
            environ = dict(os.environ, HOME=tmp, XDG_CONFIG_HOME=str(Path(tmp) / "config"))

            def sd(*args):
                return subprocess.run([sys.executable, str(PACK / "bin" / "sd"), "plugin", *args],
                                      capture_output=True, text=True, env=environ, timeout=60)

            sd("remove", "skills")  # the pack's built-in page holds the prefix until pack sd:16812
            for root in roots:
                self.assertEqual(sd("add", str(root)).returncode, 0, root.name)
            # The core lists its built-in plugins too (Messages, Designs, Notes); this checkout's are the ones named here.
            listed = [row for row in json.loads(sd("list", "--json").stdout) if row["prefix"] in declared]
        self.assertEqual({row["prefix"]: row.get("name") for row in listed if row.get("name")}, self.NAMES)
        with mock.patch.object(v2, "CORE", core_without_ours()):
            self.addCleanup(plugins.install, [])
            plugins.install([dict(row, readable=True) for row in listed])
            self.assertEqual(plugins.SKIPPED, [])
            menu = {row["id"]: row["label"] for row in plugins.menu()}
        self.assertEqual({prefix: menu[prefix] for prefix in self.NAMES}, self.NAMES)
        # No name of its own: the area page's name, and for a plugin with no page its prefix.
        self.assertEqual({prefix: menu[prefix] for prefix in ("mezmo", "hoa", "home", "ponytail", "research", "demo")},
                         {"mezmo": "Mezmo", "hoa": "HOA", "home": "Home", "ponytail": "Ponytail Board", "research": "Research", "demo": "Demo"})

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
        for prefix in ALL:
            pages = sorted((ROOT / prefix / "pages").glob("*.html"))
            self.assertTrue(pages, f"{prefix} has its page's HTML")
            for html in pages:
                for name in re.findall(r'(?:src|href)="/ui/([^"?#]+)"', html.read_text(encoding="utf-8")):
                    with self.subTest(html=html.name, name=name):
                        owner, _, rest = name.partition("/")
                        if (ROOT / owner / "sd-plugin.json").is_file():
                            # Its own file, or one of a plugin it needs: Koi links Home's forms and attachments.
                            self.assertTrue((ROOT / owner / "pages" / "static" / rest).is_file(), name)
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
