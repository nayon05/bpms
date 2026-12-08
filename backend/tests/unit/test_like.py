from app.shared.like import ESCAPE, contains_pattern


def test_plain_text_is_wrapped_lowercased_and_trimmed():
    assert contains_pattern("  Ann  ") == "%ann%"
    assert contains_pattern("") == "%%"


def test_like_metacharacters_lose_their_meaning():
    assert contains_pattern("100%") == "%100\\%%"
    assert contains_pattern("a_b") == "%a\\_b%"
    assert contains_pattern("%") == "%\\%%"
    assert contains_pattern("_") == "%\\_%"


def test_the_escape_character_itself_is_escaped_first():
    assert ESCAPE == "\\"
    assert contains_pattern("a\\b") == "%a\\\\b%"
    assert contains_pattern("\\%") == "%\\\\\\%%"          # backslash then percent: both neutralised


def test_only_the_outer_wildcards_remain():
    for text in ("a%b", "x_y", "\\", "%%__", "normal"):
        inner = contains_pattern(text)[1:-1]
        i = 0
        while i < len(inner):
            if inner[i] == ESCAPE:
                i += 2                                      # an escaped character, neutral
                continue
            assert inner[i] not in "%_", (text, inner)
            i += 1
