import getpass
import subprocess


def keychain_get(service: str) -> str:
    result = subprocess.run(
        ["security", "find-generic-password", "-a", getpass.getuser(), "-s", service, "-w"],
        capture_output=True, text=True,
    )
    if result.returncode != 0 or not result.stdout.strip():
        raise RuntimeError(f"Keychain item '{service}' not found")
    return result.stdout.strip()
