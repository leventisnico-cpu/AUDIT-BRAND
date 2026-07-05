"""Ingest layer: column-mapping-driven CSV loaders + data-quality gate."""

from .loaders import DataQualityError, IngestResult, ingest_all, load_feed

__all__ = ["DataQualityError", "IngestResult", "ingest_all", "load_feed"]
