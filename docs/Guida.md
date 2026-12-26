# GestureScroll: guida

Scorri, cambi app e regoli il volume con la mano davanti alla webcam. Funziona **senza internet** e non salva immagini.

## Accendere e spegnere

- **È tutto in una finestra sola**, con cinque pagine: *Dal vivo* (webcam, accendi, pausa), *Gesti*, *Calibra*, *Guida*, *Impostazioni*. Si apre con un doppio clic su `GestureScroll.pyw` o con un doppio clic sull'icona vicino all'orologio.
- Se chiudi la finestra, GestureScroll resta acceso vicino all'orologio. Per chiuderlo davvero: tasto destro sull'icona, *Esci*.
- Se hai eseguito `install_autostart.ps1`, parte da solo con Windows, senza aprire la finestra: vedi solo l'icona (forse sotto la freccetta ^). Il pallino sull'icona dice lo stato: verde = acceso, giallo = in pausa, arancione = webcam persa, grigio = spento (la webcam è chiusa).
- **Ctrl+Alt+S** accende e spegne. Lo stesso fanno il pulsante *Accendi/Spegni* e la voce *Gesti accesi* nel menu dell'icona. Se GestureScroll è già avviato, riaprire `GestureScroll.pyw` mostra la finestra e accende i gesti.
- **Ctrl+Alt+P** mette in pausa e riprende: la webcam resta accesa, ma nessun gesto fa niente.
- Menu dell'icona (tasto destro): *Apri GestureScroll*, *Gesti accesi*, *Pausa*, *Mostra webcam*, *Gesti* (accendi o spegni i singoli gesti), *Calibra…*, *Guida*, *Impostazioni*, *Esci*.

## I gesti

Tieni la mano comoda, come quando leggi, con il **polso un po' sopra il bordo basso** dell'immagine.

| Gesto | Cosa fa | Di serie |
|---|---|---|
| **Pugno** tenuto | scorre **su** finché lo tieni, accelerando piano | acceso |
| **Indice e medio alzati**, tenuti | scorre **giù** finché li tieni | acceso |
| **Richiamo** con indice e medio (piegali e riaprili, come "vieni qui") | scende di un tratto | acceso |
| Mano aperta, **colpo a destra** | app successiva (Alt+Tab) | acceso |
| Mano aperta, **colpo a sinistra** | app precedente | acceso |
| Mano aperta, colpo in su | visione attività (Win+Tab) | spento |
| Mano aperta, colpo in giù | mostra il desktop (Win+D) | spento |
| **Pollice su / giù** tenuto | volume su / giù: un passo subito, poi uno ogni 0,3 s (al massimo 10) | acceso |
| **T con le mani** (time-out), tenuta un attimo | pausa / ripresa | acceso |
| Pizzico pollice-indice che si allarga / si chiude, con una mano | zoom avanti / indietro (Ctrl+rotellina) | spento |

- Si scorre nella finestra su cui stavi lavorando (PDF, browser…), non in quella di GestureScroll.
- Un colpo da solo ti porta all'app di prima. Per andare più indietro nella lista fai i colpi uno dopo l'altro, a meno di un secondo e mezzo di distanza: finché vedi il riquadro delle app di Windows, ogni colpo a destra sposta la selezione avanti e ogni colpo a sinistra indietro. Quando ti fermi, Windows passa all'app scelta. Un colpo dopo una pausa più lunga riparte da capo (e quindi torna all'app di prima).
- Per il **pollice su** punta il pollice ben in alto, quasi in verticale: inclinato di lato il gesto si ferma dopo pochi passi. Lo stesso per il **pollice giù**: ben verso il basso.
- La mano aperta ferma **non** mette più in pausa: per la pausa usa la T o Ctrl+Alt+P.
- I gesti spenti si accendono dalla pagina *Gesti*, con effetto immediato.

## Il riquadro in basso a destra

| Vedi | Significa |
|---|---|
| **Acceso** verde | acceso, i gesti funzionano |
| **In pausa** giallo | in pausa: T o Ctrl+Alt+P per riprendere |
| **Spento** grigio | appena spento (poi il riquadro sparisce) |
| **Webcam persa, riprovo…** arancione | la webcam non risponde: riprovo da solo, sempre più di rado |
| Mano vista / Mano non vista | se la tua mano è inquadrata |
| disegno della mano con un anello | il gesto che sto riconoscendo: ad anello pieno parte |
| Scorro in su, App successiva, Volume giù… | l'ultima azione fatta (resta un secondo) |
| **alza un po' la mano** | il polso è sul bordo basso dell'immagine o la mano sparisce spesso: alzala di qualche centimetro |

Il riquadro si nasconde da *Impostazioni*, dove scegli anche la **lingua** (inglese o italiano, vale subito). Nella pagina *Dal vivo* la linea tratteggiata ti dice dove tenere il polso (sopra). Doppio clic sull'immagine per lo schermo intero, di nuovo doppio clic o Esc per uscire.

## Calibrazione (solo quando vuoi tu)

Se un gesto funziona male, apri la pagina **Calibra** e premi **Inizia**. Non parte mai da sola.

- Dura circa **4-5 minuti**. Intanto i gesti sono spenti; si riaccendono quando finisci o annulli.
- Prima controlla l'inquadratura ("alza un po' la mano"), poi ti chiede, uno alla volta: lettura normale, pugno, due dita su, richiamo, pollice su e giù, colpi a destra e a sinistra, T, pizzico e di nuovo lettura. Tra un passo e l'altro hai qualche secondo per leggere e riposare la mano.
- Se in un passo la mano si è vista poco (meno del 70%), puoi **rifarlo** o andare avanti.
- Alla fine vedi l'esito di ogni gesto: **Riuscito**, **Da rifare** o **Non provato**. Con **Usa questa** si accendono solo i gesti riusciti (quelli non provati restano come prima); con **Tieni quella di prima** non cambia niente.
- Per tornare indietro: copia `data/profile.prev.json` sopra `data/profile.json`. Per tornare alle impostazioni di fabbrica cancella `data/profile.json`.

## Se qualcosa non va

| Problema | Cosa fare |
|---|---|
| Non succede niente | Guarda il riquadro: se è spento premi Ctrl+Alt+S, se è in pausa premi Ctrl+Alt+P. Controlla che il gesto sia acceso nella pagina *Gesti*. |
| "mano non vista" o "alza un po' la mano" | Alza la mano di qualche centimetro: il polso deve stare sopra la linea tratteggiata. Più luce aiuta. |
| Scorre da solo mentre leggi | Spegni *Scorri* o *Richiamo* dalla pagina *Gesti*, oppure rifai la calibrazione. |
| Cambia app da solo | Spegni *Colpo a destra/sinistra* dalla pagina *Gesti*. |
| Resta in pausa | Hai fatto una T senza volerlo: Ctrl+Alt+P o di nuovo la T. |
| "webcam persa, riprovo…" | Un'altra app usa la webcam (Teams, Zoom, Fotocamera): chiudila, riprovo da solo. Dopo 2 minuti arriva un avviso. |
| La scorciatoia non funziona | Un altro programma la usa già: cambiala in `config.json` (`hotkey`, `pause_hotkey`) e riavvia. |
| La calibrazione si interrompe | Chiudi le app che usano la webcam e premi di nuovo *Inizia*. |
| Il volume o lo zoom sono troppo sensibili | Spegnili dalla pagina *Gesti*. |

Registro: `logs/gesturescroll.log`. Le impostazioni della pagina *Impostazioni* e le scorciatoie sono in `config.json`; i gesti e le soglie in `data/profile.json`. La mano di `config.json` vale finché non fai una calibrazione: da lì in poi vale quella registrata dalla calibrazione in `data/profile.json`.
