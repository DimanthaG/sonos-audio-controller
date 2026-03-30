"""
Windows Firewall helpers for SonosStream.

SonosStream hosts an HTTP stream on a local port (default 5000).
Sonos speakers on the LAN need inbound access to that port, which Windows
Firewall blocks by default.  These helpers add/check/remove the allow-rule.

All netsh operations require elevated (admin) privileges.  The functions here
attempt the operation directly first; if that fails they escalate via UAC
using `Start-Process … -Verb RunAs` so the user sees a single UAC prompt.
"""

import logging
import subprocess

logger = logging.getLogger(__name__)

RULE_NAME = "SonosStream"


# ── Low-level helpers ─────────────────────────────────────────────────────────

def _netsh(*args: str, elevate: bool = False) -> tuple[bool, str]:
    """
    Run a netsh advfirewall command.
    Returns (success, output_text).
    If elevate=True, runs via PowerShell Start-Process -Verb RunAs (UAC prompt).
    """
    cmd = ["netsh", "advfirewall", "firewall", *args]
    if elevate:
        ps_cmd = " ".join(f'"{a}"' if " " in a else a for a in cmd)
        try:
            subprocess.run(
                [
                    "powershell", "-NoProfile", "-Command",
                    f"Start-Process -FilePath cmd -ArgumentList '/c {ps_cmd}' "
                    f"-Verb RunAs -Wait",
                ],
                timeout=30,
            )
            return True, "(elevated)"
        except Exception as exc:
            return False, str(exc)
    else:
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=10,
            )
            output = (result.stdout + result.stderr).strip()
            return result.returncode == 0, output
        except Exception as exc:
            return False, str(exc)


# ── Public API ────────────────────────────────────────────────────────────────

def rule_exists(port: int = 5000) -> bool:
    """Return True if an inbound allow rule for this port already exists."""
    ok, out = _netsh("show", "rule", f"name={RULE_NAME}")
    if ok and "allow" in out.lower():
        return True
    # Also do a broad search by port in case the rule was added manually
    ok2, out2 = _netsh("show", "rule", "dir=in", "protocol=TCP", f"localport={port}")
    return ok2 and "allow" in out2.lower()


def add_rule(port: int = 5000, elevate: bool = False) -> bool:
    """
    Add an inbound allow rule for TCP port *port*.
    Returns True if the rule now exists (whether just added or already present).
    """
    if rule_exists(port):
        logger.info("Firewall rule already present (port %d).", port)
        return True

    ok, out = _netsh(
        "add", "rule",
        f"name={RULE_NAME}",
        "dir=in",
        "action=allow",
        "protocol=TCP",
        f"localport={port}",
        "profile=private,domain",
        elevate=elevate,
    )
    if ok:
        logger.info("Firewall rule added for port %d.", port)
    else:
        logger.warning("Could not add firewall rule (port %d): %s", port, out)
    return ok


def remove_rule() -> bool:
    """Remove the SonosStream firewall rule."""
    ok, out = _netsh("delete", "rule", f"name={RULE_NAME}")
    logger.info("Firewall rule removal: ok=%s  %s", ok, out)
    return ok


def add_rule_elevated(port: int = 5000) -> None:
    """Trigger a UAC prompt to add the rule as administrator."""
    add_rule(port=port, elevate=True)
