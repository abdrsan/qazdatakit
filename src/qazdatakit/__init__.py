from importlib.metadata import PackageNotFoundError, version

from .atlas import Atlas
from .catalog import DataError, Dataset, FetchError
from .client import Kazakhstan
from .validation import Report, validate

try:
    __version__ = version("qazdatakit")
except PackageNotFoundError:
    __version__ = "0.1.0a2"

__all__ = [
    "Atlas",
    "DataError",
    "Dataset",
    "FetchError",
    "Kazakhstan",
    "Report",
    "__version__",
    "validate",
]
