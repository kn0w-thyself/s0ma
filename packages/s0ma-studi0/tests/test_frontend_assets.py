"""Tripwires for the studi0 frontend assets (M4).

There is no Node toolchain in this repository (owner decision D-4), so
there are no JavaScript unit tests. What lives here is deliberately
narrow: file-level assertions that the properties the rest of the system
depends on are still present in the shipped assets.

Pinned here:

* the three assets exist where the server embeds them from
  (``s0ma_src/assets/``);
* the two boot modes are still wired — the fixture global the dev
  harness sets, and the ``/api/state`` poll of live mode (plan §3.6);
* the accessibility floor the acceptance gate names (A10) is still in
  the file — ``aria-label`` on the SVG surface, a
  ``prefers-reduced-motion`` rule, and a reduced-motion variant of the
  materialize beat that keeps every transition perceivable;
* the materialize beat is still the only motion in the stylesheet
  (M5): four keyframes, one per delta treatment, and nothing else;
* the page is self-contained (FR-STUDI0-7): no asset reaches for an
  ``http://`` or ``https://`` URL, so nothing is fetched from a CDN, a
  font host, or anywhere else off this machine;
* the fixture payload is a parseable ``s0ma-graph@2`` document and still
  carries a ``pending`` state wrapper, so the authoring-debt projection
  has something to render;
* the dev harness loads the real ``app.js`` and hands it the fixture,
  byte-identical to the checked-in payload;
* the narration pane (M11) is still wired, still labelled as
  self-report, still visually unlike the graph, and still steers the
  canvas only through the selection path a click already uses;
* the term controls, their card and the dictionary are still wired to
  the terms block /api/graph serves, keep only ids in the page, and
  leave the page as it was when there is no terms block; the harness's
  terms data is what the server builds from the packaged slice;
* a project with nothing built is not a lost connection: once the server
  has said so, the canvas draws the standard bands, empty, with one plain
  sentence and the command, and the first build's parts arrive with the
  added-part beat;
* a part is changed only when something it declares differs (never its
  location alone), the parts the newest build added stay outlined until
  the next build that changes something, and the list of changes keeps
  each build's entry in page memory only, newest first, capped, behind a
  toolbar toggle, with no storage and no clock;
* a module that arrives is placed after the modules already drawn in
  its band, and a large build is revealed module by module, in an order
  that puts a module after the ones it leans on, with the counts said in
  words, a "Show the rest" button, the usual beat and nothing new, an
  early end for each thing that changes the question, and no reveal at
  all under reduced motion;
* the view follows the build: it starts out following, a move by hand
  stops it and `fit` starts it again, a build makes room before it lands,
  the ease is one named length done in script and asks about reduced
  motion first, and the marker says in fixed words how many of the newest
  build's parts are out of view and which way;
* each view toggle has something to act on or is hidden: on the real
  pipeline graphs the tests toggle has parts and the framework toggle is
  hidden, on the synthetic fixture the framework toggle shows, and the
  stale banner says the decided words;
* the page carries nothing inline that studi0's Content-Security-Policy
  would refuse, and an installed view gets a real, keyboard-operable tab
  list only when ``/api/views`` names one: with none, and with no
  ``view=start-here`` in the address, nothing is built;
* the page's own start-here tab is made only when the address asks for
  it, comes first, is cloned from a template in the page's own markup
  and carries the decided words; and ``part=<name>`` in the address
  selects that part through the click path once the first graph lands.
  These are text checks: no test here runs the script;
* the page follows the system's light or dark setting: the dark set
  redefines exactly the light block's color tokens, with the decided
  values, and in both palettes every text and mark pair meets its
  contrast target or is a named exception that really is under it.

Whether the graph *looks* right is not decidable here; that is the
browser pass over ``tests/fixtures/dev_harness.html``.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
ASSET_DIR = PACKAGE_ROOT / "s0ma_src" / "assets"
FIXTURE_DIR = PACKAGE_ROOT / "tests" / "fixtures"

INDEX_HTML = ASSET_DIR / "index.html"
APP_CSS = ASSET_DIR / "app.css"
APP_JS = ASSET_DIR / "app.js"
DEV_HARNESS = FIXTURE_DIR / "dev_harness.html"
FIXTURE_PAYLOAD = FIXTURE_DIR / "graph_fixture_payload.json"
NARRATION_FIXTURE = FIXTURE_DIR / "narration_fixture.json"
TERMS_FIXTURE = FIXTURE_DIR / "terms_fixture.json"

ASSET_FILES = (INDEX_HTML, APP_CSS, APP_JS)
SELF_CONTAINED_FILES = (INDEX_HTML, APP_CSS, APP_JS, DEV_HARNESS)


def read(path: Path) -> str:
    """Read *path* as utf-8 — never the platform's locale default."""
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize("path", ASSET_FILES, ids=lambda p: p.name)
def test_asset_exists_and_is_not_empty(path: Path) -> None:
    assert path.is_file(), f"missing frontend asset: {path.name}"
    assert read(path).strip(), f"empty frontend asset: {path.name}"


def test_index_html_loads_the_served_asset_routes() -> None:
    """``/`` must pull the assets from the routes the server serves."""
    index = read(INDEX_HTML)
    assert "/assets/app.css" in index
    assert "/assets/app.js" in index


def test_app_js_supports_both_boot_modes() -> None:
    """Fixture mode and live mode are both wired (plan §3.6)."""
    app_js = read(APP_JS)
    assert "__S0MA_FIXTURE__" in app_js, "fixture boot mode is missing"
    assert "/api/state" in app_js, "live poll of /api/state is missing"
    assert "/api/graph" in app_js, "live fetch of /api/graph is missing"


def test_reduced_motion_is_honored() -> None:
    """A11y floor (A10): reduced motion must be addressed somewhere."""
    combined = read(APP_CSS) + read(APP_JS)
    assert "prefers-reduced-motion" in combined


def test_graph_surface_is_labelled() -> None:
    """Nodes carry screen-reader labels, not just shapes (A10)."""
    assert "aria-label" in read(APP_JS)


def test_the_materialize_beat_is_the_only_motion() -> None:
    """All four delta treatments exist, and nothing else animates.

    A tripwire, not a proof — whether the beat *lands* is a browser
    matter. What is checkable here is that the four animations the beat
    is made of are still declared, and that they are still the only
    ``@keyframes`` in the stylesheet: an animation that appears here
    without a delta behind it would be decoration, which this viewer
    does not do (visual truth language §9, §12).
    """
    app_css = read(APP_CSS)
    declared = set(re.findall(r"@keyframes\s+([A-Za-z0-9_-]+)", app_css))
    assert declared == {
        "studi0-materialize",
        "studi0-vanish",
        "studi0-ring-fade",
        "studi0-outline-pulse",
    }
    # The ring outlives the movement, and then stops.
    assert "studi0-ring-fade 4000ms" in app_css
    assert "BEAT_RING_MS = 4000" in read(APP_JS)


def test_reduced_motion_keeps_the_beat_and_drops_its_motion() -> None:
    """A10: every transition stays perceivable with motion turned off.

    The blanket reduced-motion reset would leave the highlight ring
    invisible — its fade would simply complete at once — so the ring is
    given back explicitly, unanimated, and removed by the same timer
    that ends the animated version.
    """
    app_css = read(APP_CSS)
    reduced = app_css[app_css.index("@media (prefers-reduced-motion: reduce)") :]
    assert ".beat-ring" in reduced
    assert reduced.count("animation: none !important") == 4


# The two palettes. The light one is the ``:root`` block. The dark one is
# the same color tokens again, under the system's dark setting.
LIGHT_OPENING = ":root {"
DARK_OPENING = "@media (prefers-color-scheme: dark) {"

COLOR_VALUE = re.compile(r"#[0-9A-Fa-f]{3,8}|rgba?\([^)]*\)")
DECLARATION = re.compile(r"(--[A-Za-z0-9-]+)\s*:\s*([^;]+);")


def _block(app_css: str, opening: str) -> str:
    """The block *opening* starts, through its closing brace at column 0."""
    start = app_css.index(opening)
    return app_css[start : app_css.index("\n}", start) + len("\n}")]


def _color_tokens(block: str) -> dict[str, str]:
    """Each custom property in *block* whose value is a color, in order."""
    tokens: dict[str, str] = {}
    for name, value in DECLARATION.findall(block):
        value = " ".join(value.split())
        if COLOR_VALUE.fullmatch(value):
            tokens[name] = value
    return tokens


def _color_groups(block: str) -> list[list[str]]:
    """The color token names in *block*, grouped as the blank lines group them."""
    groups: list[list[str]] = []
    for paragraph in re.split(r"\n\s*\n", block):
        names = list(_color_tokens(paragraph))
        if names:
            groups.append(names)
    return groups


def test_every_stylesheet_colour_is_a_token() -> None:
    """Colours live only in the two token blocks.

    Every rule reaches a colour through ``var(--...)``, so a palette is
    changed in one place and no rule keeps a stray literal behind. The
    light ``:root`` block and its dark set under
    ``prefers-color-scheme: dark`` are the only places a literal may be.
    """
    app_css = read(APP_CSS)
    # Each entry opens a block whose body may hold colour literals.
    token_blocks = (LIGHT_OPENING, DARK_OPENING)
    outside = app_css
    for opening in token_blocks:
        start = outside.index(opening)
        end = outside.index("\n}", start) + len("\n}")
        outside = outside[:start] + outside[end:]
    literal = re.compile(r"#[0-9A-Fa-f]{3,8}\b|\b(?:rgba?|hsla?)\(")
    assert literal.findall(outside) == []


DARK_PALETTE = {
    "--canvas": "#0b1c20",
    "--surface": "#14272a",
    "--surface-sunken": "#0a191c",
    "--ink": "#f4f5e8",
    "--ink-soft": "#c4d8d4",
    "--ink-faint": "#9db7b6",
    "--line": "#365053",
    "--line-soft": "#294246",
    "--line-strong": "#516b6e",
    "--accent": "#09c6d2",
    "--accent-ink": "#6fe2e8",
    "--accent-soft": "#15393e",
    "--accent-line": "#347379",
    "--amber": "#ffc880",
    "--amber-mark": "#f3ad4a",
    "--amber-soft": "#342915",
    "--amber-line": "#805831",
    "--band-presentation": "#11272b",
    "--band-application": "#112d2e",
    "--band-domain": "#1a2b2a",
    "--band-infrastructure": "#202a29",
    "--band-framework": "#132628",
    "--edge": "#86a8aa",
    "--edge-derived": "#78999a",
    "--edge-verification": "#749294",
    "--overlay": "rgba(11, 28, 32, 0.96)",
    "--shadow": "rgba(0, 0, 0, 0.4)",
    "--press": "#0b1c20",
    "--paper": "#f4f5e8",
    "--aqua": "#09c6d2",
    "--tin": "#a5c1c1",
    "--wire": "#87b2b7",
}


def test_the_dark_set_redefines_the_color_tokens_and_nothing_else() -> None:
    """One dark block, on ``:root``, with the light block's color tokens.

    It sits after the light block and before the reduced-motion rule and
    the narration slice, which other tests read. It holds the same color
    tokens in the same order and groups, and no font, radius, or width.
    """
    app_css = read(APP_CSS)
    assert app_css.count(DARK_OPENING) == 1
    light = _block(app_css, LIGHT_OPENING)
    dark = _block(app_css, DARK_OPENING)
    dark_start = app_css.index(DARK_OPENING)
    dark_end = dark_start + len(dark)
    assert app_css.index(LIGHT_OPENING) + len(light) < dark_start
    assert dark_end < app_css.index("@media (prefers-reduced-motion: reduce)")
    assert dark_end < app_css.index(".narration {")

    # Inside the media rule: one rule, on :root, of declarations only.
    rule = dark[len(DARK_OPENING) : -1].strip()
    assert rule.startswith(":root {")
    assert rule.endswith("}")
    assert rule.count("{") == 1
    assert rule.count("}") == 1
    lines = [line.strip() for line in rule[len(":root {") : -1].splitlines()]
    declared = [DECLARATION.fullmatch(line) for line in lines if line]
    assert all(declared), "the dark set holds token declarations only"
    names = [match.group(1) for match in declared if match]
    assert names == list(_color_tokens(dark)), "the dark set holds colors only"

    assert _color_groups(dark) == _color_groups(light)


def test_the_dark_values_are_the_decided_palette() -> None:
    assert _color_tokens(_block(read(APP_CSS), DARK_OPENING)) == DARK_PALETTE


def test_the_page_offers_both_schemes_from_the_first_paint() -> None:
    """``color-scheme`` on ``:root``, and in the head before the stylesheet.

    The meta tag lets the browser paint a dark ground before the
    stylesheet arrives, so a slow first paint is not white.
    """
    assert "color-scheme: light dark;" in _block(read(APP_CSS), LIGHT_OPENING)
    index = read(INDEX_HTML)
    meta = '<meta name="color-scheme" content="light dark" />'
    assert meta in index
    assert index.index(meta) < index.index('href="/assets/app.css"')


# Contrast, by WCAG 2: 4.5 to 1 for text, 3 to 1 for a mark that carries
# meaning. A ground written "--overlay@--canvas" is the overlay laid over
# the canvas, which is how the legend, the status line, and the empty
# state sit on the page.
TEXT_TARGET = 4.5
MARK_TARGET = 3.0

BANDS = (
    "--band-presentation",
    "--band-application",
    "--band-domain",
    "--band-infrastructure",
    "--band-framework",
)
EDGES = ("--edge", "--edge-derived", "--edge-verification")
OVER_CANVAS = "--overlay@--canvas"
GROUNDS = ("--canvas", "--surface", "--surface-sunken", *BANDS)

TEXT_PAIRS = (
    # Names, prose, meta lines, and the band label.
    *((ink, ground) for ink in ("--ink", "--ink-soft", "--ink-faint") for ground in GROUNDS),
    # The legend, the status line, and the empty state.
    *((ink, OVER_CANVAS) for ink in ("--ink", "--ink-soft", "--ink-faint")),
    # A glyph's letter on a selected glyph.
    ("--ink-soft", "--accent-soft"),
    # The stale note, the stale banner, and the stale chip.
    ("--amber", "--amber-soft"),
    ("--amber", "--surface"),
    # The declaration tag, a pressed button, and a link-like button.
    ("--accent-ink", "--accent-soft"),
    ("--accent-ink", "--surface"),
)
MARK_PAIRS = (
    # The stale ring and corner triangle, and the selection, focus, and
    # beat rings.
    *((mark, ground) for mark in ("--amber-mark", "--accent") for ground in ("--surface", *BANDS)),
    ("--accent", "--canvas"),
    ("--accent", "--surface-sunken"),
    ("--accent", "--accent-soft"),
    # The three kinds of edge, and their swatches in the legend.
    *((edge, ground) for edge in EDGES for ground in ("--canvas", "--surface", *BANDS)),
    *((edge, OVER_CANVAS) for edge in EDGES),
)
OUTLINE_PAIRS = (
    # Module cells on their band, and chip, button, and count borders.
    *(("--line", ground) for ground in (*BANDS, "--surface")),
    # A stale module cell, the stale chip, and the stale note.
    *(("--amber-line", ground) for ground in (*BANDS, "--surface", "--amber-soft")),
    # A glyph at rest, the pending rule, the narration rule, the legend glyph.
    ("--line-strong", "--surface"),
    ("--line-strong", "--surface-sunken"),
    ("--line-strong", OVER_CANVAS),
    # The declaration tag and a pressed button.
    ("--accent-line", "--accent-soft"),
)

# Only quiet outlines sit below the mark threshold. Text, status marks
# and the three edge families must meet it in both themes.
LIGHT_UNDER_TARGET = frozenset(OUTLINE_PAIRS)
# The outlines and borders stay quiet in the dark set too, by the owner's
# decision. Every other dark pair meets its target.
DARK_UNDER_TARGET = frozenset(OUTLINE_PAIRS).difference(
    {("--line-strong", "--surface-sunken"), ("--line-strong", OVER_CANVAS)}
)


def _channels(value: str) -> tuple[float, float, float, float]:
    """Red, green, blue (0 to 255) and alpha of a hex or rgb(a) value."""
    if value.startswith("#"):
        digits = value[1:]
        if len(digits) == 3:
            digits = "".join(digit * 2 for digit in digits)
        red, green, blue = (int(digits[i : i + 2], 16) for i in (0, 2, 4))
        return (red, green, blue, 1.0)
    numbers = [float(n) for n in value[value.index("(") + 1 : value.index(")")].split(",")]
    alpha = numbers[3] if len(numbers) == 4 else 1.0
    return (numbers[0], numbers[1], numbers[2], alpha)


def _rgb(palette: dict[str, str], name: str) -> tuple[float, float, float]:
    """The color *name* shows: a token, or a token laid over another."""
    if "@" in name:
        top, ground = name.split("@")
        red, green, blue, alpha = _channels(palette[top])
        below = _rgb(palette, ground)
        return (
            alpha * red + (1 - alpha) * below[0],
            alpha * green + (1 - alpha) * below[1],
            alpha * blue + (1 - alpha) * below[2],
        )
    red, green, blue, alpha = _channels(palette[name])
    assert alpha == 1.0, f"{name} is see-through; name the ground it sits on"
    return (red, green, blue)


def _luminance(rgb: tuple[float, float, float]) -> float:
    """WCAG 2 relative luminance."""

    def linear(channel: float) -> float:
        c = channel / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    red, green, blue = (linear(channel) for channel in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def _contrast(one: tuple[float, float, float], other: tuple[float, float, float]) -> float:
    lighter, darker = sorted((_luminance(one), _luminance(other)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def test_contrast_luminance_matches_known_values() -> None:
    """The arithmetic is WCAG's: black on white is 21 to 1."""
    assert _contrast((0, 0, 0), (255, 255, 255)) == pytest.approx(21.0)
    assert _contrast((255, 255, 255), (255, 255, 255)) == pytest.approx(1.0)
    assert _rgb({"--a": "rgba(0, 0, 0, 0.5)", "--b": "#ffffff"}, "--a@--b") == (127.5,) * 3


@pytest.mark.parametrize(
    ("opening", "under_target"),
    ((LIGHT_OPENING, LIGHT_UNDER_TARGET), (DARK_OPENING, DARK_UNDER_TARGET)),
    ids=("light", "dark"),
)
def test_text_and_marks_meet_their_contrast_target(
    opening: str, under_target: frozenset[tuple[str, str]]
) -> None:
    """Each pair meets its target, or is named as under it and really is.

    A named exception that comes to meet its target fails too, so the
    list cannot go stale.
    """
    palette = _color_tokens(_block(read(APP_CSS), opening))
    targets = {
        **dict.fromkeys(TEXT_PAIRS, TEXT_TARGET),
        **dict.fromkeys((*MARK_PAIRS, *OUTLINE_PAIRS), MARK_TARGET),
    }
    assert len(targets) == len(TEXT_PAIRS) + len(MARK_PAIRS) + len(OUTLINE_PAIRS)
    assert under_target <= targets.keys(), "an exception names a pair not checked"
    short: list[str] = []
    now_meets: list[str] = []
    for (fg, ground), target in targets.items():
        ratio = _contrast(_rgb(palette, fg), _rgb(palette, ground))
        line = f"{fg} on {ground}: {ratio:.2f} to 1, target {target}"
        if (fg, ground) in under_target:
            if ratio >= target:
                now_meets.append(line)
        elif ratio < target:
            short.append(line)
    assert short == [], "under target:\n" + "\n".join(short)
    assert now_meets == [], "listed as under target, but meets it:\n" + "\n".join(now_meets)


@pytest.mark.parametrize(
    "path", (*SELF_CONTAINED_FILES, NARRATION_FIXTURE, TERMS_FIXTURE), ids=lambda p: p.name
)
def test_no_asset_reaches_off_this_machine(path: Path) -> None:
    """FR-STUDI0-7: the page is fully self-contained.

    No CDN, no web font, no remote image, no analytics beacon — and no
    SVG namespace URL literal either, which is why ``app.js`` reads the
    namespace off a probe element instead of hard-coding it.
    """
    text = read(path)
    assert "http://" not in text, f"{path.name} references an http:// URL"
    assert "https://" not in text, f"{path.name} references an https:// URL"


def test_fixture_payload_is_a_graph2_document() -> None:
    payload = json.loads(read(FIXTURE_PAYLOAD))
    assert payload["schema"] == "s0ma-graph@2"
    assert payload["components"], "fixture declares no components"
    assert payload["modules"], "fixture declares no modules"
    for family in ("authored", "derived", "verification"):
        assert payload["edges"][family], f"fixture has no {family} edges"


def test_fixture_payload_exercises_every_state_wrapper() -> None:
    """The projection of value / none / pending needs all three present."""
    raw = read(FIXTURE_PAYLOAD)
    assert '"state": "pending"' in raw, "no pending wrapper to project"
    assert '"state": "none"' in raw, "no none wrapper to project"
    assert '"state": "value"' in raw, "no value wrapper to project"


def test_fixture_payload_covers_every_declaration_glyph() -> None:
    """Each glyph the layout can draw has a component to draw it for."""
    payload = json.loads(read(FIXTURE_PAYLOAD))
    declared = {
        component["declaration_type"]
        for component in payload["components"].values()
    }
    assert {"nerve", "cell", "ganglion", "axon", "test"} <= declared


def test_fixture_payload_has_a_stale_module() -> None:
    """The stale treatment (banner, chips, triangles) needs a subject."""
    payload = json.loads(read(FIXTURE_PAYLOAD))
    freshness = payload["freshness"]
    assert freshness["status"] == "stale"
    assert freshness["stale_modules"], "stale status names no module"
    module_names = {module["name"] for module in payload["modules"]}
    assert set(freshness["stale_modules"]) <= module_names


def test_dev_harness_loads_the_real_assets_with_the_fixture() -> None:
    harness = read(DEV_HARNESS)
    assert "../../s0ma_src/assets/app.js" in harness
    assert "../../s0ma_src/assets/app.css" in harness
    assert "__S0MA_FIXTURE__" in harness


def _embedded(harness: str, element_id: str) -> object:
    """One JSON block the dev harness carries, by element id."""
    opener = '<script id="' + element_id + '" type="application/json">'
    start = harness.index(opener) + len(opener)
    end = harness.index("</" + "script>", start)
    return json.loads(harness[start:end])


def test_dev_harness_payload_matches_the_checked_in_fixture() -> None:
    """The harness embeds the payload; the two must not drift."""
    assert _embedded(read(DEV_HARNESS), "graph-fixture") == json.loads(
        read(FIXTURE_PAYLOAD)
    )


# ---------------------------------------------------------------------------
# The narration pane (M11)
# ---------------------------------------------------------------------------


def test_the_narration_pane_is_wired() -> None:
    """The pane reads the served block and nothing else."""
    app_js = read(APP_JS)
    assert "function applyNarration(" in app_js
    assert "function renderNarration(" in app_js
    assert "stateDoc.narration" in app_js or "stateDoc && stateDoc.narration" in app_js
    assert '"narration"' in app_js or "narration-list" in app_js


def test_narration_is_labelled_as_self_report() -> None:
    """Provenance is stated in words, not left to styling (truth language).

    A reader must not have to infer from a dashed border that what they
    are looking at is unverified. The pane says so.
    """
    app_js = read(APP_JS)
    assert "self-reported by the agent working here" in app_js
    assert "not verified against" in app_js
    assert "agent narration (self-reported)" in app_js


def test_narration_claims_no_verification_affordance() -> None:
    """No checkmark, no tick, and no unnegated claim of verification.

    studi0 checked none of this. The word ``verified`` may appear on the
    pane only in a sentence that denies it — "not verified against the
    build" — never as a badge, a mark, or an affordance.
    """
    app_js = read(APP_JS)
    pane = app_js[
        app_js.index("function applyNarration(") : app_js.index("* Collapse controls")
    ]
    for glyph in ("✓", "✔", "☑", "✅"):
        assert glyph not in pane, glyph
    for claim in ("verified", "confirmed", "validated"):
        cursor = pane.find(claim)
        while cursor != -1:
            assert pane[max(0, cursor - 4) : cursor] == "not ", claim
            cursor = pane.find(claim, cursor + 1)


def test_narration_focus_uses_the_ordinary_selection_path() -> None:
    """GP-2: a narration focuses the graph exactly as a click would.

    Not a second highlighting mechanism — the same ``select`` call the
    node hit target makes, so a focused component is inspected, dimmed
    against, and cleared by every control that already exists.
    """
    app_js = read(APP_JS)
    assert "function syncNarrationFocus(" in app_js
    assert 'select({ type: "node", id: subject })' in app_js
    assert 'select({ type: "node", id: canonicalId })' in app_js


def test_an_unresolvable_subject_moves_nothing_and_says_nothing() -> None:
    """GP-3 silence: a name the graph lacks is shown, never acted on."""
    app_js = read(APP_JS)
    assert "function firstKnownSubject(" in app_js
    assert "not in this graph" in app_js
    # The resolver consults the model and returns null rather than
    # guessing at a near match.
    assert "return null;" in app_js


def test_narration_states_what_it_is_not_showing() -> None:
    """A bounded window must never read as a complete transcript."""
    app_js = read(APP_JS)
    assert "narrated movements shown" in app_js
    assert "lines unreadable — not shown" in app_js
    assert "line unreadable — not shown" in app_js


def test_the_narration_pane_is_keyboard_reachable() -> None:
    """A10: the pane and its subject controls are real focusable elements."""
    app_js = read(APP_JS)
    assert 'ui.narration.setAttribute("tabindex", "-1")' in app_js
    assert 'ui.narration.setAttribute("aria-label"' in app_js
    # Subjects that resolve are buttons with their own labels, not
    # click handlers bolted to a span.
    assert 'el("button", "narration-subject"' in app_js
    assert '"show " + canonicalId + " in the graph"' in app_js
    assert 'button.type = "button"' in app_js


def test_the_narration_pane_looks_unlike_the_graph() -> None:
    """Self-report and canonical truth must be separable at a glance."""
    app_css = read(APP_CSS)
    narration = app_css[app_css.index(".narration {") : app_css.index(".inspector {")]
    assert "border-right: 1px dashed" in narration
    assert "var(--surface-sunken)" in narration
    # Amber marks stale, and in the inspector the named-only watch state:
    # the narration pane never borrows it, or the meanings would collide.
    for amber in ("--amber", "--amber-mark", "--amber-soft", "--amber-line"):
        assert amber not in narration, amber


def test_the_narration_pane_never_animates() -> None:
    """It is a list of statements, so reduced motion has nothing to undo."""
    app_css = read(APP_CSS)
    narration = app_css[app_css.index(".narration {") : app_css.index(".inspector {")]
    assert "animation" not in narration
    assert "transition" not in narration


def test_the_flagged_narration_state_is_not_colour_alone() -> None:
    """A10: unreadable lines are said in words and carried by weight."""
    app_css = read(APP_CSS)
    flagged = app_css[app_css.index(".narration-foot--flagged {") :]
    flagged = flagged[: flagged.index("}")]
    assert "font-weight" in flagged
    assert "unreadable" in read(APP_JS)


def test_the_narration_fixture_exercises_the_pane() -> None:
    """Every branch the pane can draw has a fixture entry to draw it for."""
    fixture = json.loads(read(NARRATION_FIXTURE))
    entries = fixture["entries"]
    graph = json.loads(read(FIXTURE_PAYLOAD))

    assert {entry["phase"] for entry in entries} == {
        "orient",
        "author",
        "verify",
        "move_on",
    }
    assert any(entry["why"] is None for entry in entries), "no absent why to draw"
    assert any(len(entry["subjects"]) > 1 for entry in entries)
    # One subject the graph carries (a focusable button) and one it does
    # not (the "not in this graph" treatment).
    subjects = {subject for entry in entries for subject in entry["subjects"]}
    assert subjects & set(graph["components"]), "no resolvable subject"
    assert subjects - set(graph["components"]), "no unresolvable subject"
    assert fixture["invalid"] >= 1, "no refused line to report"
    assert fixture["total"] == len(entries)


def test_dev_harness_narration_matches_the_checked_in_fixture() -> None:
    """The harness embeds the narration block too; the two must not drift."""
    harness = read(DEV_HARNESS)
    assert "__S0MA_NARRATION__" in harness
    assert _embedded(harness, "graph-narration") == json.loads(read(NARRATION_FIXTURE))


# ---------------------------------------------------------------------------
# The component inspector: DSL term first, the long tail folded away
# ---------------------------------------------------------------------------


def _component_inspector(app_js: str) -> str:
    start = app_js.index("function renderComponentInspector(")
    return app_js[start : app_js.index("\n}\n", start)]


def test_inspector_labels_put_the_dsl_term_first() -> None:
    """Each label is the term in monospace, a separator, then the phrase."""
    app_js = read(APP_JS)
    for term, phrase in (
        ("intent", "what it is for"),
        ("guarantees", "what it promises"),
        ("forbids", "what it must never do"),
        ("expects", "what it needs before it runs"),
        ("schema", "its shape"),
        ("invariants", "what must always be true of it"),
        ("covered_by", "checked by"),
        ("value", "its value"),
    ):
        assert f'  {term}: "{phrase}",' in app_js, term
    assert 'label.appendChild(el("code", "term", term));' in app_js
    assert 'el("span", "label-sep", " · ")' in app_js
    assert 'plainSection("dependencies", "what it leans on")' in app_js
    assert 'plainSection("dependents", "what leans on it")' in app_js


def test_inspector_above_the_fold_order() -> None:
    """intent, guarantees, forbids, expects, then the two relationship lists."""
    app_js = read(APP_JS)
    assert 'nerve: ["intent", "guarantees", "forbids", "expects"],' in app_js
    assert 'ganglion: ["intent", "guarantees", "forbids", "expects"],' in app_js
    assert 'cell: ["intent", "schema", "invariants", "value"],' in app_js
    body = _component_inspector(app_js)
    order = [
        body.index("componentHead(component);"),
        body.index("for (var i = 0; i < aboveTheFold.length; i += 1)"),
        body.index("renderDependencies("),
        body.index("renderDependents("),
        body.index("renderMoreAboutThisPart("),
    ]
    assert order == sorted(order)


def test_inspector_folds_the_rest_into_one_disclosure() -> None:
    """One native disclosure, a counted not-declared line, pending never folded."""
    app_js = read(APP_JS)
    assert 'el("details", "inspector-more")' in app_js
    assert '"More about this part"' in app_js
    assert '" fields not declared"' in app_js
    assert '" field not declared"' in app_js
    body = _component_inspector(app_js)
    # A pending field is drawn above the disclosure, before it is built.
    assert body.index('projected.kind === "pending"') < body.index(
        "renderMoreAboutThisPart("
    )
    assert "undeclared.push(key);" in body


def test_inspector_relationships_select_through_the_click_path() -> None:
    """The part at the other end is a button that calls the same select()."""
    app_js = read(APP_JS)
    assert 'el("button", "rel-peer rel-peer-button", shortName(peerId))' in app_js
    assert 'select({ type: "node", id: peerId })' in app_js
    assert '"show " + peerId + " in the graph"' in app_js


def test_inspector_shows_a_written_forbids_none_as_none() -> None:
    """``forbids: none`` is an answer; a payload without the key says so."""
    app_js = read(APP_JS)
    assert 'name === "forbids" &&' in app_js
    assert 'host.appendChild(el("code", "term", "none"));' in app_js


# ---------------------------------------------------------------------------
# Ganglion watchers: the watch state under `forbids`, a ganglion's `watches`
# ---------------------------------------------------------------------------


def test_watchers_arrive_only_from_a_block_that_was_made() -> None:
    """The model keeps the graph's block only when it says it was reported."""
    app_js = read(APP_JS)
    body = _between(app_js, "function buildModel(", "\n}\n")
    assert "var watchers = graph ? graph.ganglion_watchers : null;" in body
    assert (
        "watchers: watchers && watchers.reported === true ? watchers : null,"
        in body
    )


def test_the_watch_state_sits_under_the_forbids_sentence() -> None:
    """In the forbids section, after the sentence, for nerves and ganglia alike."""
    body = _component_inspector(read(APP_JS))
    sentence = body.index("appendFieldValue(holder, name, raw,")
    state_line = body.index("appendWatchState(section, component);")
    assert sentence < state_line < body.index("renderDependencies(")
    assert 'if (name === "forbids") {' in body


def test_the_three_watch_states_read_as_decided() -> None:
    """Three pills, each state's words, and nothing drawn without the block."""
    app_js = read(APP_JS)
    assert 'watched: { pill: "watched", className: "chip--watched" },' in app_js
    assert (
        'named_only: { pill: "named only", className: "chip--named-only" },'
        in app_js
    )
    assert (
        'unwatched: { pill: "unwatched", className: "chip--unwatched" },'
        in app_js
    )
    assert (
        'var WATCH_RUNS_TEXT =\n  "FUNCTION_BOUNDARY · runs at each call of '
        'this part; a breach fails the call";' in app_js
    )
    assert 'var WATCH_NONE_TEXT = "No ganglion watches this line.";' in app_js
    state_fn = _between(app_js, "function appendWatchState(", "\n}\n")
    # Absent data shows nothing.
    assert "if (!look) {\n    return;" in state_fn
    # Watched lists the wired ganglia only; named only gives each reason.
    assert "appendWatcherLinks(head, part.watched_by || []);" in state_fn
    assert (
        '"not wired: " + namers[i].not_wired + ", so it does not run on this '
        "part's calls\"" in state_fn
    )
    assert 'el("code", "term", "prohibition")' in state_fn
    assert (
        '" check registered in code may still back it. studi0 cannot see '
        'those. " +\n  "The contract verifier counts them.";' in app_js
    )
    # Each ganglion is the control a click on its node is.
    links = _between(app_js, "function appendWatcherLinks(", "\n}\n")
    assert "host.appendChild(peerControl(watcherId(ganglia[i])));" in links


def test_the_pills_use_the_palette_and_no_new_color() -> None:
    app_css = read(APP_CSS)
    for name, background, ink in (
        ("watched", "--accent-soft", "--accent-ink"),
        ("named-only", "--amber-soft", "--amber"),
        ("unwatched", "--surface-sunken", "--ink-soft"),
    ):
        rule = _between(app_css, f".chip--{name} {{", "}")
        assert f"background: var({background});" in rule, name
        assert f"color: var({ink});" in rule, name
        assert (ink, background) in TEXT_PAIRS, name


def test_a_ganglion_shows_its_watches_line_after_forbids() -> None:
    """Its own section, not under "More about this part", entries in order."""
    app_js = read(APP_JS)
    assert '  watches: "the prohibitions it watches",' in app_js
    shown_elsewhere = _between(app_js, "var FIELDS_SHOWN_ELSEWHERE = {", "};")
    assert "watches: true," in shown_elsewhere
    body = _component_inspector(app_js)
    order = [
        body.index("appendWatchState(section, component);"),
        body.index('if (declarationType === "ganglion" && "watches" in fields) {'),
        body.index("renderWatches(component, fields.watches);"),
        body.index("renderDependencies("),
        body.index("renderMoreAboutThisPart("),
    ]
    assert order == sorted(order)
    section = _between(app_js, "function renderWatches(", "\n}\n")
    assert 'fieldSection("watches")' in section
    assert (
        'ganglion.wired ? "wired, runs at each call" : "not wired: " + '
        "ganglion.not_wired" in section
    )
    assert '"scope " + ganglion.scope + " · "' in section
    row = _between(app_js, "function watchEntryRow(", "\n}\n")
    # A part that stands is a link with its forbids sentence under it; an
    # entry that does not stand is shown as written, never as a link.
    assert "head.appendChild(peerControl(entry.target));" in row
    assert (
        'el("div", "rel-intent", projectToLine(fields.forbids, "not declared"))'
        in row
    )
    unresolved = row[row.index("if (entry.target === null) {") :]
    unresolved = unresolved[: unresolved.index("return item;")]
    assert "peerControl" not in unresolved
    assert 'el("code", "term", String(entry.entry))' in unresolved
    assert (
        'el("span", "narration-unknown-note", " does not hold; s0ma check says why")'
        in unresolved
    )
    # A target that resolves but is missing from the graph keeps
    # peerControl's own note.
    peer = _between(app_js, "function peerControl(", "\n}\n")
    assert '" not in this graph"' in peer


@pytest.mark.parametrize("words", ["not held", "unbacked", "unprotected"])
def test_the_watch_lines_never_use_these_words(words: str) -> None:
    app_js = read(APP_JS)
    start = app_js.index(" * Ganglion watchers\n")
    end = app_js.index("/* Whether an above-the-fold row is drawn:")
    assert words not in app_js[start:end].lower()
    assert words not in read(APP_CSS).lower()


def test_the_inspector_never_animates() -> None:
    """The disclosure opens at once: the inspector's rules carry no motion."""
    app_css = read(APP_CSS)
    inspector = app_css[app_css.index(".inspector {") : app_css.index(".empty-state {")]
    assert "animation" not in inspector
    assert "transition" not in inspector


def test_fixture_payload_carries_forbids_in_every_state() -> None:
    """The harness has a written sentence, a written none and a pending one."""
    payload = json.loads(read(FIXTURE_PAYLOAD))
    states = {
        component["fields"]["forbids"]["state"]
        for component in payload["components"].values()
        if "forbids" in component["fields"]
    }
    assert states == {"value", "none", "pending"}


def test_inspector_rows_follow_the_keys_the_payload_carries() -> None:
    """A field after intent is drawn only when the part carries its key.

    A row saying "not declared" for a line the declaration type does not
    have would be false. The one exception is forbids on a nerve or a
    ganglion, which an older build's payload lacks.
    """
    app_js = read(APP_JS)
    body = _component_inspector(app_js)
    assert "if (!fieldIsCarried(name, declarationType, fields)) {" in body
    assert 'if (name === "intent" || name in fields) {' in app_js
    assert (
        'name === "forbids" &&\n'
        '    (declarationType === "nerve" || declarationType === "ganglion")'
    ) in app_js


# ---------------------------------------------------------------------------
# The module panel: a module is selectable, and its panel reads its record
# ---------------------------------------------------------------------------


def _module_inspector(app_js: str) -> str:
    start = app_js.index("function renderModuleInspector(")
    return app_js[start : app_js.index("\n}\n", start)]


def test_a_module_is_selected_through_the_click_path() -> None:
    """The module's name is a real control that calls the same select()."""
    app_js = read(APP_JS)
    assert 'select({ type: "module", id: organ.module })' in app_js
    assert '"aria-label": "inspect module " + organ.module,' in app_js
    assert '"data-organ-name": organ.module,' in app_js
    assert 'select({ type: "module", id: focusedName })' in app_js
    assert 'renderModuleInspector(state.model.modules[selection.id])' in app_js
    # The name sits after the header in the tab order, so the arrow and
    # the rest of the header keep collapsing and expanding the module.
    assert (
        "ui.layerNodes.appendChild(organHeaderHit(organ));\n"
        "    ui.layerNodes.appendChild(organNameHit(organ));"
    ) in app_js


def test_a_module_selection_survives_a_refresh_until_the_module_is_gone() -> None:
    app_js = read(APP_JS)
    assert (
        '  if (state.selection && state.selection.type === "module") {\n'
        "    if (!state.model.modules[state.selection.id]) {\n"
        "      state.selection = null;"
    ) in app_js


def test_module_panel_labels_put_the_dsl_term_first() -> None:
    """``uses``, ``requires``, ``exports`` are terms; "used by" is not."""
    app_js = read(APP_JS)
    for term, phrase in (
        ("uses", "parts of other files it may reach"),
        ("requires", "code from outside the project"),
        ("exports", "what it offers to other files"),
    ):
        assert f'  {term}: "{phrase}",' in app_js, term
    assert 'plainSection("used by", "files that reach into it")' in app_js
    assert 'el("code", "decl-tag", "module")' in app_js
    assert '"More about this module"' in app_js
    assert '" lists not declared"' in app_js
    assert '" list not declared"' in app_js
    assert '"none in this project"' in app_js


def test_module_panel_above_the_fold_order() -> None:
    """header, intent, uses, requires, exports, used by, then the fold."""
    body = _module_inspector(read(APP_JS))
    order = [
        body.index("moduleHead(module);"),
        body.index('fieldSection("intent")'),
        body.index("renderModuleUses("),
        body.index("renderModuleRequires("),
        body.index("renderModuleExports("),
        body.index("renderModuleUsedBy("),
        body.index("renderMoreAboutThisModule("),
    ]
    assert order == sorted(order)


def test_module_panel_rows_follow_the_keys_the_record_carries() -> None:
    """An older payload's module record shows the header and intent alone."""
    body = _module_inspector(read(APP_JS))
    assert 'if (carriesImports && "uses" in imports) {' in body
    assert 'if (carriesImports && "requires" in imports) {' in body
    assert 'if ("exports" in module) {' in body
    assert "if (carriesImports) {\n    renderModuleUsedBy(name);" in body


def test_module_panel_names_select_through_the_relationship_path() -> None:
    """uses and exports go through peerControl; requires names never do."""
    app_js = read(APP_JS)
    assert 'parts[j].module + "::" + parts[j].part' in app_js
    assert 'peerControl(moduleName + "::" + String(names[i]))' in app_js
    requires = app_js[
        app_js.index("function renderModuleRequires(") : app_js.index(
            "function renderModuleExports("
        )
    ]
    assert "peerControl(" not in requires
    assert "button" not in requires


def test_used_by_is_a_reverse_index_of_declared_uses() -> None:
    """Built from every module's own ``uses`` list, never from edges."""
    app_js = read(APP_JS)
    reverse = app_js[
        app_js.index("function modulesUsing(") : app_js.index(
            "function renderModuleUsedBy("
        )
    ]
    assert "declaredNames(imports.uses)" in reverse
    assert "splitUsesEntry(entries[j]).module === moduleName" in reverse
    assert "edges" not in reverse
    assert '"show module " + moduleName + " in the graph"' in app_js


def test_used_by_never_claims_completeness_it_cannot_know() -> None:
    """A module whose ``uses`` is absent or pending makes the list partial."""
    app_js = read(APP_JS)
    reverse = app_js[
        app_js.index("function modulesUsing(") : app_js.index(
            "function moduleControl("
        )
    ]
    assert 'if (!hasUses || projectValue(imports.uses).kind !== "none") {' in reverse
    assert '"1 module has not declared its "' in reverse
    assert '" modules have not declared their "' in reverse
    assert '", so this list may be incomplete"' in reverse
    # "none in this project" is said only when nothing is unknown.
    assert reverse.index("if (reverse.unknown > 0) {") < reverse.index(
        '"none in this project"'
    )


def test_module_fold_shows_a_privileged_list_with_entries() -> None:
    app_js = read(APP_JS)
    fold = app_js[app_js.index("function renderMoreAboutThisModule(") :]
    fold = fold[: fold.index("\n}\n")]
    assert "if (Array.isArray(privileged) && privileged.length > 0) {" in fold
    assert 'fieldLabel("dt", null, "privileged", null)' in fold
    assert 'el("code", "term", String(privileged[p]))' in fold


def test_fixture_module_records_carry_the_module_panel_keys() -> None:
    """The harness has a module record to draw every module panel row for."""
    payload = json.loads(read(FIXTURE_PAYLOAD))
    for module in payload["modules"]:
        for key in ("imports", "exports", "version", "tags", "source_file"):
            assert key in module, (module["name"], key)
    uses = [
        entry
        for module in payload["modules"]
        if module["imports"]["uses"]["state"] == "value"
        for entry in module["imports"]["uses"]["value"]
    ]
    assert uses, "no declared uses to build used by from"


# ---------------------------------------------------------------------------
# Terms: s0ma's own definitions, opened from the words the page prints
# ---------------------------------------------------------------------------


def _between(text: str, start: str, end: str) -> str:
    begin = text.index(start)
    return text[begin : text.index(end, begin)]


def test_terms_arrive_with_the_graph_and_with_the_fixture() -> None:
    """Live mode reads the block /api/graph serves; fixture mode a global."""
    app_js = read(APP_JS)
    assert "function applyTerms(" in app_js
    assert "applyTerms(document_.terms);" in app_js
    assert "applyTerms(window.__S0MA_TERMS__);" in app_js
    # Applied before the graph, so the repaint already knows the words.
    fetch = _between(app_js, "function fetchGraph(", "\n}\n")
    assert fetch.index("applyTerms(") < fetch.index("applyGraph(")


def test_the_page_keeps_pointers_and_never_a_definition() -> None:
    """Ids only: three role and field pointers, in their own constants."""
    app_js = read(APP_JS)
    pointers = _between(app_js, "var TERM_POINTERS = {", "};")
    assert '"layer-name": "concept:layer",' in pointers
    assert 'relation: "concept:axon",' in pointers
    contract = _between(app_js, "var CONTRACT_FIELD_POINTERS = {", "};")
    for field in ("guarantees", "forbids", "expects"):
        assert f'  {field}: "concept:contract",' in contract, field
    assert contract.count("concept:") == 3
    # No summary or definition text from the slice is written in any asset.
    terms = json.loads(read(TERMS_FIXTURE))
    for path in ASSET_FILES:
        text = read(path)
        for entry in terms["entries"]:
            assert entry["summary"] not in text, (path.name, entry["id"])
            assert entry.get("definition", "\0") not in text, (path.name, entry["id"])


def test_one_resolver_and_its_order() -> None:
    """A role pointer, then a contract line, then the entry's own names."""
    resolver = _between(read(APP_JS), "function resolveTerm(", "\n}\n")
    order = [
        resolver.index("TERM_POINTERS[role]"),
        resolver.index("CONTRACT_FIELD_POINTERS[text]"),
        resolver.index("state.terms.byName"),
    ]
    assert order == sorted(order)
    assert "return null;" in resolver
    assert ".toLowerCase()" in _between(read(APP_JS), "function termKey(", "\n}\n")


def test_a_term_control_is_a_real_button_with_aria_expanded() -> None:
    app_js = read(APP_JS)
    control = _between(app_js, "function inspectorTerm(", "\n}\n")
    assert 'el("button", "term-control " + className, text)' in control
    assert 'button.type = "button";' in control
    assert 'button.setAttribute("aria-expanded", "false");' in control
    assert 'button.setAttribute("aria-expanded", "true");' in app_js


def test_the_term_positions_are_wired() -> None:
    """Header, labels, fold names, relation words and the legend."""
    app_js = read(APP_JS)
    assert 'inspectorTerm(component.declaration_type, null, "decl-tag")' in app_js
    assert 'inspectorTerm("module", null, "decl-tag")' in app_js
    assert 'appendTermValue(where, component.layer, "layer-name");' in app_js
    assert 'appendTermValue(where, module.layer, "layer-name");' in app_js
    assert 'appendTermWord(where, "module");' in app_js
    assert 'appendTermWord(where, "layer");' in app_js
    label = _between(app_js, "function fieldLabel(", "\n}\n")
    assert 'inspectorTerm(term, null, "term")' in label
    # The plain phrase is appended after the control, never inside it.
    assert label.index("inspectorTerm(") < label.index('"label-phrase"')
    assert "appendTermWord(dt, term);" in app_js
    assert "appendTermWord(item, undeclared[j]);" in app_js
    assert 'appendTermValue(head, edge.relation, "relation");' in app_js
    assert 'inspectorTerm(String(edge.relation), "relation", "rel-relation")' in app_js
    assert 'el("button", "term-control legend-term", record.word)' in app_js


def test_the_card_holds_its_parts_in_order() -> None:
    """Where it is explained, the summary, Read more, then the command."""
    card = _between(read(APP_JS), "function termCard(", "\n}\n")
    order = [
        card.index("!isOwnName(entry, word)"),
        card.index('" is explained under "'),
        card.index("entry.summary"),
        card.index('el("details", "term-card-more")'),
        card.index('"Read more"'),
        card.index('el("p", "term-card-definition", entry.definition)'),
        card.index('"Full entry: "'),
        card.index('"s0ma docs show " + entry.id'),
    ]
    assert order == sorted(order)
    # The command is text in the monospace face, never a link.
    assert 'el("code", "term-card-command", "s0ma docs show " + entry.id)' in card
    assert '"a"' not in card and "href" not in card


def test_one_card_at_a_time_that_survives_a_repaint() -> None:
    app_js = read(APP_JS)
    toggle = _between(app_js, "function toggleTermCard(", "\n}\n")
    assert "closeTermCard();" in toggle
    restore = _between(app_js, "function restoreTermCard(", "\n}\n")
    assert "wanted.selection !== selectionKey(state.selection)" in restore
    inspector = _between(app_js, "function renderInspector(", "\n}\n")
    assert "restoreTermCard();" in inspector


def test_the_dictionary_is_wired() -> None:
    """A terms button, the heading, its sections, back, and Esc."""
    app_js = read(APP_JS)
    assert 'ui.termsButton = toolbarButton("terms", toggleDictionary);' in app_js
    assert 'ui.termsButton.setAttribute("aria-pressed", "false");' in app_js
    assert 'ui.termsButton.setAttribute("aria-pressed", String(state.dictionary.open));' in (
        app_js
    )
    dictionary = _between(app_js, "function renderDictionary(", "\n}\n")
    order = [
        dictionary.index('"Terms"'),
        dictionary.index('"close"'),
        dictionary.index("\"s0ma's own definitions, from s0ma\""),
        dictionary.index('"back to " + selectionName(back)'),
        dictionary.index('"On this page"'),
        dictionary.index('" more terms from s0ma"'),
    ]
    assert order == sorted(order)
    assert "source.release_version" in dictionary
    assert 'el("details", "inspector-more terms-more")' in dictionary
    assert "PAGE_TERM_WORDS" in _between(app_js, "function pageTermIds(", "\n}\n")
    # A part chosen while the dictionary is open takes the panel back.
    assert "closeDictionaryState();" in _between(app_js, "function select(", "\n}\n")
    assert "if (state.selection || state.dictionary.open) {" in app_js
    # A legend glyph name opens the dictionary on its entry.
    assert "openDictionary(entryId);" in app_js
    assert 'scrollIntoView({ block: "nearest" })' in app_js


def test_pressing_terms_again_returns_to_the_part() -> None:
    """Open, the terms button goes back to the part, as "back to" does."""
    app_js = read(APP_JS)
    toggle = _between(app_js, "function toggleDictionary(", "\n}\n")
    order = [
        toggle.index("if (state.dictionary.open) {"),
        toggle.index("var back = state.dictionary.back;"),
        toggle.index("if (back && selectionStillExists(back)) {"),
        toggle.index("select(back);"),
        toggle.index("ui.inspector.focus();"),
        toggle.index("clearSelection();"),
        toggle.index("openDictionary(null);"),
    ]
    assert order == sorted(order)
    # The dictionary's own back button does the same two steps.
    dictionary = _between(app_js, "function renderDictionary(", "\n}\n")
    assert "if (back && selectionStillExists(back)) {" in dictionary
    assert "select(back);\n      ui.inspector.focus();" in dictionary


def test_with_no_terms_the_page_reads_as_before() -> None:
    """No entries: no control anywhere, no terms button, the old elements."""
    app_js = read(APP_JS)
    resolver = _between(app_js, "function resolveTerm(", "\n}\n")
    assert resolver.index("if (state.terms.entries.length === 0) {") < resolver.index(
        "TERM_POINTERS"
    )
    assert "ui.termsButton.hidden = true;" in app_js
    assert "ui.termsButton.hidden = !has;" in app_js
    # Every position falls back to the element it drew before.
    assert 'el("code", "decl-tag", component.declaration_type || "not declared")' in app_js
    assert 'moduleTag || el("code", "decl-tag", "module")' in app_js
    assert 'label.appendChild(el("code", "term", term));' in app_js
    assert 'control || el("code", "term", word)' in app_js
    assert 'relationControl || el("span", "rel-relation", relationText)' in app_js
    assert 'next = el("span", null, record.word);' in app_js


def test_the_plain_words_stay_in_the_plain_face() -> None:
    """Monospace is for DSL words and commands; the card's own words are not."""
    app_js = read(APP_JS)
    for phrase in ('"Read more"', '"Full entry: "', '" is explained under "', '"Terms"'):
        line = next(text for text in app_js.splitlines() if phrase in text)
        assert '"code"' not in line, phrase
    app_css = read(APP_CSS)
    card = _between(app_css, ".term-card {", "}")
    assert "font-family: var(--font);" in card


def test_the_legend_takes_the_pointer_only_on_its_buttons() -> None:
    app_css = read(APP_CSS)
    legend = _between(app_css, ".legend {", "}")
    assert "pointer-events: none;" in legend
    assert ".legend .term-control {\n  pointer-events: auto;\n}" in app_css


def test_terms_styles_add_no_motion() -> None:
    app_css = read(APP_CSS)
    terms = _between(app_css, "/* A word s0ma's own dictionary explains", ".empty-state {")
    assert "animation" not in terms
    assert "transition" not in terms
    assert "@keyframes" not in terms


def test_the_terms_fixture_is_what_the_server_builds() -> None:
    """The harness's terms come from the packaged slice, never from a hand.

    The fixture's entries must equal what studi0 builds from the slice
    s0ma-core ships. The source stamp is checked for shape only, because
    every documentation build moves its snapshot hash. When this fails
    after a change to s0ma's concepts, regenerate the fixture (and the
    harness block that embeds it) from packages/s0ma-studi0 with:

        uv run python -c "import json, s0ma_studi0; print(json.dumps(
            s0ma_studi0.studi0_state.teaching_terms(), indent=2,
            sort_keys=True, ensure_ascii=False))"
    """
    import s0ma_studi0

    built = s0ma_studi0.studi0_state.teaching_terms()
    fixture = json.loads(read(TERMS_FIXTURE))
    assert built["entries"], "the packaged slice gave no entries"
    assert fixture["entries"] == built["entries"]
    assert set(fixture["source"]) == {"release_version", "snapshot_hash"}


def test_dev_harness_terms_match_the_checked_in_fixture() -> None:
    harness = read(DEV_HARNESS)
    assert "__S0MA_TERMS__" in harness
    assert _embedded(harness, "graph-terms") == json.loads(read(TERMS_FIXTURE))


# ---------------------------------------------------------------- not built


NOT_BUILT_SENTENCE = "Nothing is built yet. Parts appear here when the first build lands."


def test_the_not_built_sentence_and_its_command() -> None:
    """One plain sentence in the plain face, and the command in monospace."""
    app_js = read(APP_JS)
    sentence_line = next(text for text in app_js.splitlines() if NOT_BUILT_SENTENCE in text)
    assert '"code"' not in sentence_line
    assert '"p",\n      "empty-sentence",' in app_js
    assert 'el("code", "empty-command", "s0ma build <project root>")' in app_js
    app_css = read(APP_CSS)
    assert "font-family: var(--font);" in _between(app_css, ".empty-sentence {", "}")
    assert "font-family: var(--mono);" in _between(app_css, ".empty-command {", "}")
    # The status line says the same in words.
    assert 'ui.statusText.textContent = "nothing is built yet";' in app_js


def test_not_built_is_not_offline() -> None:
    """Both wire answers for an unbuilt project lead to the empty state.

    The state document's ``build_status: "missing"`` is read before any
    graph is asked for, and the graph route's ``NOT_BUILT`` answer is read
    before a non-ok status is treated as a lost connection.
    """
    app_js = read(APP_JS)
    assert 'var NOT_BUILT_CODE = "NOT_BUILT";' in app_js
    poll = _between(app_js, "function pollOnce(", "\n}\n")
    assert poll.index('stateDoc.build_status === "missing"') < poll.index("fetchGraph(")
    assert "applyNotBuilt();" in poll
    fetch = _between(app_js, "function fetchGraph(", "\n}\n")
    assert fetch.index("document_.error.code === NOT_BUILT_CODE") < fetch.index("if (!answer.ok) {")
    not_built = _between(app_js, "function applyNotBuilt(", "\n}\n")
    assert "setOffline" not in not_built
    assert 'state.buildStatus = "missing";' in not_built


def test_the_empty_state_waits_for_the_server() -> None:
    """Nothing is inferred: no "nothing is built" before an answer says so."""
    app_js = read(APP_JS)
    assert "  buildStatus: null,\n" in app_js
    empty = _between(app_js, "function renderEmptyState(", "\n}\n")
    assert empty.index('if (state.buildStatus !== "missing") {') < empty.index(
        "ui.emptyState.hidden = false;"
    )


def test_the_empty_canvas_draws_the_standard_bands() -> None:
    """Every layer band in the usual order, except an empty FRAMEWORK one."""
    app_js = read(APP_JS)
    layout = _between(app_js, "function emptyLayout(", "\n}\n")
    assert "LAYER_ORDER.length" in layout
    assert 'if (LAYER_ORDER[i] === "FRAMEWORK") {\n      continue;' in layout
    assert "state.toggles.framework" not in layout
    empty = _between(app_js, "function renderEmptyState(", "\n}\n")
    assert empty.index("state.layout = emptyLayout();") < empty.index("renderBands(state.layout);")


def test_the_first_build_gets_the_added_part_beat() -> None:
    """After "nothing is built", the first graph is diffed against nothing."""
    app_js = read(APP_JS)
    apply = _between(app_js, "function applyGraph(", "\n}\n")
    assert apply.index("state.notBuilt ? { components: {} } : state.graph") < apply.index(
        "diffGraphs(previous, graph)"
    )
    assert "state.beatPending = deltaHasAny(delta);" in apply


def test_the_empty_state_adds_no_motion() -> None:
    app_css = read(APP_CSS)
    empty = _between(app_css, ".empty-state {", "@media (max-width: 900px)")
    assert "animation" not in empty
    assert "transition" not in empty
    assert "@keyframes" not in empty


# ------------------------------------------------------------ what changed


def test_a_moved_line_is_not_a_change() -> None:
    """A part is changed only when something it declares differs.

    Where it sits in its file is not a declaration: ``location`` is never
    compared, so a part pushed down by an insertion above it is not
    marked. The beat reads the same answer as the list of changes.
    """
    app_js = read(APP_JS)
    rule = _between(app_js, "var NOT_A_DECLARED_LINE", ";\n")
    assert "location: true" in rule
    diff = _between(app_js, "function diffGraphs(", "\n}\n")
    assert "JSON.stringify(previousComponents[key])" not in diff
    assert "declaredChanges(previous, next, key)" in diff
    assert "delta.changed[key] = lines;" in diff


def test_the_declared_lines_are_named_in_order() -> None:
    """``intent``, then each field key that differs, then declaration facts."""
    app_js = read(APP_JS)
    changes = _between(app_js, "function declaredChanges(", "\n}\n")
    intent = changes.index('lines.push("intent");')
    fields = changes.index("lines.push(fieldKeys[i]);")
    facts = changes.index("lines.push(factKeys[i]);")
    dependencies = changes.index('lines.push("dependencies");')
    assert intent < fields < facts < dependencies
    assert "orderedFieldKeys(fieldUnion)" in changes


def test_dependencies_are_compared_from_the_part_s_own_side() -> None:
    """What it leans on counts; what leans on it does not."""
    app_js = read(APP_JS)
    keys = _between(app_js, "function dependencyKeys(", "\n}\n")
    assert 'var families = ["authored", "derived"];' in keys
    assert "list[j].source === canonicalId" in keys
    assert "list[j].target === canonicalId" not in keys
    assert "return keys.sort(compareStrings);" in keys


OUTLINE_SENTENCE = "Outlined parts arrived in the newest build."


def test_the_newest_build_s_additions_stay_outlined() -> None:
    """Added parts keep an outline after the beat, until the next build.

    The outline is taken over only by a build that adds, changes, or
    removes something; the beat's own end never touches it; a page
    opened on a built project starts with nothing outlined.
    """
    app_js = read(APP_JS)
    assert "  outlined: {},\n" in app_js
    apply = _between(app_js, "function applyGraph(", "\n}\n")
    assert "if (deltaChangesParts(delta)) {" in apply
    assert "state.outlined = {};" in apply
    assert "state.outlined[addedId] = true;" in apply
    assert "delta.changed" not in apply
    takes = _between(app_js, "function deltaChangesParts(", "\n}\n")
    assert "delta.stale" not in takes
    end = _between(app_js, "function endBeat(", "\n}\n")
    assert "outlined" not in end
    strip = _between(app_js, "function stripBeatMarks(", "\n}\n")
    assert '"beat-ring"' in strip and "arrival" not in strip
    node = _between(app_js, "function nodeElement(", "\n}\n")
    assert "if (state.outlined[node.id]) {" in node
    assert "arrivalOutline(node.x, node.y, node.w, node.h)" in node


def test_the_outline_is_static_and_not_dashed() -> None:
    app_css = read(APP_CSS)
    outline = _between(app_css, ".arrival-outline {", "/* ----")
    assert "animation" not in outline
    assert "transition" not in outline
    assert "dasharray" not in outline
    assert "stroke: var(--ink-soft);" in outline
    # Selection is the accent rule inside the cell; this is not it.
    assert "--accent" not in outline
    assert "--amber" not in outline


def test_the_status_line_says_what_the_outline_means() -> None:
    app_js = read(APP_JS)
    status = _between(app_js, "function renderStatusLine(", "\n}\n")
    assert status.index("if (outlinedInView(layout) > 0) {") < status.index(OUTLINE_SENTENCE)
    line = next(text for text in app_js.splitlines() if OUTLINE_SENTENCE in text)
    assert '"code"' not in line


CHANGES_HEADING = "What changed since you opened this page"
CHANGES_EMPTY = "Nothing yet. Each build that lands is listed here and stays until you reload."


def test_the_list_of_changes_is_an_aside_with_a_polite_live_list() -> None:
    app_js = read(APP_JS)
    pane = _between(app_js, "function buildChangesPane(", "\n}\n")
    assert 'ui.changes = el("aside", "changes");' in pane
    label = 'ui.changes.setAttribute("aria-label", "what changed since you opened this page");'
    assert label in pane
    assert 'ui.changesList.setAttribute("aria-live", "polite");' in pane
    assert '"' + CHANGES_HEADING + '"' in pane
    assert '"' + CHANGES_EMPTY + '"' in pane
    # Updated in place, so a screen reader hears the new build only.
    reconcile = _between(app_js, "function reconcileChangeItems(", "\n}\n")
    assert "current.isEqualNode(items[i])" in reconcile


def test_the_list_sits_above_narration_in_the_left_column() -> None:
    """Narration keeps its pane, heading and attribution, under the list."""
    app_js = read(APP_JS)
    shell = _between(app_js, "function buildShell(", "\n}\n")
    assert shell.index("buildChangesPane(ui.sideColumn);") < shell.index(
        "ui.sideColumn.appendChild(ui.narration);"
    )
    assert shell.index("ui.stage.appendChild(ui.sideColumn);") < shell.index(
        "ui.stage.appendChild(ui.canvasWrap);"
    )
    column = _between(app_js, "function syncSideColumn(", "\n}\n")
    assert "ui.sideColumn.hidden = !state.changes.shown && !narrating;" in column
    narration = _between(app_js, "function renderNarration(", "\n}\n")
    assert narration.count("syncSideColumn();") == 2


def test_one_entry_per_build_that_changed_a_part_newest_first() -> None:
    """Only a build that adds, changes, or removes makes an entry and a number."""
    app_js = read(APP_JS)
    apply = _between(app_js, "function applyGraph(", "\n}\n")
    gate = apply.index("if (deltaChangesParts(delta)) {")
    assert gate < apply.index("recordChange(delta, previous, graph, firstBuild);")
    assert apply.index("var firstBuild = state.notBuilt;") < apply.index("state.notBuilt = false;")
    record = _between(app_js, "function recordChange(", "\n}\n")
    assert "state.changes.made += 1;" in record
    assert "state.changes.entries.unshift(record);" in record
    # A page opened on a built project has nothing to diff against.
    diff = _between(app_js, "function diffGraphs(", "\n}\n")
    assert "if (!previous) {\n    return delta;\n  }" in diff


def test_the_list_keeps_the_newest_thirty_and_says_how_many_dropped() -> None:
    app_js = read(APP_JS)
    assert "var CHANGES_KEPT = 30;" in app_js
    record = _between(app_js, "function recordChange(", "\n}\n")
    assert "while (state.changes.entries.length > CHANGES_KEPT) {" in record
    assert "state.changes.entries.pop();" in record
    assert "state.changes.dropped += 1;" in record
    assert '"1 earlier build is not listed."' in app_js
    assert '" earlier builds are not listed."' in app_js


def test_an_entry_reads_in_its_order_and_its_words() -> None:
    app_js = read(APP_JS)
    item = _between(app_js, "function changeEntryItem(", "\n}\n")
    assert 'el("strong", null, "Build " + entry.number)' in item
    assert '(entry.firstBuild ? "the first build, " : "")' in item
    order = [
        item.index('"changes-verb", "added "'),
        item.index('"changes-verb", "changed "'),
        item.index('"changes-verb", "removed "'),
    ]
    assert order == sorted(order)
    # Part names: the relationship rows' control while the part exists,
    # plain text once it is gone; removed parts are always plain text.
    assert "changePartName(addedShown[i].id)" in item
    assert "changePartName(changed[i].id)" in item
    assert "changeGoneName(removed[i].id)" in item
    name = _between(app_js, "function changePartName(", "\n}\n")
    assert "state.model.components[canonicalId]" in name
    assert "peerControl(canonicalId)" in name
    gone = _between(app_js, "function changeGoneName(", "\n}\n")
    assert 'el("code", "changes-name", shortName(canonicalId))' in gone
    assert "button" not in gone
    # DSL terms in monospace, "dependencies" in the plain face.
    assert 'document.createTextNode("dependencies")' in item
    assert 'el("code", "term", lines[j])' in item


def test_the_counts_are_said_in_words() -> None:
    app_js = read(APP_JS)
    counts = _between(app_js, "function changeCounts(", "\n}\n")
    assert '["added", added],\n    ["changed", changed],\n    ["removed", removed],' in counts
    assert 'n === 1 ? " part" : " parts"' in counts
    assert 'phrases.join(", ")' in counts


def test_the_changes_toggle_is_a_real_button_beside_terms_not_pressed_on_load() -> None:
    """The list of changes is closed when the page opens; `changes` opens it."""
    app_js = read(APP_JS)
    shell = _between(app_js, "function buildShell(", "\n}\n")
    assert 'ui.changesButton = toolbarButton("changes", toggleChanges);' in shell
    assert 'ui.changesButton.setAttribute("aria-pressed", "false");' in shell
    assert 'ui.changesButton.setAttribute("aria-pressed", "true");' not in app_js
    assert shell.index("toolbar.appendChild(ui.changesButton);") < shell.index(
        "toolbar.appendChild(ui.termsButton);"
    )
    assert "  changes: { entries: [], made: 0, dropped: 0, shown: false },\n" in app_js
    assert "shown: true" not in app_js
    toggle = _between(app_js, "function toggleChanges(", "\n}\n")
    assert "state.changes.shown = !state.changes.shown;" in toggle
    render_changes = _between(app_js, "function renderChanges(", "\n}\n")
    assert 'ui.changesButton.setAttribute("aria-pressed", String(state.changes.shown));' in (
        render_changes
    )
    assert "ui.changes.hidden = !state.changes.shown;" in render_changes


def test_a_build_is_announced_once_whether_the_list_is_open_or_closed() -> None:
    """A closed list announces nothing, so a hidden polite line says the heading.

    The line sits in the top bar, which is never hidden, and says the
    entry's heading words only while the list is closed; while it is open
    the list's own live region says the build and the line is emptied.
    """
    app_js = read(APP_JS)
    shell = _between(app_js, "function buildShell(", "\n}\n")
    assert 'ui.changesAnnounce = el("p", "visually-hidden");' in shell
    assert 'ui.changesAnnounce.setAttribute("aria-live", "polite");' in shell
    assert "topbar.appendChild(ui.changesAnnounce);" in shell
    assert shell.index("topbar.appendChild(ui.changesAnnounce);") < shell.index(
        "root.appendChild(topbar);"
    )
    # Said for each new entry, and only there.
    record = _between(app_js, "function recordChange(", "\n}\n")
    assert record.rstrip().endswith("announceChange(record);")
    assert app_js.count("announceChange(") == 2
    assert app_js.count("ui.changesAnnounce.textContent =") == 1
    announce = _between(app_js, "function announceChange(", "\n}\n")
    assert (
        'ui.changesAnnounce.textContent = state.changes.shown ? "" : changeHeadline(entry);'
        in announce
    )
    # In the words of the entry's heading, without the reveal's count.
    headline = _between(app_js, "function changeHeadline(", "\n}\n")
    assert '"Build " +' in headline
    assert '" · " +' in headline
    assert '(entry.firstBuild ? "the first build, " : "") +' in headline
    assert "changeCounts(" in headline
    for kind in ("added", "changed", "removed"):
        assert "changePartsInView(entry." + kind + ", hidden).length" in headline, kind
    assert "showing" not in headline
    item = _between(app_js, "function changeEntryItem(", "\n}\n")
    assert 'el("strong", null, "Build " + entry.number)' in item
    assert '(entry.firstBuild ? "the first build, " : "") +' in item
    # The comment by the view marker still tells the truth.
    assert "the list of changes already announces the build" not in app_js


def test_the_page_stores_nothing_and_reads_no_clock() -> None:
    """The list lives in page memory only, and carries no clock time."""
    app_js = read(APP_JS)
    for storage in ("localStorage", "sessionStorage", "document.cookie", "indexedDB"):
        assert storage not in app_js, storage
    for clock in ("new Date", "Date.now", "performance.now", "toLocaleTimeString"):
        assert clock not in app_js, clock


def test_the_list_styles_add_no_motion_and_no_dashes() -> None:
    app_css = read(APP_CSS)
    pane = _between(app_css, ".side-column {", "-- narration */")
    assert "animation" not in pane
    assert "transition" not in pane
    assert "px dashed" not in pane
    assert "dasharray" not in pane
    assert "font-family: var(--mono);" in _between(app_css, ".changes-name {", "}")


# ------------------------------------------------------------ a steady band


def test_a_module_that_arrives_is_placed_after_the_ones_drawn() -> None:
    """A band keeps the order its modules were first placed in.

    The sort still decides the first layout, so a page opened on a built
    project lays out as before, and it still decides the order among the
    modules that arrive together; a module already placed never moves
    over for one that arrives. The memory goes with the slot memory, so
    a toggle that relays the view out sorts afresh, and a reload does.
    """
    app_js = read(APP_JS)
    layout = _between(app_js, "function computeLayout(", "\n}\n")
    assert "bandModules = steadyBandOrder(orderModulesInBand(bandModules, visible));" in layout
    first = _between(layout, "if (firstLayout) {", "\n  }")
    assert "state.slots = {};" in first
    assert "state.bandOrder = {};" in first
    assert "state.bandOrderNext = 0;" in first
    steady = _between(app_js, "function steadyBandOrder(", "\n}\n")
    assert "if (state.bandOrder[sorted[i]] === undefined) {" in steady
    assert "state.bandOrder[sorted[i]] = state.bandOrderNext;" in steady
    assert "return state.bandOrder[a] - state.bandOrder[b];" in steady
    assert "  bandOrder: {},\n  bandOrderNext: 0,\n" in app_js


# ------------------------------------------------------------ the reveal

REVEAL_BUTTON = "Show the rest"


def test_a_reveal_needs_more_than_four_parts_in_view_in_two_modules() -> None:
    """Anything smaller appears at once; "in view" is the list's own notion."""
    app_js = read(APP_JS)
    assert "var REVEAL_MORE_THAN = 4;" in app_js
    groups = _between(app_js, "function revealGroups(", "\n}\n")
    assert "changePartInView(changePart(ids[i], component))" in groups
    assert "if (count <= REVEAL_MORE_THAN || names.length < 2) {\n    return null;" in groups
    # One group per module, holding all of its new parts.
    assert "byModule[moduleName].push(ids[i]);" in groups
    assert "groups.push({ module: chosen, ids: byModule[chosen] });" in groups


def test_a_module_comes_after_the_modules_it_leans_on() -> None:
    """Dependencies first, among this build's modules; ties bottom band first."""
    app_js = read(APP_JS)
    groups = _between(app_js, "function revealGroups(", "\n}\n")
    assert 'if (edge.family === "verification") {\n      continue;' in groups
    assert "if (from !== to && byModule[from] && byModule[to]) {" in groups
    assert "leansOnlyOnPlaced(leansOn[remaining[i]], placed)" in groups
    # A cycle leaves nothing ready, and the tie rule decides.
    assert "ready = remaining.slice();" in groups
    assert "ready.sort(compareRevealModules);" in groups
    compare = _between(app_js, "function compareRevealModules(", "\n}\n")
    assert "revealBandRank(b) - revealBandRank(a)" in compare
    assert "return compareStrings(a, b);" in compare
    rank = _between(app_js, "function revealBandRank(", "\n}\n")
    assert "LAYER_ORDER.indexOf(layer)" in rank


def test_the_pause_is_one_named_constant_and_the_beat_is_reused() -> None:
    """Each group gets the usual beat; the pace is one value to tune."""
    app_js = read(APP_JS)
    assert app_js.count("var REVEAL_PAUSE_MS = ") == 1
    assert "var REVEAL_PAUSE_MS = 2000;" in app_js
    assert app_js.count("window.setTimeout(revealNext, REVEAL_PAUSE_MS)") == 2
    start = _between(app_js, "function startReveal(", "\n}\n")
    assert "delete state.delta.added[groups[i].ids[j]];" in start
    show = _between(app_js, "function showParts(", "\n}\n")
    assert "state.delta.added[ids[i]] = true;" in show
    assert "nodeElement(node, node.organ)" in show
    assert "scheduleBeatEnd();" in show
    # The reveal adds no motion of its own.
    app_css = read(APP_CSS)
    reveal_css = _between(app_css, ".status-reveal {", "/* ----")
    assert "animation" not in reveal_css
    assert "transition" not in reveal_css


def test_what_is_not_yet_shown_is_not_drawn() -> None:
    """Parts wait, edges wait for both ends, a new module waits for its group."""
    app_js = read(APP_JS)
    edges = _between(app_js, "function computeEdgeGroups(", "\n}\n")
    assert "if (notYetShown(edge.source) || notYetShown(edge.target)) {" in edges
    nodes = _between(app_js, "function renderNodes(", "\n}\n")
    assert "if (!organShown(organ)) {" in nodes
    assert "if (!notYetShown(organ.nodes[j].id)) {" in nodes
    organs = _between(app_js, "function renderOrgans(", "\n}\n")
    assert "if (organShown(layout.organs[i])) {" in organs
    # Counted as not shown, and wearing no outline until it is.
    status = _between(app_js, "function renderStatusLine(", "\n}\n")
    assert "state.reveal.total - state.reveal.shownCount" in status
    outlined = _between(app_js, "function outlinedInView(", "\n}\n")
    assert "!notYetShown(nodes[j].id)" in outlined


def test_the_status_line_says_how_many_are_showing_beside_a_real_button() -> None:
    app_js = read(APP_JS)
    sentence = _between(app_js, "function revealSentenceText(", "\n}\n")
    assert '"This build added " +' in sentence
    assert '" parts. Showing " +' in sentence
    assert '", module by module."' in sentence
    shell = _between(app_js, "function buildShell(", "\n}\n")
    assert 'ui.revealButton = toolbarButton("' + REVEAL_BUTTON + '", showTheRest);' in shell
    toolbar_button = _between(app_js, "function toolbarButton(", "\n}\n")
    assert 'el("button", "btn", label)' in toolbar_button
    assert 'button.type = "button";' in toolbar_button
    assert "finishReveal(true);" in _between(app_js, "function showTheRest(", "\n}\n")
    # Gone when the reveal ends.
    note = _between(app_js, "function renderRevealNote(", "\n}\n")
    assert "ui.revealNote.hidden = !reveal;" in note
    assert "state.reveal = null;" in _between(app_js, "function endReveal(", "\n}\n")
    # The status line takes no pointer, except on this button.
    app_css = read(APP_CSS)
    assert "pointer-events: auto;" in _between(app_css, ".status-line .status-button {", "}")
    assert "display: none;" in _between(app_css, ".status-reveal[hidden] {", "}")


def test_a_reveal_is_announced_once_politely() -> None:
    """Said when a reveal starts, in words that stay true; not once per group."""
    app_js = read(APP_JS)
    shell = _between(app_js, "function buildShell(", "\n}\n")
    assert 'ui.revealAnnounce.setAttribute("aria-live", "polite");' in shell
    assert "ui.statusLine.appendChild(ui.revealAnnounce);" in shell
    # Written in one place, and emptied in one place.
    assert app_js.count("ui.revealAnnounce.textContent =") == 2
    assert app_js.count('ui.revealAnnounce.textContent = "";') == 1
    start = _between(app_js, "function startReveal(", "\n}\n")
    assert '"This build added " + total + " parts. Showing them module by module."' in start
    assert 'ui.changesList.setAttribute("aria-busy", "true");' in start
    end = _between(app_js, "function endReveal(", "\n}\n")
    assert 'ui.revealAnnounce.textContent = "";' in end
    assert 'ui.changesList.removeAttribute("aria-busy");' in end
    assert "ui.revealAnnounce" not in _between(app_js, "function showParts(", "\n}\n")
    assert "clip-path: inset(50%);" in _between(read(APP_CSS), ".visually-hidden {", "}")


def test_the_list_entry_says_showing_and_names_only_what_is_shown() -> None:
    app_js = read(APP_JS)
    item = _between(app_js, "function changeEntryItem(", "\n}\n")
    assert "state.reveal && state.reveal.entry === entry.number ? state.reveal : null" in item
    assert '"showing " + reveal.shownCount + " of " + reveal.total' in item
    # The count is the build's whole count; the names wait for their group.
    assert "changeCounts(added.length, changed.length, removed.length)" in item
    assert "if (!reveal || !notYetShown(added[i].id)) {" in item
    # Nothing is dropped: the record keeps every added part.
    record = _between(app_js, "function changeRecord(", "\n}\n")
    assert "record.added.push(changePart(ids[i], nextComponents[ids[i]]));" in record


def test_each_thing_that_ends_a_reveal_early() -> None:
    app_js = read(APP_JS)
    # A newer build that adds, changes, or removes something, before its
    # own delta takes over and its entry is made.
    apply = _between(app_js, "function applyGraph(", "\n}\n")
    ends = apply.index("finishReveal(false);")
    assert apply.rindex("if (deltaChangesParts(delta)) {", 0, ends) < ends
    assert ends < apply.index("state.delta = delta;")
    assert ends < apply.index("recordChange(delta, previous, graph, firstBuild);")
    assert apply.index("startReveal(delta);") < apply.index("render();")
    # The toolbar controls that change what is in view.
    shell = _between(app_js, "function buildShell(", "\n}\n")
    for toggle in ("state.toggles.tests = !state.toggles.tests;",
                   "state.toggles.framework = !state.toggles.framework;"):
        assert "finishReveal(false);\n    " + toggle in shell
    collapse = _between(app_js, "function setAllCollapsed(", "\n}\n")
    assert collapse.index("finishReveal(false);") < collapse.index("render();")
    # Selecting something not yet shown.
    select_fn = _between(app_js, "function select(", "\n}\n")
    assert "if (selectsWhatIsNotYetShown(selection)) {\n    finishReveal(true);" in select_fn
    # The project becoming unbuilt.
    not_built = _between(app_js, "function applyNotBuilt(", "\n}\n")
    assert not_built.index("finishReveal(false);") < not_built.index("render();")
    # Ending stops the pause.
    end = _between(app_js, "function endReveal(", "\n}\n")
    assert "window.clearTimeout(revealTimer);" in end


def test_under_reduced_motion_there_is_no_reveal() -> None:
    app_js = read(APP_JS)
    reduced = _between(app_js, "function prefersReducedMotion(", "\n}\n")
    assert 'window.matchMedia("(prefers-reduced-motion: reduce)").matches' in reduced
    groups = _between(app_js, "function revealGroups(", "\n}\n")
    assert groups.index("if (prefersReducedMotion()) {\n    return null;") < groups.index(
        "Object.keys(delta.added)"
    )


def test_the_view_starts_out_following_and_stores_nothing() -> None:
    app_js = read(APP_JS)
    assert "  following: true,\n" in app_js
    assert "state.fitted" not in app_js
    # A move by hand stops following; fit starts it again.
    for fn in ("function zoomBy(", "function panBy("):
        assert "stopFollowing();" in _between(app_js, fn, "\n}\n"), fn
    stop = _between(app_js, "function stopFollowing(", "\n}\n")
    assert stop.index("settleView();") < stop.index("state.following = false;")
    fit = _between(app_js, "function fitAndFollow(", "\n}\n")
    assert "state.following = true;" in fit
    assert "easeViewTo(fitBox(state.layout), null);" in fit
    shell = _between(app_js, "function buildShell(", "\n}\n")
    assert 'var fit = toolbarButton("fit", function () {\n    fitAndFollow();' in shell
    keys = _between(app_js, "function onDocumentKeyDown(", "\n}\n")
    assert 'case "F":\n      fitAndFollow();' in keys
    # A drag that pans stops following; a click below the threshold does not.
    move = _between(app_js, "function onPointerMove(", "\n  }\n")
    assert move.index("Math.abs(dx) <= 2 && Math.abs(dy) <= 2") < move.index("stopFollowing();")


def test_the_fit_tooltip_says_the_view_keeps_it() -> None:
    shell = _between(read(APP_JS), "function buildShell(", "\n}\n")
    assert 'fit.title = "fit the whole graph in view and keep it there (f)";' in shell


def test_the_ease_is_one_named_length_done_in_script() -> None:
    app_js = read(APP_JS)
    assert app_js.count("var VIEW_EASE_MS = ") == 1
    assert "var VIEW_EASE_MS = 450;" in app_js
    step = _between(app_js, "function stepViewEase(", "\n}\n")
    assert "(now - ease.start) / VIEW_EASE_MS" in step
    assert "window.requestAnimationFrame(stepViewEase)" in step
    # No keyframe and no CSS transition for it: the keyframe set is pinned
    # above, and the view's own rules carry neither.
    marker_css = _between(read(APP_CSS), ".view-marker {", ".visually-hidden {")
    assert "animation" not in marker_css
    assert "transition" not in marker_css


def test_the_ease_asks_about_reduced_motion_first() -> None:
    app_js = read(APP_JS)
    ease = _between(app_js, "function easeViewTo(", "\n}\n")
    assert ease.index("prefersReducedMotion()") < ease.index("window.requestAnimationFrame")
    hold = _between(app_js, "function holdBuildForTheView(", "\n}\n")
    assert hold.index("prefersReducedMotion()") < hold.index("heldBuild = {")


def test_a_build_makes_room_then_lands_whole() -> None:
    app_js = read(APP_JS)
    apply = _between(app_js, "function applyGraph(", "\n}\n")
    # The hold comes before anything the build changes on the page.
    hold = apply.index("if (holdBuildForTheView(graph, stateDoc)) {")
    assert hold < apply.index("diffGraphs(previous, graph)")
    assert hold < apply.index("recordChange(delta, previous, graph, firstBuild);")
    assert apply.index("render();") < apply.index("frameTheLandedBuild(hold, arrived);")
    land = _between(app_js, "function landHeldBuild(", "\n}\n")
    assert "applyGraph(held.graph, held.stateDoc);" in land
    # What arrives during an ease ends it first.
    for fn in ("function applyNotBuilt(", "function setAllCollapsed(", "function toggleOrgan("):
        assert "settleView();" in _between(app_js, fn, "\n}\n"), fn


def test_the_marker_says_how_many_and_which_way() -> None:
    app_js = read(APP_JS)
    text = _between(app_js, "function markerText(", "\n}\n")
    assert '"1 new part " + where + " · show it"' in text
    assert 'count + " new parts " + where + " · show them"' in text
    way = _between(app_js, "function markerDirection(", "\n}\n")
    for where in ('"above"', '"below"', '"to the left"', '"to the right"'):
        assert where in way, where
    # A real button that does what fit does, and not a live region.
    shell = _between(app_js, "function buildShell(", "\n}\n")
    assert 'ui.viewMarker = toolbarButton("", fitAndFollow);' in shell
    marker = shell[
        shell.index("ui.viewMarker = ") : shell.index("ui.canvasWrap.appendChild(ui.viewMarker);")
    ]
    assert "aria-live" not in marker
    # Counted in the list of changes' sense, against what the canvas shows.
    count = _between(app_js, "function renderViewMarker(", "\n}\n")
    assert "changePartInView(changePart(markerIds[i], component))" in count
    assert "var rect = canvasRect();" in _between(app_js, "function shownBox(", "\n}\n")
    assert "getBoundingClientRect" in _between(app_js, "function canvasRect(", "\n}\n")


def test_a_reading_holds_what_is_on_screen_still_in_pixels() -> None:
    """The banner a reading brings or takes resizes the canvas in that paint."""
    app_js = read(APP_JS)
    # Noted before the reading changes anything, framed after the paint.
    apply = _between(app_js, "function applyGraph(", "\n}\n")
    noted = apply.index("var hold = captureScreenHold();")
    assert noted < apply.index("diffGraphs(previous, graph)")
    assert apply.index("render();") < apply.index("frameTheLandedBuild(hold, arrived);")
    state_only = _between(app_js, "function applyStateOnly(", "\n}\n")
    noted = state_only.index("var hold = captureScreenHold();")
    assert noted < state_only.index("state.buildStatus = nextStatus;")
    assert state_only.index("render();") < state_only.index("frameAfterReading(hold);")
    # The canvas is measured again after the paint, and the held box has
    # the canvas's own aspect ratio at the scale it was showing.
    still = _between(app_js, "function holdStillOnScreen(", "\n}\n")
    assert "var rect = canvasRect();" in still
    assert "w: rect.width / scale," in still
    assert "h: rect.height / scale," in still
    # Then a following view goes to the fit: at once within half a pixel.
    after = _between(app_js, "function frameAfterReading(", "\n}\n")
    assert after.index("holdStillOnScreen(hold)") < after.index("easeViewTo(fit, null);")
    assert "* scale < 0.5" in _between(app_js, "function showsTheSame(", "\n}\n")
    # Controls are not readings: they keep easing to the fit as before.
    for fn in ("function toggleOrgan(", "function setAllCollapsed("):
        body = _between(app_js, fn, "\n}\n")
        assert "followTheLayout();" in body, fn
        assert "captureScreenHold" not in body, fn


# ------------------------------------------------------ the toolbar toggles

#: The real graphs: the agent sample ``s0ma new project --sample`` lays
#: down, at each of its five steps, then with one rule changed by hand
#: (``tests/test_agent_builds.py``).
REAL_GRAPHS = tuple(sorted((FIXTURE_DIR / "agent_builds").glob("build_*.graph.json")))

#: How many real graphs there are. A moved or renamed folder finds none,
#: and the tests over them would then skip; this number makes it fail.
REAL_GRAPH_COUNT = 6

#: The banner and the inspector note for a source changed after the build.
STALE_WORDS = "Changes detected. View updates after next build."


def _test_and_doc_types(app_js: str) -> set[str]:
    """The declaration types the ``tests and docs`` toggle hides."""
    block = _between(app_js, "var TEST_AND_DOC_TYPES = {", "};")
    return set(re.findall(r"(\w+): true,", block))


def _toggle_targets(graph: dict[str, object], app_js: str) -> dict[str, bool]:
    """For each view toggle, whether ``graph`` holds something it acts on.

    The same two rules ``isComponentVisible`` and ``isModuleVisible``
    apply, read over the graph document the page receives: the tests toggle
    acts on a part whose declaration type is in ``TEST_AND_DOC_TYPES``, the
    framework toggle on a module or part whose layer is ``FRAMEWORK``, the
    two things ``hasFrameworkLayer`` looks for.
    """
    components = graph["components"]
    modules = graph["modules"]
    assert isinstance(components, dict) and isinstance(modules, list)
    hidden_types = _test_and_doc_types(app_js)
    return {
        "tests": any(c["declaration_type"] in hidden_types for c in components.values()),
        "framework": any(m["layer"] == "FRAMEWORK" for m in modules)
        or any(c.get("layer") == "FRAMEWORK" for c in components.values()),
    }


def test_the_real_graphs_are_all_found() -> None:
    assert len(REAL_GRAPHS) == REAL_GRAPH_COUNT, [p.name for p in REAL_GRAPHS]


def test_the_view_toggles_are_the_two_this_file_checks() -> None:
    """A new view toggle has to be added to the check below."""
    shell = _between(read(APP_JS), "function buildShell(", "\n}\n")
    assert re.findall(r"ui\.(toggle\w+) = toolbarButton\(", shell) == [
        "toggleTests",
        "toggleFramework",
    ]


def test_the_framework_toggle_shows_only_with_something_to_act_on() -> None:
    """The toggle starts hidden, and each render shows it only for a FRAMEWORK module."""
    app_js = read(APP_JS)
    shell = _between(app_js, "function buildShell(", "\n}\n")
    assert "ui.toggleFramework.hidden = true;" in shell
    assert "ui.toggleTests.hidden" not in app_js
    sync = _between(app_js, "function syncViewToggles(", "\n}\n")
    assert "ui.toggleFramework.hidden = !hasFrameworkLayer(state.model);" in sync
    render = _between(app_js, "function render(", "\n}\n")
    # Before the early return for a project with nothing built.
    assert render.index("syncViewToggles();") < render.index("renderEmptyState();")
    rule = _between(app_js, "function hasFrameworkLayer(", "\n}\n")
    assert "if (!model) {\n    return false;" in rule
    assert 'model.modules[name].layer === "FRAMEWORK"' in rule
    assert 'model.components[ids[i]].layer === "FRAMEWORK"' in rule


@pytest.mark.parametrize("path", REAL_GRAPHS, ids=lambda p: p.name)
def test_on_a_real_graph_every_toggle_acts_or_is_hidden(path: Path) -> None:
    """The tests toggle has parts to act on, and the framework toggle is hidden."""
    targets = _toggle_targets(json.loads(read(path)), read(APP_JS))
    # The tests toggle is never hidden, so it must have something to act on.
    assert targets["tests"], path.name
    # No real project has a FRAMEWORK module, so hasFrameworkLayer is false
    # and the toggle is hidden.
    assert not targets["framework"], path.name


def test_on_the_synthetic_fixture_the_framework_toggle_shows() -> None:
    targets = _toggle_targets(json.loads(read(FIXTURE_PAYLOAD)), read(APP_JS))
    assert targets == {"tests": True, "framework": True}


def test_the_stale_banner_says_the_decided_words() -> None:
    app_js = read(APP_JS)
    assert 'var STALE_TEXT = "' + STALE_WORDS + '";' in app_js
    banners = _between(app_js, "function renderBanners(", "\n}\n")
    assert 'el("span", "banner-text", STALE_TEXT)' in banners
    assert app_js.count('el("p", "inspector-note", STALE_TEXT)') == 2
    assert "changed since the last build" not in app_js
    assert "run s0ma build to refresh" not in app_js


# ---------------------------------------------------------------------------
# Installed views: the tab list, present only with a view
# ---------------------------------------------------------------------------


def test_the_page_carries_nothing_inline_the_policy_would_refuse() -> None:
    """studi0 sends a Content-Security-Policy with no 'unsafe-inline'.

    So the page may have no inline script, no inline style element, no
    style attribute and no inline event handler: each would be refused
    by the browser and the page would quietly lose it.
    """
    index = read(INDEX_HTML)
    for script in re.findall(r"<script\b[^>]*>", index):
        assert "src=" in script, script
    assert "<style" not in index
    assert "style=" not in index
    assert not re.search(r"\son[a-z]+=", index)
    app_js = read(APP_JS)
    assert 'setAttribute("style"' not in app_js
    assert "eval(" not in app_js
    assert "new Function" not in app_js


def test_views_are_asked_for_once_in_live_mode_only() -> None:
    app_js = read(APP_JS)
    boot = _between(app_js, "function boot(", "\n}\n")
    # Fixture mode returns before it; live mode asks once, after the poll starts.
    assert boot.index("return;") < boot.index("loadViews();")
    assert boot.index("startLive();") < boot.index("loadViews();")
    assert app_js.count("loadViews();") == 1
    load = _between(app_js, "function loadViews(", "\n}\n")
    assert 'fetch("/api/views", { cache: "no-store" })' in load


def test_with_no_view_the_page_builds_no_tab_list() -> None:
    """Nothing is made unless a view is named or the address asks for one."""
    app_js = read(APP_JS)
    load = _between(app_js, "function loadViews(", "\n}\n")
    assert load.index("if (!accepted.length) {\n        return;") < load.index(
        "buildViewTabs(accepted);"
    )
    assert load.index("buildViewTabs(accepted);") < load.index("chooseFromAddress();")
    assert load.index("buildViewTabs(accepted);") < load.index('"hashchange"')
    # The tab list is made in one place only, and never by buildShell.
    assert app_js.count('setAttribute("role", "tablist")') == 1
    assert "view-tabs" not in _between(app_js, "function buildShell(", "\n}\n")


def test_the_tab_list_is_a_real_tab_list() -> None:
    app_js = read(APP_JS)
    build = _between(app_js, "function buildViewTabs(", "\n}\n")
    assert 'tablist.setAttribute("role", "tablist");' in build
    assert 'ui.stage.setAttribute("role", "tabpanel");' in build
    # The graph is the first tab.
    assert 'viewTab("studi0-tab-graph", "graph", null, ui.stage.id)' in build
    tab = _between(app_js, "function viewTab(", "\n}\n")
    assert 'tab.setAttribute("role", "tab");' in tab
    assert 'tab.setAttribute("aria-controls", panelId);' in tab
    mark = _between(app_js, "function markChosenTab(", "\n}\n")
    assert 'setAttribute("aria-selected", chosen ? "true" : "false")' in mark
    assert "tabIndex = chosen ? 0 : -1" in mark
    keys = _between(app_js, "function onViewTabKeyDown(", "\n}\n")
    for key in ("ArrowRight", "ArrowLeft", "Home", "End"):
        assert f'"{key}"' in keys, key


def test_the_chosen_tab_is_not_marked_by_colour_alone() -> None:
    app_css = read(APP_CSS)
    chosen = _between(app_css, '.view-tab[aria-selected="true"] {', "\n}\n")
    assert "font-weight: 600;" in chosen
    assert "border-bottom-color:" in chosen
    base = _between(app_css, ".view-tab {", "\n}\n")
    assert "border-bottom: 2px solid" in base


def test_choosing_a_view_hides_the_graph_and_keeps_it() -> None:
    """The stage is hidden, never rebuilt, so the graph comes back as it was."""
    app_js = read(APP_JS)
    choose = _between(app_js, "function chooseView(", "\n}\n")
    assert "ui.stage.hidden = Boolean(view);" in choose
    assert "ui.toolbar.hidden = Boolean(view);" in choose
    assert "keepAddressInStep();" in choose
    assert "buildShell" not in choose and "render(" not in choose
    app_css = read(APP_CSS)
    assert ".stage[hidden]," in app_css and ".view-panel[hidden] {" in app_css
    # The graph's own keys rest while a view is shown.
    keys = _between(app_js, "function onDocumentKeyDown(", "\n}\n")
    assert "if (installedViews.current) {\n    return;" in keys


def test_a_view_is_framed_same_origin_from_its_own_route() -> None:
    app_js = read(APP_JS)
    panel = _between(app_js, "function buildViewPanel(", "\n}\n")
    # No sandbox that a same-origin frame could lift: the policy is the wall.
    assert "sandbox" not in panel
    assert 'frame.setAttribute("src", view.entry);' in panel
    assert "frame.title = view.title;" in panel
    entry = _between(app_js, "function isViewEntry(", "\n}\n")
    assert 'entry.entry.indexOf("/views/" + entry.name + "/assets/") === 0' in entry


def test_the_address_names_the_chosen_view() -> None:
    app_js = read(APP_JS)
    choose = _between(app_js, "function chooseFromAddress(", "\n}\n")
    assert "readAddress().view" in choose
    assert "knownView(asked)" in choose
    keep = _between(app_js, "function keepAddressInStep(", "\n}\n")
    assert 'kept.unshift("view=" + installedViews.current);' in keep
    assert "window.history.replaceState(" in keep


# ---------------------------------------------------------------------------
# The address fragment, the start-here tab and a part named in the address
# ---------------------------------------------------------------------------

#: The words of the start-here tab, exactly as decided.
START_HERE_COPY = (
    "Inside support-agent",
    "Recorded example",
    "No messages sent",
    "Open graph",
)


def _start_here_template() -> str:
    return _between(read(INDEX_HTML), '<template id="studi0-start-here">', "</template>")


def test_the_fragment_is_read_as_pairs() -> None:
    """`&` between pairs, `=` inside one; only view and part are read."""
    app_js = read(APP_JS)
    parse = _between(app_js, "function readAddress(", "\n}\n")
    assert '.replace(/^#/, "").split("&")' in parse
    assert 'pairs[i].indexOf("=")' in parse
    assert '(key === "view" || key === "part") && asked[key] === null' in parse
    assert "VIEW_FRAGMENT" not in app_js


def test_the_start_here_name_can_never_be_an_installed_view() -> None:
    app_js = read(APP_JS)
    assert 'var START_HERE = "start-here";' in app_js
    view_name = re.search(r"var VIEW_NAME = /(.+)/;", app_js)
    assert view_name is not None
    assert re.search(view_name.group(1), "start-here") is None


def test_the_start_here_tab_is_made_only_when_the_address_asks() -> None:
    app_js = read(APP_JS)
    boot = _between(app_js, "function boot(", "\n}\n")
    # Read once, before either boot mode, so the dev harness shows it too.
    assert "var asked = readAddress();" in boot
    assert "if (asked.view === START_HERE ||" in boot
    assert 'indexOf("tour=agent")' in boot
    assert 'kept.push("tour=agent")' in app_js
    assert boot.index("openStartHere(asked.view === START_HERE);") < boot.index("return;")
    assert app_js.count("openStartHere(asked.view === START_HERE);") == 1
    known = _between(app_js, "function knownView(", "\n}\n")
    assert "return installedViews.startHere ? START_HERE_VIEW : null;" in known


def test_the_start_here_tab_comes_first() -> None:
    app_js = read(APP_JS)
    build = _between(app_js, "function buildViewTabs(", "\n}\n")
    assert build.index("if (installedViews.startHere) {") < build.index(
        'viewTab("studi0-tab-graph", "graph", null, ui.stage.id)'
    )
    # Made again when the installed views arrive, never twice over.
    assert "ui.viewTabs.parentNode.removeChild(ui.viewTabs);" in build


def test_the_start_here_panel_is_the_pages_own_markup() -> None:
    """Cloned from a template in index.html, never a frame, never a route."""
    app_js = read(APP_JS)
    panel = _between(app_js, "function buildStartHerePanel(", "\n}\n")
    assert 'document.getElementById("studi0-start-here")' in panel
    assert "document.importNode(template.content, true)" in panel
    assert "iframe" not in panel and "fetch(" not in panel
    assert 'panel.querySelector("[data-start-here-go]")' in panel
    assert "chooseView(null);" in panel
    choose = _between(app_js, "function chooseView(", "\n}\n")
    assert "view.builtin" in choose and "buildStartHerePanel()" in choose


def test_the_start_here_words_are_the_decided_ones() -> None:
    template = _start_here_template()
    text = re.sub(r"\s+", " ", template)
    for words in START_HERE_COPY:
        assert words in text, words


def test_the_start_here_markup_is_plain() -> None:
    """No inline style, no handler, no em-dash; each picture has words."""
    template = _start_here_template()
    assert "style=" not in template
    assert not re.search(r"\son[a-z]+=", template)
    assert "\u2014" not in template
    assert "<iframe" not in template
    assert 'aria-label="Walkthrough steps"' in template
    assert 'aria-live="polite"' in template
    assert 'data-start-here-go' in template


def test_the_guide_has_a_complete_path_without_the_artwork() -> None:
    app_js = read(APP_JS)
    guide = _between(app_js, "function showSupportExample(", "\n}\n")
    assert '["Goal", "Tools", "Decision"]' in guide
    for words in (
        "Look inside the agent", "In the code", "What AI can read",
        "Check both tools", "See the reply", "Track A5678", "Start over",
        "Try a question with your AI",
    ):
        assert words in guide
    assert "aria-current" in guide
    assert "aria-pressed" in guide
    assert "fetch(" not in guide and "state.graph" not in guide
    assert "postMessage" not in guide and "sessionStorage" not in guide


def test_guide_shortcuts_require_the_matching_fresh_declarations() -> None:
    script = read(APP_JS)
    predicate = _between(script, "function hasSupportBuild(", "\n}\n")
    assert 'state.buildStatus !== "fresh"' in predicate
    assert 'parts["triage::decide"]' in predicate
    assert "SUPPORT_EXAMPLE.goal" in predicate
    assert "SUPPORT_EXAMPLE.tools.every" in predicate
    assert "tool.intent" in predicate and "tool.expects" in predicate
    panel = _between(script, "function buildStartHerePanel(", "\n}\n")
    assert "if (!shortcut || !hasSupportBuild()) return;" in panel
    assert "inspectPart(shortcut.dataset.inspect)" in panel
    assert 'data-do="copy"' in script
    assert "navigator.clipboard.writeText(prompt.textContent)" in script
    assert "clipboard.read" not in script


def test_search_is_ranked_and_uses_text_nodes_for_project_values() -> None:
    script = read(APP_JS)
    finder = _between(script, "function searchParts(", "\n}\n")
    assert "shortName(name) === term" in finder
    assert "intent.toLowerCase().includes(term)" in finder
    assert "matches.sort((a, b) => a.rank - b.rank)" in finder
    assert "Show tests and docs" in finder and "Show framework" in finder
    assert "isStaleModule(part.module)" in finder and "inspectPart(id)" in finder
    assert "innerHTML" not in finder
    assert "if (ui.finder.open) return;" in script


def test_focus_uses_each_edge_without_collapsing_parallel_relationships() -> None:
    script = read(APP_JS)
    model = _between(script, "function buildModel(", "\n}\n")
    assert "adjacent.get(id).push(edge)" in model
    assert "if (i && id === edge.source) return" in model
    focus = _between(script, "function renderFocus(", "\n}\n")
    assert "state.model.adjacent.get(id)" in focus
    assert "row.dataset.family = edge.family" in focus
    assert "state.layout.visible[e.source]" in focus
    assert "state.layout.visible[e.target]" in focus
    assert "focusEdge(edge)" in focus
    assert "isStaleModule(component.module)" in focus
    assert "innerHTML" not in focus
    assert "fitToView" not in focus and "viewBox =" not in focus
    zoom = _between(script, "function zoomToPart(", "\n}\n")
    assert "stopFollowing();" in zoom and "easeViewTo(" in zoom
    assert "collapseOverrides[part.module] = false" in zoom
    assert "selection.edge !== state.model.edges[state.selection.id]" in focus
    assert "state.model.components[focusView.anchor]" in script
    css = read(APP_CSS)
    assert ".stage.show-activity" in css and ".switch-pane" in css
    assert ".focus-pane button:focus-visible" in css


def test_a_part_named_in_the_address_is_selected_by_the_click_path() -> None:
    app_js = read(APP_JS)
    boot = _between(app_js, "function boot(", "\n}\n")
    assert "addressPart = asked.part;" in boot
    apply = _between(app_js, "function applyGraph(", "\n}\n")
    assert apply.index("renderInspector();") < apply.index("selectAddressPart();")
    pick = _between(app_js, "function selectAddressPart(", "\n}\n")
    # Asked once: the name is let go whether or not it matched.
    assert pick.index("addressPart = null;") < pick.index("select(")
    assert "state.model.components[name] ? name : null" in pick
    assert "shortName(ids[i]) === name" in pick
    assert "!state.layout.visible[id]" in pick
    assert 'select({ type: "node", id: id });' in pick
    # Nothing in it moves the page off the tab on show.
    assert "chooseView" not in pick and "showError" not in pick


def test_the_start_here_styles_use_the_tokens() -> None:
    """Every color in the section is a token, so the dark set covers it."""
    app_css = read(APP_CSS)
    section = _between(app_css, "start here */", "banner */")
    assert ".start-here-column {" in section
    values = re.findall(
        r"(?:fill|stroke|color|background|border[a-z-]*):\s*([^;]+);", section
    )
    assert values
    for value in values:
        assert "#" not in value and "rgb" not in value, value
