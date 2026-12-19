"""ontoslice: the parts of standard ontologies that a text uses."""

from .catalog import ask, categories
from .config import Config, load_config
from .errors import ConfigError, DownloadError, MissingExtraError, OntosliceError
from .pipeline import Pipeline, run
from .result import Result
from .subset.build import Branch
from .validate.shacl import ValidationReport

__version__ = "0.1.0"
__all__ = [
    "Branch", "Config", "ConfigError", "DownloadError", "MissingExtraError", "OntosliceError",
    "Pipeline", "Result", "ValidationReport", "__version__", "ask", "categories", "load_config", "run",
]  # fmt: skip
