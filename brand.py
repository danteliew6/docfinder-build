"""White-label configuration for the synthetic demo data.

Default is UNBRANDED: no operator name appears anywhere in the generated data. Set DOCFINDER_BRAND
to put a fleet operator's name on vessels, fleets and management companies, and DOCFINDER_PORTAL to
point the generated links at their real portal host.
"""
import os

BRAND = os.environ.get("DOCFINDER_BRAND", "").strip()
PORTAL = os.environ.get("DOCFINDER_PORTAL", "https://portal.example.com").rstrip("/")


def branded(name):
    """'Gulf Star' -> '<Brand> Gulf Star', or unchanged when no brand is configured."""
    return f"{BRAND} {name}".strip()
