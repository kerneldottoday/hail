"""The shimmering logo: same letters on every frame, a band of light that moves."""

from hail import tui_logo


def test_every_frame_spells_the_logo_and_tagline():
    text = tui_logo.frame(7).plain
    assert all(line.rstrip() in text for line in tui_logo.LOGO) and tui_logo.TAGLINE in text


def test_the_band_moves_and_the_sweep_repeats():
    styles = [[str(span.style) for span in tui_logo.frame(s).spans] for s in (0, 10, tui_logo.PERIOD + 10)]
    assert styles[0] != styles[1] and styles[1] == styles[2]


def test_the_band_lights_some_letters_and_rests_off_screen():
    lit = {str(s.style) for s in tui_logo.frame(10).spans}
    assert any(g in style for g in tui_logo.GLOW for style in lit)
    resting = {str(s.style) for s in tui_logo.frame(tui_logo.PERIOD - 1).spans if "dim" not in str(s.style)}
    assert resting == {f"bold {tui_logo.BASE}"}


def drawn(used, width=40, height=20):
    return {
        y: tui_logo.behind(y, used, width, height) for y in range(height) if tui_logo.behind(y, used, width, height)
    }


def test_behind_the_threads_the_whole_logo_sits_in_the_middle_of_the_empty_lines():
    lines = drawn(used=5)
    assert list(lines) == [10, 11, 12, 13, 14] and [text for _, text in lines.values()] == list(tui_logo.LOGO)
    assert {column for column, _ in lines.values()} == {(40 - tui_logo.WIDTH) // 2}


def test_without_room_for_all_of_it_there_is_no_logo():
    assert len(drawn(used=13)) == 5 and drawn(used=14) == {} and drawn(used=50) == {} and drawn(5, width=10) == {}
