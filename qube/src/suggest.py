"""Suggerimenti della home di qView: un gioco da (ri)scoprire e consigli per usare Qube al meglio."""
import datetime
import random
import time

TIPS = [
    "Durante un gioco premi il tasto Guide: il gioco va in pausa e si apre la Guida.",
    "Nella scheda Prestazioni scopri i tuoi FPS medi e se a frenarti è la CPU o la GPU.",
    "Dal menu del tasto Guide puoi attivare il contatore FPS sopra il gioco.",
    "Nella scheda TV trovi YouTube in versione TV, le altre app, i tuoi video e il DVD nel lettore.",
    "In qView premi Start per aprire la Guida, anche senza un gioco in corso.",
    "Il tasto Guide apre la Guida in qualsiasi gioco, anche se non l'hai avviato da Qube.",
    "Inserisci un MP3 CD o un DVD con musica: lo trovi in Musica › Disco, diviso in album.",
    "Nella Libreria premi Y per filtrare i giochi: Tutti, Recenti, Steam o PC.",
    "Nella pagina di un album premi Y su un brano per aggiungerlo a una playlist.",
    "Il riquadro «Consigliati per te» in Musica crea un mix dai tuoi ascolti.",
    "Inserisci un CD audio: in Musica › Disco lo ascolti subito o lo importi in FLAC o MP3 320.",
    "Ogni gioco può usare il suo account Steam: si imposta in Impostazioni › Giochi.",
    "Usi un controller non Xbox? Attiva il mapping in Impostazioni › Mapping.",
    "Con HidHide i giochi vedono solo il controller virtuale: niente comandi doppi.",
    "Scegli la città del meteo in Impostazioni › Meteo, o lascia quella automatica.",
    "Copertine, sfondi e logo di ogni gioco si cambiano in Impostazioni › Giochi.",
    "In Musica: su dalla griglia porta alle viste, giù ai comandi di riproduzione.",
    "X mette in pausa o riprende la musica ovunque in qView; LT e RT cambiano brano.",
    "Un gioco bloccato si chiude dalla sua pagina o dal menu del tasto Guide.",
    "Il collegamento «Qube qView» del menu Start apre Qube direttamente in modalità TV.",
    "Cambia il colore principale di Qube in Impostazioni › Aspetto.",
    "Nella pagina di una playlist LB e RB spostano il brano selezionato.",
    "«Apri i giochi sullo schermo di Qube» fa partire i giochi sul monitor della TV.",
    "Nella Libreria, su dalla prima riga porta ai filtri.",
    "Quando parte un brano compare una notifica in alto a destra: si spegne in Impostazioni › Audio.",
]


def _ago(days: float) -> str:
    d = int(days)
    if d < 14:
        return f"{d} giorni"
    if d < 60:
        return f"{d // 7} settimane"
    if d < 365:
        return f"{d // 30} mesi"
    return "più di un anno" if d < 730 else f"{d // 365} anni"


def suggest_game(games: list, exclude_ids: set, now: float | None = None):
    """(gioco, motivo) da proporre oggi; None se non c'è niente da suggerire.
    Stesso suggerimento per tutta la giornata (finché non ci giochi)."""
    now = now or time.time()
    today = datetime.date.fromtimestamp(now)
    rng = random.Random(today.toordinal())
    best = None
    for g in sorted(games, key=lambda g: g.id):
        if g.id in exclude_ids:
            continue
        if g.last_played and now - g.last_played < 3 * 3600:
            continue                                  # appena giocato: meglio altro
        if not g.last_played:
            recent = g.added and now - g.added < 14 * 86400
            score, reason = (1.3, "Aggiunto di recente: non l'hai ancora provato") if recent else \
                (1.0, "Non l'hai ancora provato")
        else:
            days = (now - g.last_played) / 86400
            if days > 14:
                score, reason = 0.8 + min(days, 180) / 180, f"Non ci giochi da {_ago(days)}"
            elif g.play_count >= 5:
                score, reason = 0.6, "Uno dei tuoi preferiti"
            else:
                score, reason = 0.4, "Riprendi da dove eri rimasto"
        score += rng.random() * 0.9
        if best is None or score > best[0]:
            best = (score, g, reason)
    return (best[1], best[2]) if best else None


def first_tip() -> int:
    return random.randrange(len(TIPS))
