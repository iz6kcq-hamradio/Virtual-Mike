# HAM RADIO VIRTUAL MIKE by IZ6KCQ — v1.4.0

## Novità: collegamento TCI (Expert Electronics SunSDR / ExpertSDR)

Il programma può ora comandare una radio con protocollo **TCI** e scambiarne l'audio attraverso la rete locale, senza cavi USB audio né porte seriali. Provato con SunSDR2 PRO + ExpertSDR3 su un altro PC collegato via cavo.

- **Nuovo modo CAT "TCI"** (Impostazioni > Radio / CAT): frequenza VFO A e B, modo e **S-meter** letti dalla radio; PTT con comando TCI.
- **Audio RX/TX via TCI**: la voce elaborata va alla radio sulla rete; l'audio ricevuto arriva dalla rete e funzionano RX MONITOR (ascolto in cuffia) e REPLAY RX. Con questa opzione l'uscita Radio e l'ingresso RX della pagina Audio non servono.
- **Strumento PWR**: TCI non fornisce l'ALC, quindi con il modo TCI lo strumento ALC diventa **PWR** e mostra la potenza di uscita letta dalla radio; il campo **PWR (W)** imposta il fondo scala.
- **Taratura automatica del TX level con TCI**: non è disponibile; il programma mostra una finestra che spiega come tarare a mano il TX LEVEL guardando lo strumento PWR. Con TCI il TX LEVEL va alzato finché la potenza raggiunge quella impostata sulla radio.
- **Trasmissione stabile**: buffer dedicato con riserva per il flusso TCI, nessun ritardo dell'audio RX durante il TX, riduzione del ritardo dell'RX monitor al passaggio TX → RX.
- Nella schermata delle impostazioni TCI, sotto ogni campo c'è una breve descrizione del valore da inserire.
- Impostazioni TCI (IP, porta, ricevitore, audio via TCI, fondo scala PWR) salvate separatamente per RIG 1 e RIG 2.
- Nessuna libreria da installare: il client WebSocket è incluso nel programma.
- Diagnosi: le righe di `iz6kcq_error.log` che iniziano per `TCI` riportano picco inviato, potenza, buchi del buffer e intervalli delle richieste della radio.

## Altre modifiche
- **Numero di versione** nel titolo della finestra, dopo il nome del programma.
- **RX monitor**: con il cursore del volume a fine corsa l'audio ora va davvero a zero.
- **Manuale riscritto** (menu e PDF, 6 lingue): niente più capitoli "Novità" delle singole versioni; 17 capitoli per argomento con la descrizione completa di funzioni e impostazioni, compreso il modo TCI. Il PDF riporta la versione nel titolo.

## Come si usa
1. In ExpertSDR attiva il server TCI (porta predefinita 50001).
2. Impostazioni > Radio / CAT: modo CAT = TCI; scrivi IP, porta e numero ricevitore; lascia acceso "Audio RX/TX via TCI".
3. Premi CONNETTI.
4. Regola il TX LEVEL a mano con lo strumento PWR (vedi il capitolo "Taratura automatica del TX level", paragrafo CON TCI).
