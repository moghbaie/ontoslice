"""Errors that are the user's to fix; the CLI prints them without a traceback."""


class OntosliceError(Exception):
    """Base class."""


class ConfigError(OntosliceError):
    """The configuration is invalid, or names something that does not exist."""


class DownloadError(OntosliceError):
    """An ontology could not be fetched from any known location."""


class MissingExtraError(OntosliceError):
    """An optional feature was requested but its packages are not installed."""

    def __init__(self, feature: str, extra: str) -> None:
        super().__init__(f"{feature} needs an optional dependency: pip install 'ontoslice[{extra}]'")
