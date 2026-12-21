"""Semantic terminal styles."""

from rich.theme import Theme

from forge.shared.terminal import palette


def build_theme() -> Theme:
    """Create the shared CLI theme."""
    return Theme(
        {
            "ft.body": palette.FG,
            "ft.heading": f"bold {palette.BLUE}",
            "ft.section": f"bold {palette.PURPLE}",
            "ft.dataset_id": palette.BLUE,
            "ft.identifier_detail": palette.BLUE,
            "ft.identifier": palette.CYAN,
            "ft.secondary": palette.MUTED,
            "ft.success": palette.GREEN,
            "ft.warning": palette.YELLOW,
            "ft.failure": palette.RED,
        },
    )
