"""Public interface for offline email analysis."""

from .engine import analyze
from .models import Report, ScanError

__all__ = ["analyze", "Report", "ScanError"]
