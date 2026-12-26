"""The language of the interface. The texts in the code are English; Italian is looked up here.

t("Turn on") gives the text in the chosen language, t("{n} s left", n=3) fills it in. A text with
no translation is shown in English. tests/test_i18n.py checks that none is missing.
To add a language: one more dictionary, one entry in LANGUAGES, one in config.CHOICES and one in the
Settings page.
"""
from __future__ import annotations

_language = "en"


def set_language(code):
    global _language
    _language = code if code in LANGUAGES else "en"


def language():
    return _language


def t(text, **values):
    out = LANGUAGES[_language].get(text, text)
    return out.format(**values) if values else out


ITALIAN = {
    "Live": "Dal vivo",
    "Gestures": "Gesti",
    "Calibrate": "Calibra",
    "Guide": "Guida",
    "Settings": "Impostazioni",
    "On": "Acceso",
    "Paused": "In pausa",
    "Off": "Spento",
    "Webcam lost": "Webcam persa",
    "Calibrating": "Calibrazione",
    "Scroll": "Scorri",
    "Fist: up. Two raised fingers: down. It goes on as long as you hold it.":
        "Pugno: su. Due dita alzate: giù. Va avanti finché tieni il gesto.",
    "Beckon": "Richiamo",
    "Bend and reopen two fingers, like \"come here\": moves down a bit.":
        "Piega e riapri due dita, come \"vieni qui\": scende di un tratto.",
    "Volume": "Volume",
    "Thumb up is louder, thumb down is quieter. Hold it to continue.":
        "Pollice su alza, pollice giù abbassa. Tienilo per continuare.",
    "Next app": "App successiva",
    "Open hand, one firm swipe to the right (Alt+Tab).":
        "Mano aperta, colpo deciso verso destra (Alt+Tab).",
    "Previous app": "App precedente",
    "Open hand, one firm swipe to the left.": "Mano aperta, colpo deciso verso sinistra.",
    "Pause": "Pausa",
    "A T with both hands pauses. Another one resumes.":
        "Una T con le due mani ferma i gesti. Un'altra li riprende.",
    "All windows": "Tutte le finestre",
    "Open hand, swipe up (Win+Tab).": "Mano aperta, colpo in su (Win+Tab).",
    "Show the desktop": "Mostra il desktop",
    "Open hand, swipe down (Win+D).": "Mano aperta, colpo in giù (Win+D).",
    "Zoom": "Zoom",
    "Thumb and index finger together, then spreading or closing.":
        "Pollice e indice uniti che si allargano o si chiudono.",
    "Nothing happens": "Non succede niente",
    "Look at the state at the bottom left: if it is off turn it on, if it is paused resume. Then check that the gesture is on in the Gestures page.":
        "Guarda lo stato in basso a sinistra: se è spento accendi, se è in pausa riprendi. Poi controlla che il gesto sia acceso nella pagina Gesti.",
    "Your hand is not seen": "La mano non viene vista",
    "Raise it a few centimetres: the wrist must stay above the dashed line. More light helps.":
        "Alzala di qualche centimetro: il polso deve stare sopra la linea tratteggiata. Più luce aiuta.",
    "It scrolls or changes app by itself": "Scorre o cambia app da solo",
    "Turn that gesture off in the Gestures page, or calibrate again.":
        "Spegni quel gesto nella pagina Gesti, oppure rifai la calibrazione.",
    "It stays paused": "Resta in pausa",
    "You made a T without meaning to. Make it again, or use the pause shortcut.":
        "Hai fatto una T senza volerlo. Rifalla, oppure usa la scorciatoia della pausa.",
    "Another app is using it (Teams, Zoom, Camera). Close it: GestureScroll retries by itself.":
        "Un'altra app la sta usando (Teams, Zoom, Fotocamera). Chiudila: GestureScroll riprova da solo.",
    "Volume does not follow the thumb": "Il volume non segue il pollice",
    "Point the thumb straight up or down: sideways the gesture stops.":
        "Punta il pollice ben dritto, in alto o in basso: di lato il gesto si ferma.",
    "Offline: network blocked": "Offline: rete bloccata",
    "Turn on": "Accendi",
    "Turn off": "Spegni",
    "Resume": "Riprendi",
    "Turning off…": "Spengo…",
    "Turning on…": "Accendo…",
    "Calibration in progress": "Calibrazione in corso",
    "The webcam comes back here when you are done.": "La webcam torna qui quando hai finito.",
    "The webcam is off": "La webcam è spenta",
    "The webcam is not responding": "La webcam non risponde",
    "Another app may be using it. I keep retrying.": "Forse la sta usando un'altra app. Riprovo da solo.",
    "Starting the webcam…": "Accendo la webcam…",
    "It takes a few seconds.": "Ci vuole qualche secondo.",
    "Hand seen": "Mano vista",
    "No hand": "Nessuna mano",
    "Paused: make a T to resume": "In pausa: fai una T per riprendere",
    "Ready": "Pronto",
    "Raise your hand a little: the wrist is too low": "Alza un po' la mano: il polso è troppo in basso",
    "Ready when you are": "Pronto quando vuoi",
    "Gestures also work with this window closed": "I gesti funzionano anche a finestra chiusa",
    "One moment…": "Un momento…",
    "Click a card to turn the gesture on or off. It applies at once.":
        "Clicca una scheda per accendere o spegnere il gesto. Vale subito.",
    "GestureScroll is using your calibration.": "Ora GestureScroll usa la tua calibrazione.",
    "GestureScroll is using the factory settings.": "Ora GestureScroll usa le impostazioni di fabbrica.",
    "Calibrate to your hand": "Calibra sulla tua mano",
    "Start": "Inizia",
    "Analysing your gestures…": "Analizzo i tuoi gesti…",
    "Replaying the recording to pick the best thresholds. It can take a minute.":
        "Rigioco la registrazione e scelgo le soglie migliori. Può volerci un minuto.",
    "Calibration stopped": "Calibrazione interrotta",
    "Close": "Chiudi",
    "Preparing the webcam…": "Preparo la webcam…",
    "Cancel": "Annulla",
    "Calibration cancelled. Nothing has changed.": "Calibrazione annullata. Non è cambiato niente.",
    "Use this one": "Usa questa",
    "Done: GestureScroll is using the new calibration.":
        "Fatto: GestureScroll usa la nuova calibrazione.",
    "Keep the previous one": "Tieni quella di prima",
    "The previous calibration was kept.": "Ho tenuto la calibrazione di prima.",
    "If something goes wrong": "Se qualcosa non va",
    "Open the full guide": "Apri la guida completa",
    "Every choice applies at once.": "Ogni scelta vale subito.",
    "Hand": "Mano",
    "The hand that makes the gestures.": "La mano che fa i gesti.",
    "Right": "Destra",
    "Left": "Sinistra",
    "Both": "Entrambe",
    "If you have more than one, try another number.": "Se ne hai più di una, prova un altro numero.",
    "On-screen panel": "Riquadro sullo schermo",
    "Bottom right: state, gesture and last action.": "In basso a destra: stato, gesto e ultima azione.",
    "Shown": "Visibile",
    "Hidden": "Nascosto",
    "Shortcuts": "Scorciatoie",
    "Change them in the file config.json.": "Si cambiano nel file config.json.",
    "Webcam images are never saved.": "Le immagini della webcam non vengono mai salvate.",
    "Network connections blocked": "Connessioni di rete bloccate",
    "Turn it on and hold your hand comfortably, as when you read, with the wrist above the bottom edge of the picture.":
        "Accendi e tieni la mano comoda, come quando leggi, con il polso sopra il bordo basso dell'immagine.",
    "First read calmly, making no gestures.": "Prima leggi con calma, senza fare gesti.",
    "Then repeat the gestures, one at a time, when NOW appears.":
        "Poi ripeti i gesti, uno alla volta, quando compare ORA.",
    "Rest your hand between gestures.": "Tra un gesto e l'altro riposi la mano.",
    "About 5 minutes. Useful if some gesture is recognised badly.":
        "Circa 5 minuti. Serve se qualche gesto viene riconosciuto male.",
    "Your previous settings have not changed.": "Le impostazioni di prima non sono cambiate.",
    "{n} gestures recognised well": "{n} gesti riconosciuti bene",
    "1 gesture recognised well": "1 gesto riconosciuto bene",
    "The new calibration turns on the gestures that worked and turns off those to redo. The others stay as they are.":
        "Con la nuova calibrazione si accendono i gesti riusciti e si spengono quelli da rifare. Gli altri restano come sono.",
    "Passed": "Riuscito",
    "Redo": "Da rifare",
    "Not tested": "Non provato",
    "{toggle} turns it on and off, {pause} pauses. It scrolls the window you were working in, even with GestureScroll in front. Double-click the webcam for full screen.":
        "{toggle} accende e spegne, {pause} mette in pausa. Si scorre nella finestra su cui stavi lavorando, anche con GestureScroll davanti. Doppio clic sulla webcam: schermo intero.",
    "on and off": "accende e spegne",
    "pause": "pausa",
    "Language": "Lingua",
    "The language of the whole program.": "La lingua di tutto il programma.",
    "on": "acceso",
    "paused": "in pausa",
    "webcam lost, retrying": "webcam persa, riprovo",
    "off": "spento",
    "The profile cannot be saved ({error}). The change lasts until you quit.":
        "Non riesco a salvare il profilo ({error}). La modifica vale fino all'uscita.",
    "The calibration is using the webcam: finish or cancel it first.":
        "La calibrazione sta usando la webcam: prima finiscila o annullala.",
    "Hand model missing: {path}": "Modello della mano mancante: {path}",
    "mediapipe {found} is not the version verified offline ({needed}): webcam not started":
        "mediapipe {found} non è la versione verificata offline ({needed}): webcam non avviata",
    "The webcam is still closing: try again in a few seconds.":
        "La webcam si sta ancora chiudendo: riprova tra qualche secondo.",
    "Start failed: {error}": "Avvio non riuscito: {error}",
    "On. {toggle} to turn off, {pause} to pause.": "Acceso. {toggle} per spegnere, {pause} per la pausa.",
    "The setting cannot be saved ({error}). It lasts until you quit.":
        "Non riesco a salvare l'impostazione ({error}). Vale fino all'uscita.",
    "The guide file is missing.": "Il file della guida manca.",
    "The guide cannot be opened: {error}": "Non riesco ad aprire la guida: {error}",
    "Shortcut {keys} not available (already used, or not valid). Use the icon's menu or change it in config.json.":
        "Scorciatoia {keys} non disponibile (già usata o non valida). Usa il menu dell'icona o cambiala in config.json.",
    "Ready. {toggle} to turn the gestures on, {pause} to pause.":
        "Pronto. {toggle} per accendere i gesti, {pause} per la pausa.",
    "Open GestureScroll": "Apri GestureScroll",
    "Show webcam": "Mostra webcam",
    "Calibrate…": "Calibra…",
    "Quit": "Esci",
    "Gestures on": "Gesti accesi",
    "GestureScroll is already running, and there the gestures act for real: close it (Quit, in the icon's menu) and then start the dry run again.":
        "GestureScroll è già in esecuzione, e lì i gesti fanno sul serio: chiudilo (Esci, dal menu dell'icona) e poi riavvia la prova a secco.",
    "normal movements": "movimenti normali",
    "beckon": "richiamo",
    "swipe right": "colpo a destra",
    "swipe left": "colpo a sinistra",
    "T": "T",
    "Reading": "Lettura",
    "Fist": "Pugno",
    "Fist, again": "Pugno, di nuovo",
    "Two fingers": "Due dita",
    "Two fingers, tilted": "Due dita, inclinate",
    "Thumb up": "Pollice su",
    "Thumb up, sideways": "Pollice su, di profilo",
    "Thumb down": "Pollice giù",
    "Thumb down, sideways": "Pollice giù, di profilo",
    "Swipe right": "Colpo a destra",
    "Swipe left": "Colpo a sinistra",
    "T with both hands": "T con le due mani",
    "Pinch": "Pizzico",
    "Free reading": "Lettura libera",
    "{gesture}: hand hardly seen, not checked": "{gesture}: mano vista poco, non verificato",
    "{step}: scrolls for only {seconds:.1f} s": "{step}: scorre solo {seconds:.1f} s",
    "{step}: scrolls the wrong way": "{step}: scorre nel verso sbagliato",
    "{step}: scrolls by itself for {seconds:.1f} s": "{step}: scorre da solo per {seconds:.1f} s",
    "{step}: read as two fingers up ({seconds:.1f} s)":
        "{step}: scambiato per due dita su ({seconds:.1f} s)",
    "fist and two fingers scroll the right way": "pugno e due dita scorrono nel verso giusto",
    "{gesture}: step not recorded": "{gesture}: passo non registrato",
    "recognised {hits} of {cues} times ({need} needed)":
        "riconosciuto {hits} volte su {cues} (ne servono {need})",
    "false starts in other steps: {n}": "scatta da solo {n} volte negli altri passi",
    "recognised {hits} of {cues} times, never by itself":
        "riconosciuto {hits} volte su {cues}, mai da solo",
    "the T paused {hits} of {cues} times": "la T ha messo in pausa {hits} volte su {cues}",
    "false pauses: {n}": "pausa scattata da sola {n} volte",
    "T recognised {hits} of {cues} times": "T riconosciuta {hits} volte su {cues}",
    "{step}: the volume did not move": "{step}: volume fermo",
    "{step}: the volume went the wrong way": "{step}: volume nel verso sbagliato",
    "false volume changes: {n}": "volume cambiato da solo {n} volte",
    "thumb up and down go the right way": "pollice su e giù nel verso giusto",
    "there is no step for this gesture": "non c'è un passo per questo gesto",
    "I cannot see your hand. Hold it in front of the webcam, as when you read.":
        "Non vedo la mano. Mettila davanti alla webcam, come quando leggi.",
    "Raise your hand a little: the wrist must stay just above the bottom edge of the picture.":
        "Alza un po' la mano: il polso deve stare un po' sopra il bordo basso dell'immagine.",
    "Good, keep it there.": "Bene, tienila così.",
    "Continue anyway": "Continua comunque",
    "Framing": "Inquadratura",
    "about {n} min in all": "circa {n} min in tutto",
    "Again: {step}": "Di nuovo: {step}",
    "Next: {step}": "Prossimo: {step}",
    "rest your hand": "riposa la mano",
    "{n} s left": "{n} s alla fine",
    "NOW!": "ORA!",
    "Your hand was seen only {n}% of the time. Do you want to redo this step?":
        "Ho visto la mano solo il {n}% del tempo. Vuoi rifare questo passo?",
    "{step}: hand hardly seen": "{step}: mano vista poco",
    "Redo this step": "Rifai il passo",
    "Go on": "Vai avanti",
    "Done": "Fatto",
    "Analysis failed: {error}": "Analisi non riuscita: {error}",
    "Hold your hand the way you do when reading.\nMove it naturally, but make NO gestures.":
        "Mano in posa da lettura, come quando leggi.\nMuovila pure con naturalezza. NIENTE gesti.",
    "At the first NOW make a FIST (thumb tucked in)\nand hold it until the end.":
        "Al primo ORA chiudi il PUGNO (pollice chiuso)\ne tienilo fino alla fine.",
    "Again: at the first NOW make a FIST\nand hold it until the end.":
        "Ancora: al primo ORA chiudi il PUGNO\ne tienilo fino alla fine.",
    "At the first NOW raise INDEX and MIDDLE finger towards the screen\nand keep them up until the end.":
        "Al primo ORA alza INDICE e MEDIO verso lo schermo\ne tienili su fino alla fine.",
    "At the first NOW raise INDEX and MIDDLE finger with the hand slightly TILTED,\nas it feels comfortable. Keep them up.":
        "Al primo ORA alza INDICE e MEDIO con la mano un po' INCLINATA,\ncome ti viene comodo. Tienili su.",
    "At the first NOW: THUMB UP with the hand facing the screen.\nHold it until the end.":
        "Al primo ORA: POLLICE SU con la mano verso lo schermo.\nTienilo fino alla fine.",
    "At the first NOW: THUMB UP with the hand SIDEWAYS,\nas it comes naturally. Hold it.":
        "Al primo ORA: POLLICE SU con la mano DI PROFILO,\ncome ti viene naturale. Tienilo.",
    "At the first NOW: THUMB DOWN facing the screen.\nHold it until the end.":
        "Al primo ORA: POLLICE GIÙ verso lo schermo.\nTienilo fino alla fine.",
    "At the first NOW: THUMB DOWN SIDEWAYS.\nHold it until the end.":
        "Al primo ORA: POLLICE GIÙ DI PROFILO.\nTienilo fino alla fine.",
    "At every NOW: open hand, one firm swipe to the RIGHT,\nthen come back slowly.":
        "A ogni ORA: mano aperta, un colpo deciso verso DESTRA,\npoi torna con calma.",
    "At every NOW: open hand, one firm swipe to the LEFT,\nthen come back slowly.":
        "A ogni ORA: mano aperta, un colpo deciso verso SINISTRA,\npoi torna con calma.",
    "At every NOW make a T with both hands (time-out),\nhold it for a second, then lower them.":
        "A ogni ORA fai una T con le due mani (time-out),\ntienila un secondo, poi abbassa.",
    "At every NOW, with ONE hand: thumb and index together, then SPREAD them.\nThe other three fingers stay straight.":
        "A ogni ORA, con UNA mano: pollice e indice uniti, poi ALLARGALI.\nLe altre tre dita restano dritte.",
    "Pretend to read: scratch, take your glass,\nget comfortable. NO gestures.":
        "Fai finta di leggere: grattati, prendi il bicchiere,\nsistemati. NIENTE gesti.",
    "Beckon SLOWLY with index and middle finger\nevery time NOW appears.":
        "Richiamo CALMO con indice e medio\nogni volta che compare ORA.",
    "fist": "pugno",
    "two fingers up": "due dita su",
    "open hand": "mano aperta",
    "thumb up": "pollice su",
    "thumb down": "pollice giù",
    "pinch": "pizzico",
    "Scrolling up": "Scorro in su",
    "Scrolling down": "Scorro in giù",
    "Glide up": "Un tratto in su",
    "Glide down": "Un tratto in giù",
    "Task view": "Tutte le finestre",
    "Show desktop": "Mostra il desktop",
    "Volume up": "Volume su",
    "Volume down": "Volume giù",
    "Zoom in": "Ingrandisco",
    "Zoom out": "Riduco",
    "Pause / resume": "Pausa / riprendi",
    "Webcam lost, retrying…": "Webcam persa, riprovo…",
    "raise your hand a little": "alza un po' la mano",
    "hand seen": "mano vista",
    "hand not seen": "mano non vista",
    "Scroll (fist up, two fingers down)": "Scorri (pugno su, due dita giù)",
    "Beckon (scroll down a bit)": "Richiamo (scorri un po' giù)",
    "Swipe right (next app)": "Colpo a destra (app successiva)",
    "Swipe left (previous app)": "Colpo a sinistra (app precedente)",
    "Swipe up (task view)": "Colpo in su (visione attività)",
    "Swipe down (show desktop)": "Colpo in giù (mostra desktop)",
    "Thumb up/down (volume)": "Pollice su/giù (volume)",
    "T with both hands (pause)": "T con le mani (pausa)",
    "Pinch (zoom)": "Pizzico (zoom)",
    "config.json is not a JSON object": "config.json non è un oggetto JSON",
    "the webcam cannot be opened (another app may be using it)":
        "impossibile aprire la webcam (forse è usata da un'altra app)",
    "the webcam gives no images": "la webcam non restituisce immagini",
    "the webcam stopped responding": "la webcam ha smesso di rispondere",
    "Webcam unavailable for {minutes} min: still retrying. ({error})":
        "Webcam non disponibile da {minutes} min: continuo a riprovare. ({error})",
}

LANGUAGES = {"en": {}, "it": ITALIAN}
