"""Coerce SHACL range bounds without discarding explicit RDF datatypes."""

from copy import copy

from oldaplib.src.helpers.oldaperror import OldapErrorValue
from oldaplib.src.xsd.floatingpoint import FloatingPoint
from oldaplib.src.xsd.xsd_float import Xsd_float
from oldaplib.src.xsd.xsd_integer import Xsd_integer


class Numeric:
    """Keep typed bounds intact and infer integer or float for untyped inputs."""

    def __new__(cls, value: Xsd_integer | int | FloatingPoint | float | str,
                validate: bool = False) -> Xsd_integer | FloatingPoint:
        if isinstance(value, (Xsd_integer, FloatingPoint)):
            # Integer wrappers support in-place arithmetic. Keep the bound independent.
            return copy(value)
        if isinstance(value, int):
            return Xsd_integer(value)
        if isinstance(value, float):
            return Xsd_float(value)
        try:
            return Xsd_integer(str(value), validate=validate)
        except OldapErrorValue:
            return Xsd_float(str(value), validate=validate)
