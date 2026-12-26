"""Avvisi dei giochi chiusi da soli: su Windows Qube premeva «OK» nelle finestre di avviso dei giochi.

Su Qube OS i giochi Windows girano in Proton dentro gamescope: gli avvisi di Wine compaiono come finestre
normali che il controller può già chiudere (A = OK). Non c'è niente da premere al posto dell'utente.
"""


def dismiss_simple(pids: set, seen: set) -> list:
    return []
