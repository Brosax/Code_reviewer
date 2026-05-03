from app.adapters.base import BaseToolAdapter
from app.adapters.coverity import CoverityAdapter
from app.adapters.cppcheck import CppcheckAdapter
from app.adapters.cppdepend import CppDependAdapter
from app.adapters.flawfinder import FlawfinderAdapter
from app.adapters.splint import SplintAdapter


def build_adapter(name: str, project_root, output_dirs) -> BaseToolAdapter:
    adapters = {
        "cppcheck": CppcheckAdapter,
        "flawfinder": FlawfinderAdapter,
        "splint": SplintAdapter,
        "cppdepend": CppDependAdapter,
        "coverity": CoverityAdapter,
    }
    try:
        adapter_type = adapters[name]
    except KeyError as exc:
        raise ValueError(f"Unsupported adapter: {name}") from exc
    return adapter_type(project_root, output_dirs)

