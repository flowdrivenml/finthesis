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
  --background: #151513;
  --foreground: #fff4df;
  --card: #1c1c19;
  --card-foreground: #e5ddcf;
  --muted: #252521;
  --muted-foreground: #bdb6a8;
  --border: #494640;
  --primary: #ffce70;
  --primary-foreground: #231d13;
  --accent: #393935;
  --accent-foreground: #fff4df;
  --destructive: #ff947c;
  --ring: #ffce70;
  --chart-1: #5ce1f6;
  --chart-2: #c19bff;
  --chart-3: #64e3af;
  --chart-4: #ffa76f;
}
:root { --font-mono: "JetBrains Mono", monospace; }
.cm-editor .cm-scroller, code, pre { font-family: var(--font-mono); }
.dark .cm-editor { background-color: #10151d; }
.dark .cm-editor .cm-gutters { background-color: #10151d; color: #bdb6a8; }
.dark .cm-editor.cm-focused { box-shadow: inset 2px 0 #ffce70; }
.dark a { color: #5ce1f6; }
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
            font = BUNDLE / "jetbrains-mono.woff2"
            if font.is_file():
                encoded = base64.b64encode(font.read_bytes()).decode()
                stream.write(
                    '@font-face{font-family:"JetBrains Mono";font-weight:100 800;src:url(data:font/woff2;base64,'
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
