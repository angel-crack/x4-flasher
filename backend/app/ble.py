"""The reader's Bluetooth sync through the owner's phone (firmware src/network/BleSync).

The reader advertises a GATT service for a few seconds before it tries WiFi. The
Negentropix iPhone app connects, and this server does everything that needs the
reader's key, so the key never leaves it:

1. The reader shows a key id (kid) and a fresh nonce. The phone asks
   POST /api/phone/auth for the MAC that proves it may talk to that reader.
2. The phone pulls the queued reading sessions and posts them to
   POST /api/phone/sync, which stores them (same idempotent ids as a direct
   upload), relays them to MyLife, and answers with the ack MAC and what the
   reader would have fetched over WiFi (Hoy, the tabs, the sleep picture), each
   with its MAC. The phone writes those to the reader.

Key: HMAC-SHA256(key = the device's tokenHash, "negx-ble-v1"); kid: the first 16
hex of SHA-256("kid|" + tokenHash). The reader derives both from its token.
"""

import hashlib
import hmac

KEY_LABEL = b"negx-ble-v1"


def ble_key(token_hash: str) -> bytes:
    return hmac.new(token_hash.encode(), KEY_LABEL, hashlib.sha256).digest()


def kid(token_hash: str) -> str:
    return hashlib.sha256(f"kid|{token_hash}".encode()).hexdigest()[:16]


def mac(key: bytes, msg: str | bytes) -> str:
    return hmac.new(key, msg.encode() if isinstance(msg, str) else msg, hashlib.sha256).hexdigest()


def auth_mac(key: bytes, nonce: str) -> str:
    return mac(key, f"auth|{nonce}")


def ack_mac(key: bytes, nonce: str, n: int) -> str:
    return mac(key, f"ack|{nonce}|{n}")


def put_mac(key: bytes, nonce: str, what: str, body: str) -> str:
    return mac(key, f"put|{nonce}|{what}|".encode() + body.encode())
