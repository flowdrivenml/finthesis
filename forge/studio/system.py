"""Settings and the checks of the Diagnostics page."""

from fastapi import APIRouter

from forge.historical.engine import managed
from forge.startup.context import ApplicationContext
from forge.studio import configuration
from forge.studio.doctor import checks


def router(context: ApplicationContext) -> APIRouter:
    api = APIRouter()

    api.include_router(configuration.router(context))

    @api.get("/diagnostics")
    def diagnostics() -> dict[str, str]:
        results = {
            key: value
            for key, value in checks(context).items()
            if key not in {"interpreter", "checkout"} and "/" not in value and "\\" not in value
        }
        for target in managed.inventory(context.paths, research=True)["targets"]:
            results[f"Engine · {target['target']}"] = target["status"]
        return results

    return api
