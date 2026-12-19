"""Public index identity rules shared by the asset workspace and quote adapters."""

from collections.abc import Iterable
from typing import Any

Row = dict[str, Any]

# Explicit observations, including identifiers absent from the description table.
HSI_PRICE_CODES = {
    "02033.00": ("HSHYLV", "hiHSHYLV"),
    "02053.00": ("HSMCHYI", "hiHSMCHYI"),
    "02055.00": ("HSSCHKY", "hiHSSCHKY"),
    "02096.00": ("HSTECH2L", "hiHSTECH2L"),
    "02222.00": ("HSIT", "hiHSIT"),
    "02223.00": ("HSITI", "hiHSITI"),
    "02238.00": ("HSSEHDE", "hiHSSEHDE"),
    "02284.00": ("HSBIO2L", "hiHSBIO2L"),
    "02285.00": ("HSBIOS", "hiHSBIOS"),
    "02286.00": ("HSB2SI", "hiHSB2SI"),
    "02287.00": ("HSB2LT", "hiHSB2LT"),
    "02288.00": ("HSCEISC", "hiHSCEISC"),
    "02289.00": ("HSTECHSC", "hiHSTECHSC"),
}
HSI_LEGACY = {"HSI" + k.replace(".", "V"): v[0] for k, v in HSI_PRICE_CODES.items()}
HSI_PRICE_ASSETS = {
    alias + ".HI": symbol + ".HI" for old, symbol in HSI_LEGACY.items() for alias in (old, symbol)
}


# These price versions require a current description row. Never seed static GJ codes.
REGIONAL_PRICES = {
    "03101.00": ("HSUST", "hiHSUST"),
    "03102.00": ("HSUSB", "hiHSUSB"),
    "02162.00": ("SCCEA", "hiSCCEA"),
    "02094.00": ("HSSSHTS", "hiHSSSHTS"),
    "03100.00": ("HSCNE", "hiHSCNE"),
    "01041.00": ("AHXAH", "hiAHXAH"),
}
REGIONAL_ASSETS = {symbol + ".HI": code for code, (symbol, _) in REGIONAL_PRICES.items()}
for asset, code in REGIONAL_ASSETS.items():
    HSI_PRICE_ASSETS[asset] = asset
    HSI_PRICE_ASSETS["HSI" + code.replace(".", "V") + ".HSID"] = asset


def nasdaq_classic_rows(rows: Iterable[Row]) -> list[Row]:
    """Filter GIW ExportDirectory records. Entitlement does not imply US-only exposure."""
    return [
        row
        for row in rows
        if row["Asset Type"] == "EQ" and row["Entitlement"] == "U.S. Classic (NASDAQ / PHLX)"
    ]
