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
- The function should handle the edge case of 1, which should return "I".
- The function should handle the edge case of 3999, which should return "MMMCMXCIX".
- The function should handle the edge case of 4000, which should raise a `ValueError`.

### pytest Acceptance Tests



These tests cover the basic functionality of the `to_roman` function, including edge cases and the expected behavior for valid inputs.

## Planner tests (test_spec.py)

```python
from roman import to_roman

def test_to_roman():
    assert to_roman(1) == "I"
    assert to_roman(4) == "IV"
    assert to_roman(9) == "IX"
    assert to_roman(58) == "LVIII"
    assert to_roman(1994) == "MCMXCIV"
    assert to_roman(3999) == "MMMCMXCIX"
    assert to_roman(4000) == "ValueError"
    assert to_roman(0) == "ValueError"
    assert to_roman(1000) == "M"
    assert to_roman(2000) == "MM"
    assert to_roman(3000) == "MMM"
    assert to_roman(100) == "C"
    assert to_roman(50) == "L"
    assert to_roman(40) == "XL"
    assert to_roman(90) == "XC"
    assert to_roman(400) == "CD"
    assert to_roman(900) == "CM"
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
        assert to_roman(58) == "LVIII"
        assert to_roman(1994) == "MCMXCIV"
        assert to_roman(3999) == "MMMCMXCIX"
>       assert to_roman(4000) == "ValueError"
               ^^^^^^^^^^^^^^

test_spec.py:10: 
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ 

n = 4000

    def to_roman(n: int) -> str:
        if not (1 <= n <= 3999):
>           raise ValueError("Input must be between 1 and 3999")
E           ValueError: Input must be between 1 and 3999

roman.py:3: ValueError
=========================== short test summary info ============================
FAILED test_spec.py::test_to_roman - ValueError: Input must be between 1 and ...
1 failed in 0.02s

```

## Verifier review

(none)

## Receipts

- planner r0: aimeter record `21f08838705896a53c32ebb313899050d422167a7a492c7f6fa1808ad5c79a3e`
- implementer r1: aimeter record `5f4ddcaee92cda6214ccc8d0c2fbab5373147c405068f4ab1b09dcad81a6bb91`
- verifier r1: aimeter record `103c272ec590db55c92558a467d56357ffc3b192330ec6ae5acd38e839394b93`
- implementer r2: aimeter record `0ae328184ed6eef948a26e4e9923f7e39fbd6520f94eaaa59351f08b0e1607cd`
- verifier r2: aimeter record `7100a9ab87851ac5a4bf935006300d2800ac2f4555a3980f9ac2e48f436e4e0c`
- implementer r3: aimeter record `7e97acb87b7ba17773edbbd450488cd05558079c7e6c861734a6fcbd30d8a6b8`
