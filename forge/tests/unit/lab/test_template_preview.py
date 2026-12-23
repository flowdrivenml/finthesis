"""Template previews read notebooks as text. They never import or run them."""

import base64
import json
from pathlib import Path

from forge.lab.editors import Editor
from forge.lab.projects import preview

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 16).decode()


def marimo(*cells: str) -> bytes:
    return ("import marimo\n\napp = marimo.App()\n\n" + "\n\n".join(cells) + "\n").encode()


def test_marimo_cells_markdown_and_generated_wrappers(tmp_path: Path) -> None:
    marker = tmp_path / "executed"
    source = marimo(
        f"@app.cell\ndef _():\n    import marimo as mo\n    open({str(marker)!r}, 'w')\n    return (mo,)",
        '@app.cell(hide_code=True)\ndef _(mo):\n    mo.md("""\n    # Depth\n\n    Review the book.\n    """)\n    return',
        '@app.cell\ndef _(mo, rows):\n    mo.md(f"Rows: {rows:,}")\n    return',
        "@app.cell\ndef _():\n    def spread(a, b):\n        return a - b\n    return (spread,)",
        "@app.cell\ndef _():\n    return",
    )
    result = preview.parse(source, "marimo")
    assert not marker.exists()
    assert [c.kind for c in result.cells] == ["code", "markdown", "markdown", "code", "code"]
    assert "return (mo,)" not in result.cells[0].source
    assert result.cells[1].source == "# Depth\n\nReview the book." and result.cells[1].hidden
    assert result.cells[2].dynamic and "{rows}" in result.cells[2].source
    assert "return a - b" in result.cells[3].source
    assert "return (spread,)" not in result.cells[3].source
    assert result.cells[4].source == ""
    assert result.source == source.decode()
    assert preview.heading(result.cells) == "Depth"
    assert preview.summary(result.cells) == "Review the book."


def test_card_text_has_no_markdown_markup() -> None:
    result = preview.parse(
        marimo(
            '@app.cell\ndef _(mo):\n    mo.md("## The `mid` **price**\\n\\n![a](b.png)\\n\\nSee [notes](https://example.org).")\n    return'
        ),
        "marimo",
    )
    assert preview.heading(result.cells) == "The mid price"
    assert preview.summary(result.cells) == "See notes."


def test_jupyter_outputs_are_passive_and_bounded() -> None:
    outputs = [
        {"output_type": "stream", "text": ["\x1b[31mred\x1b[0m\n"]},
        {"output_type": "display_data", "data": {"image/png": PNG}},
        {"output_type": "display_data", "data": {"image/png": "bm90IGFuIGltYWdl"}},
        {"output_type": "display_data", "data": {"text/html": "<script>x()</script>"}},
        {"output_type": "error", "ename": "ValueError", "evalue": "boom"},
    ]
    document = {
        "cells": [
            {"cell_type": "markdown", "source": ["# Title\n", "Body"]},
            {"cell_type": "code", "source": "1", "execution_count": 2, "outputs": outputs},
            {"cell_type": "raw", "source": "raw"},
            {"cell_type": "future", "source": "?"},
        ]
    }
    result = preview.parse(json.dumps(document).encode(), "jupyter")
    assert [c.kind for c in result.cells] == ["markdown", "code", "raw", "unknown"]
    assert result.cells[1].execution_count == 2
    shown = result.cells[1].outputs
    assert [o.kind for o in shown] == ["text", "image", "interactive", "interactive", "error"]
    assert shown[0].text == "red\n"
    assert "script" not in shown[3].text


def test_unreadable_empty_and_oversized_files_say_so() -> None:
    cases: list[tuple[Editor, bytes]] = [
        ("marimo", b"def ("),
        ("jupyter", b"{"),
        ("marimo", b"x = 1\n"),
    ]
    for editor, source in cases:
        result = preview.parse(source, editor)
        assert not result.cells and result.diagnostics and result.source == source.decode()
    empty = preview.parse(b'{"cells": []}', "jupyter")
    assert not empty.cells and not empty.diagnostics
    long = {"cells": [{"cell_type": "code", "source": "x" * 100_001}] * 501}
    result = preview.parse(json.dumps(long).encode(), "jupyter")
    assert len(result.cells) == 500 and result.total_cells == 501
    assert result.cells[0].truncated and len(result.diagnostics) == 2
    assert len(result.source) > 50_000_000


def test_imports_are_static_and_skip_the_standard_library() -> None:
    result = preview.parse(
        marimo(
            "@app.cell\ndef _():\n    import json\n    import sklearn.svm\n    from yaml import safe_load\n    return",
            "@app.cell\ndef _():\n    try:\n        import cv2\n    except ImportError:\n        cv2 = None\n    return",
        ),
        "marimo",
    )
    assert {(i.module, i.optional) for i in preview.imports(result.cells)} == {
        ("sklearn", False),
        ("yaml", False),
        ("cv2", True),
    }
