"""Install only FinThesis-owned assets into the active Python environment."""

import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from forge.lab.projects import RESEARCH_KERNEL
from forge.shared.errors import FinThesisError

THEME = "finthesis-lab-theme"
KERNEL = RESEARCH_KERNEL["name"]
SHARE = Path(sys.prefix) / "share/jupyter"
BUNDLE = Path(__file__).with_name("labextension")


def kernel_spec(executable: str = sys.executable) -> dict[str, object]:
    return {
        "argv": [executable, "-I", "-m", "ipykernel_launcher", "-f", "{connection_file}"],
        "display_name": RESEARCH_KERNEL["display_name"],
        "language": "python",
        "metadata": {"debugger": True},
    }


def _publish(target: Path, source: Path) -> None:
    """Only replace directories from a previous managed installation."""
    marker = ".finthesis-managed"
    (source / marker).write_text("1")
    if target.is_symlink() or (target.exists() and not (target / marker).is_file()):
        raise FinThesisError(
            f"Unmanaged Jupyter component {target.name}. Preserve it before setup."
        )
    if not target.exists():
        source.rename(target)
        return
    previous = source.with_name("previous")
    target.rename(previous)
    try:
        source.rename(target)
    except BaseException:
        previous.rename(target)
        raise
    shutil.rmtree(previous)


def install(share: Path = SHARE) -> None:
    share.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=share) as staging:
        kernel = Path(staging) / KERNEL
        kernel.mkdir()
        (kernel / "kernel.json").write_text(json.dumps(kernel_spec(), indent=2))
        (share / "kernels").mkdir(exist_ok=True)
        _publish(share / "kernels" / KERNEL, kernel)
        if (BUNDLE / "package.json").is_file():
            extension = Path(staging) / THEME
            shutil.copytree(BUNDLE, extension)
            (share / "labextensions").mkdir(exist_ok=True)
            _publish(share / "labextensions" / THEME, extension)


if __name__ == "__main__":
    install()
