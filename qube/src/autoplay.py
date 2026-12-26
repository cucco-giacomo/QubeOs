"""Dischi a Qube: in Qube OS nessun altro programma si prende i CD audio e i DVD inseriti.

Qube se ne accorge da solo (DiscMonitor) e li riproduce. Sul desktop Plasma l'avviso dei dispositivi
resta quello di Plasma.
"""


def apply(settings) -> bool:
    """Compatibilità con l'impostazione `disc_takeover`: non c'è niente da cambiare nel sistema."""
    return False
