"""Richieste HTTPS di Qube (meteo, MusicBrainz, download di PresentMon).

Si usano i certificati aggiornati di certifi: su alcuni PC l'archivio di Windows fa scegliere a Python
una catena con un certificato scaduto ("certificate has expired"). Se la verifica con certifi non
riesce (per esempio dietro un proxy aziendale con un certificato proprio) si riprova con quelli di Windows.
"""
import ssl
import urllib.error
import urllib.request

_ctx = None


def context() -> ssl.SSLContext:
    global _ctx
    if _ctx is None:
        try:
            import certifi
            _ctx = ssl.create_default_context(cafile=certifi.where())
        except Exception:
            _ctx = ssl.create_default_context()
    return _ctx


def _cert_error(e: Exception) -> bool:
    reason = getattr(e, "reason", e)
    return isinstance(reason, ssl.SSLCertVerificationError) or "CERTIFICATE_VERIFY_FAILED" in str(reason)


def urlopen(req, timeout: float = 10.0):
    """Come urllib.request.urlopen, con i certificati di certifi e ripiego su quelli di sistema."""
    try:
        return urllib.request.urlopen(req, timeout=timeout, context=context())
    except (urllib.error.URLError, ssl.SSLError) as e:
        if not _cert_error(e):
            raise
        return urllib.request.urlopen(req, timeout=timeout, context=ssl.create_default_context())
