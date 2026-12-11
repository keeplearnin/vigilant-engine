"""Claim-status notification: consent first, then a plain-language stage alert."""

from .alert import Decision, Template, notify, review_template
from .consent import CHANNELS, Choice, ConsentStore

__all__ = [
    "CHANNELS",
    "Choice",
    "ConsentStore",
    "Decision",
    "Template",
    "notify",
    "review_template",
]
