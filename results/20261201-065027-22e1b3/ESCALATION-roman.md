# Escalation: roman

Status: **escalated** after 3 round(s).

Reason: no passing candidate after 3 rounds

Action for palmer: read the last failures below, then either fix the task/tests, raise run.max_rounds, or swap the implementer model in the config. Nothing was retried past the cap.

## Task

Write to_roman(n: int) -> str that converts an integer from 1 to 3999 to a Roman numeral using subtractive notation (4 is IV, 9 is IX, 40 is XL, 90 is XC, 400 is CD, 900 is CM). It must raise ValueError for any integer outside 1..3999.

## Planner spec

### SPEC

**Function Signature:**


**Behavior:**
- The function should convert integers from 1 to 3999 to their corresponding Roman numeral representations.
- It should use subtractive notation for numbers like 4 (IV), 9 (IX), 40 (XL), 90 (XC), 400 (CD), and 900 (CM).
- The function should raise a `ValueError` if the input integer is outside the range 1 to 3999.

**Edge Cases:**
- The function should handle the edge cases of 1, 4, 9, 40, 90, 400, and 900 correctly.
- The function should handle the edge case of 3999 correctly, returning "MMMCMXCIX".

### pytest Acceptance Tests



This test block includes the necessary imports, uses only the standard library, and contains deterministic tests that cover the specified behavior and edge cases.

## Planner tests (test_spec.py)

```python
from roman import to_roman

def test_to_roman():
    assert to_roman(1) == "I"
    assert to_roman(4) == "IV"
    assert to_roman(9) == "IX"
    assert to_roman(40) == "XL"
    assert to_roman(90) == "XC"
    assert to_roman(400) == "CD"
    assert to_roman(900) == "CM"
    assert to_roman(3999) == "MMMCMXCIX"
    
    with pytest.raises(ValueError):
        to_roman(0)
    with pytest.raises(ValueError):
        to_roman(4000)
    with pytest.raises(ValueError):
        to_roman(10000)
```

## Last candidate (roman.py)

```python
def to_roman(n: int) -> str:
    if not (1 <= n <= 3999):
        raise ValueError("Input must be between 1 and 3999")
    
    val = [
        1000, 900, 500, 400,
        100, 90, 50, 40,
        10, 9, 5, 4,
        1
    ]
    syms = [
        "M", "CM", "D", "CD",
        "C", "XC", "L", "XL",
        "X", "IX", "V", "IV",
        "I"
    ]
    
    roman_numeral = ""
    i = 0
    while n > 0:
        for _ in range(n // val[i]):
            roman_numeral += syms[i]
            n -= val[i]
        i += 1
    return roman_numeral
```

## Exact failures

```
F                                                                        [100%]
=================================== FAILURES ===================================
________________________________ test_to_roman _________________________________

    def test_to_roman():
        assert to_roman(1) == "I"
        assert to_roman(4) == "IV"
        assert to_roman(9) == "IX"
        assert to_roman(40) == "XL"
        assert to_roman(90) == "XC"
        assert to_roman(400) == "CD"
        assert to_roman(900) == "CM"
        assert to_roman(3999) == "MMMCMXCIX"
    
>       with pytest.raises(ValueError):
             ^^^^^^
E       NameError: name 'pytest' is not defined

test_spec.py:13: NameError
=========================== short test summary info ============================
FAILED test_spec.py::test_to_roman - NameError: name 'pytest' is not defined
1 failed in 0.01s

```

## Verifier review

(none)

## Receipts

- planner r0: aimeter record `df62d1023c98f9b56ee700263e91b43ff8961970e81a43fb8ef53650b2de123d`
- implementer r1: aimeter record `163e4907acc0242969b929824bdebd0cd3de6990d83b9ed50d00e1c066102518`
- implementer r2: aimeter record `48403664d25ce37d8f65ba5febb7f9c280399df7dc79e02653f75119421513fa`
- implementer r3: aimeter record `a9a3dab96e3623e6e9759757c09899b0d96fbde23355224f66c1ea9f05266532`
