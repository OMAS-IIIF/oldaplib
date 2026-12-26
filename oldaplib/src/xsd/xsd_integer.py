from __future__ import annotations

from typing import TYPE_CHECKING, Self

from pystrict import strict

from oldaplib.src.helpers.oldaperror import OldapErrorValue
from oldaplib.src.helpers.serializer import serializer
from oldaplib.src.xsd.xsd import Xsd
from oldaplib.src.xsd.xsd_string import Xsd_string

if TYPE_CHECKING:
    from oldaplib.src.xsd.floatingpoint import FloatingPoint


#@strict
@serializer
class Xsd_integer(Xsd):
    """
    Base class for XSD Schema integer classes, implements directly the XSD Schema
    [xsd:integer](https://www.w3.org/TR/xmlschema11-2/#integer) datatype.

    Comparisons use the numeric values of OLDAP integer and floating-point
    wrappers and native Python integers and floats. Equal numbers share a hash
    even when their RDF datatypes differ.
    """
    _value: int

    def __init__(self, value: Xsd | int | str, validate: bool = False):
        """
        Constructor for Xsd_integer
        :param value: Value to convert to Xsd_integer
        :type value: Xsd | int | str
        :raises OldapErrorValue: Value cannot be converted to Xsd_integer
        """
        if isinstance(value, Xsd_integer):
            self._value = value._value
        elif isinstance(value, int):
            self._value = value
        elif isinstance(value, Xsd_string):
            if not value.value:
                raise OldapErrorValue(f'Value {value.value} cannot be converted to Xsd_integer')
            try:
                self._value = int(value.value)
            except ValueError as err:
                raise OldapErrorValue(str(err))
        else:
            try:
                self._value = int(value)
            except ValueError as err:
                raise OldapErrorValue(str(err))

    def __str__(self) -> str:
        """
        String representation of Xsd_integer
        :return: string
        """
        return str(self._value)

    def __repr__(self) -> str:
        """
        Constrctor string representation of Xsd_integer in constructor form
        :return: string
        """
        return f'{type(self).__name__}({str(self._value)})'

    def __hash__(self) -> int:
        """
        Hash value of Xsd_integer
        :return: Hash value
        """
        return hash(self._value)

    def __int__(self) -> int:
        """
        Converts Xsd_integer to integer
        :return: integer value
        """
        return self._value

    def _comparison_value(self, other: Self | FloatingPoint | int | float) -> int | float:
        """Unwrap numeric operands without truncating fractional values.

        Unsupported operands raise OldapErrorValue.
        """
        if isinstance(other, Xsd_integer):
            return other.value
        if isinstance(other, (int, float)):
            return other

        # FloatingPoint also compares against Xsd_integer.
        from oldaplib.src.xsd.floatingpoint import FloatingPoint
        if isinstance(other, FloatingPoint):
            return other.value
        raise OldapErrorValue(f'Cannot compare Xsd_integer("{self._value}") to {type(other).__name__}')

    def __eq__(self, other: Self | FloatingPoint | int | float | None) -> bool:
        if other is None:
            return False
        return self._value == self._comparison_value(other)

    def __ne__(self, other: Self | FloatingPoint | int | float | None) -> bool:
        if other is None:
            return True
        return self._value != self._comparison_value(other)

    def __lt__(self, other: Self | FloatingPoint | int | float) -> bool:
        return self._value < self._comparison_value(other)

    def __le__(self, other: Self | FloatingPoint | int | float) -> bool:
        return self._value <= self._comparison_value(other)

    def __gt__(self, other: Self | FloatingPoint | int | float) -> bool:
        return self._value > self._comparison_value(other)

    def __ge__(self, other: Self | FloatingPoint | int | float) -> bool:
        return self._value >= self._comparison_value(other)

    def __neg__(self) -> Self:
        return Xsd_integer(-self._value, validate=False)

    def __add__(self, other: Self | int) -> Self:
        return Xsd_integer(self._value + int(other), validate=False)

    def __iadd__(self, other) -> Self:
        self._value += int(other)
        return self

    def __sub__(self, other: Self | int) -> Self:
        return Xsd_integer(self._value - int(other), validate=False)

    def __isub__(self, other: Self | int) -> Self:
        self._value -= int(other)
        return self

    def __mul__(self, other: Self | int) -> Self:
        return Xsd_integer(self._value * int(other), validate=False)

    def __imul__(self, other: Self | int) -> Self:
        self._value *= int(other)
        return self

    def __div__(self, other: Self | int) -> Self:
        return Xsd_integer(self._value / int(other), validate=False)

    def __idiv__(self, other: Self | int) -> Self:
        self._value /= int(other)
        return self

    def _as_dict(self) -> dict[str, int]:
        """
        Internal method for JSON serialization based on @serializer decorator
        :return: dict
        """
        return {'value': self._value}

    @property
    def toRdf(self) -> str:
        """
        Converts Xsd_integer to RDF string
        :return: RDF string representation of Xsd_integer
        """
        xsddummy, name = type(self).__name__.split('_')
        return f'"{str(self._value)}"^^xsd:{name}'

    @property
    def value(self) -> int:
        """
        Converts Xsd_integer to integer
        :return: integer
        """
        return self._value

