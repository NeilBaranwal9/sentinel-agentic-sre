from __future__ import annotations


def calculate_total(subtotal_cents: int, tax_rate_raw: str) -> int:
    """Compute tax-inclusive order total in cents from runtime tax rate string."""
    tax_rate = float(tax_rate_raw)
    if tax_rate < 0.0 or tax_rate > 1.0:
        raise ValueError(f"Tax rate out of range [0, 1]: {tax_rate}")
    tax_cents = round(subtotal_cents * tax_rate)
    return subtotal_cents + tax_cents
