"""Verify the detached Ed25519 signatures without importing licensed product code."""
import base64
import os
import sys
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_der_public_key


def main(manifests):
    der = base64.b64decode(os.environ["RELEASE_PUBLIC_KEY_B64"], validate=True)
    key = load_der_public_key(der)
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("release key is not Ed25519")
    failed = False
    for item in manifests:
        manifest = Path(item)
        try:
            key.verify(manifest.with_name("manifest.sig").read_bytes(), manifest.read_bytes())
        except (InvalidSignature, OSError) as error:
            print(f"SIGNATURE FAILED: {manifest}: {type(error).__name__}", file=sys.stderr)
            failed = True
        else:
            print(f"signature ok: {manifest}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
