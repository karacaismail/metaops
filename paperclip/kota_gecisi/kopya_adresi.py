#!/usr/bin/env python3
"""The live-address guard of the quota-switch tests (AJA-6605).

The copy tests and olcum.py work only on a separate Paperclip copy. The live
Paperclip is at http://127.0.0.1:3100. The guard parses the address and compares
the host name and the port number. It returns the address rewritten from the
checked parts, so the caller opens exactly what was checked.
"""
import urllib.parse

SUNUCU = "127.0.0.1"
CANLI_PORT = 3100
RED = "Adres ayri kopyayi gostermeli, canli Paperclip'i degil: http://127.0.0.1:<port>"


def kopya_adresi(adres):
    """Returns http://127.0.0.1:<port> for a copy address. Raises ValueError for anything else."""
    if not isinstance(adres, str):
        raise ValueError(RED)
    # Only plain visible ASCII. Blocks spaces, control characters and non-ASCII digits.
    if not adres or any(not "!" <= harf <= "~" for harf in adres):
        raise ValueError(RED)
    if any(harf in adres for harf in "?#@\;"):  # query, fragment, user info, backslash, parameter
        raise ValueError(RED)
    if not adres.startswith("http://"):
        raise ValueError(RED)
    parcalar = urllib.parse.urlsplit(adres)
    try:
        port = parcalar.port
    except ValueError:
        raise ValueError(RED) from None
    if parcalar.scheme != "http" or parcalar.hostname != SUNUCU or parcalar.username is not None:
        raise ValueError(RED)
    if parcalar.path not in ("", "/") or parcalar.query or parcalar.fragment:
        raise ValueError(RED)
    if port is None or not 1 <= port <= 65535 or port == CANLI_PORT:
        raise ValueError(RED)
    return "http://%s:%d" % (SUNUCU, port)
