"""Private, editable marimo defaults for one FinThesis project."""

import base64
import json
import sys
from contextlib import suppress
from pathlib import Path

from forge.lab.projects import Project
from forge.startup.context import ApplicationContext
from forge.studio.lab_install import BUNDLE
from forge.studio.lab_profile import process_environment

_STYLE = """
.dark {
  --background: #0a0f11;
  --foreground: #eff5f2;
  --card: #151d20;
  --card-foreground: #eff5f2;
  --muted: #202b2f;
  --muted-foreground: #9fb0ac;
  --border: #2b383b;
  --primary: #21e28f;
  --primary-foreground: #03160d;
  --accent: #202b2f;
  --accent-foreground: #eff5f2;
  --destructive: #ff6674;
  --ring: #eff5f2;
  --chart-1: #5cc8ff;
  --chart-2: #c3a1ff;
  --chart-3: #ffb547;
  --chart-4: #ff8fc7;
}
:root { --font-mono: "Red Hat Mono", monospace; }
.cm-editor .cm-scroller, code, pre { font-family: var(--font-mono); }
.dark .cm-editor { background-color: #151d20; }
.dark .cm-editor .cm-gutters { background-color: #151d20; color: #9fb0ac; }
.dark .cm-editor.cm-focused { box-shadow: inset 3px 0 #21e28f; }
.dark a { color: #5cc8ff; }
"""


def configure(
    context: ApplicationContext,
    project: Project,
    registry: str,
    folder: Path,
    executable: str = sys.executable,
    environment_id: str = "standard",
) -> dict[str, str]:
    env = process_environment(context, project, registry, executable, environment_id)
    env.update(
        XDG_CONFIG_HOME=str(folder / "config"),
        XDG_CACHE_HOME=str(folder / "cache"),
        XDG_DATA_HOME=str(folder / "data"),
    )
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    css = folder / "finthesis.css"
    with suppress(FileExistsError):
        with css.open("x") as stream:
            font = BUNDLE / "red-hat-mono.woff2"
            if font.is_file():
                encoded = base64.b64encode(font.read_bytes()).decode()
                stream.write(
                    '@font-face{font-family:"Red Hat Mono";font-weight:400 700;src:url(data:font/woff2;base64,'
                    + encoded
                    + ') format("woff2");}\n'
                )
            stream.write(_STYLE)
    with suppress(FileExistsError):
        with (folder / ".marimo.toml").open("x") as settings:
            settings.write(f"""[display]
theme = "dark"
custom_css = [{json.dumps(str(css))}]
code_editor_font_size = 14
cell_output = "below"
reference_highlighting = true

[runtime]
auto_instantiate = false
on_cell_change = "lazy"
auto_reload = "off"
reactive_tests = false

[completion]
activate_on_typing = true
signature_hint_on_typing = true
copilot = false

[ai]
enabled = false
allow_provider_config = false

[save]
autosave = "after_delay"
autosave_delay = 2500
format_on_save = false

[formatting]
line_length = 100

[diagnostics]
enabled = true

[language_servers.pylsp]
enabled = true
enable_ruff = true
enable_mypy = false
enable_flake8 = false
enable_pyflakes = false
enable_pylint = false
enable_pydocstyle = false

[language_servers.basedpyright]
enabled = false
[language_servers.ty]
enabled = false
[language_servers.pyrefly]
enabled = false
""")
    return env
