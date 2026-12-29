"""Pipeline CLI presentation across captured and redirected streams."""

from pathlib import Path

from forge.shared.paths import ProjectPaths

FIXTURE = Path(__file__).resolve().parents[2] / "unit/historical/fixtures/bybit_pipeline.toml"


def install(workspace: Path, *, convert: bool = False) -> Path:
    directory = ProjectPaths.resolve(root=workspace).pipeline_config_dir
    directory.mkdir(parents=True, exist_ok=True)
    source = directory / "example.toml"
    body = FIXTURE.read_text()
    if convert:
        body += '\n[convert]\ntarget_quote = "USDT"\nmax_staleness_ns = 60000000000\n'
    source.write_text(body)
    return source


def test_documented_pipeline_recipes() -> None:
    import re

    from forge.historical.pipelines.config import load_recipe

    root = Path(__file__).resolve().parents[4]
    text = (root / "docs/content/reference/configuration/pipeline.md").read_text()
    examples = re.findall(r"\x60{3}toml\n(.*?)\x60{3}", text, re.DOTALL)
    recipes = [
        load_recipe(example.encode()) for example in examples if example.startswith("version")
    ]
    assert [len(recipe.stage_order()) for recipe in recipes] == [3, 4]
    options = recipes[1].convert
    assert options is not None
    assert options.selection_policy(recipes[1].version).mode == "automatic"
    assert "reference_stream_ids" not in options.model_fields_set
    assert options.resources.workers == 1
