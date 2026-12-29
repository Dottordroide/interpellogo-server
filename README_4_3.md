# InterpelloGO 4.3 — Nazionale
**Dottordroide · 29 dicembre 2026**

Aggiornamento del collector Python 4.2 (non dell'APK). Nessuna migrazione D1,
nessuna modifica al Worker, nessuna nuova chiave necessaria.

## Punto di partenza: il tuo log 4.2

| Indicatore | 4.2, ultimo log |
|---|---:|
| Fonti programmate | 110 |
| Fonti lette | 67 |
| Fonti fallite | 43 |
| Regioni pianificate | 20 |
| Regioni con fonti lette | 19 |
| Province con fonti lette | 35 |
| Avvisi raccolti nel ciclo | 9 |
| Avvisi con scadenza/orario | 9 |
| Avvisi con CDC | 8 |
| Ricerche Tavily | 5 |
| Pagine Tavily candidate | 0 |

La regione non letta era Trentino-Alto Adige; i nove avvisi provenivano
dagli uffici di Roma, Firenze e Padova. Non si può concludere da un solo
ciclo che il numero di avvisi attivi sia aumentato o diminuito in assoluto.

## Novità della 4.3
1. **Trentino-Alto Adige:** sei fonti aggiuntive, di cui quattro da
   consultare per pubblicazioni e due puramente informative. Se disponibili,
   priorità a una fonte di Trento e una di Bolzano; ulteriore tentativo su
   altra origine quando la regione rimane non letta. Le procedure MAD generiche
   non contano come interpelli. Le due province hanno procedure autonome,
   e le supplenze brevi trentine possono passare tramite SMS agli aventi titolo.
2. **Portale nazionale:** riconoscimento delle pagine di verifica (anche su
   robots.txt); cooldown esponenziale a partire da 6 ore, non aggirato.
   Distinzione fra elenco esplicitamente vuoto, formato non riconosciuto
   ed errore di accesso. Lettura di tabelle con intestazioni anche riordinate,
   celle etichettate, schede individuali e scadenza candidature; solo una data
   di candidatura esplicitamente indicata costituisce scadenza. Le schede
   possono chiarire una scadenza mancante nell'indice o uno stato chiuso.
   Riesame limitato e rotante delle schede, massimo 32 per tabella (42 nel
   fallback precedente). I controlli delle schede si fermano se bloccati.
3. **Indirizzi obsoleti:** quattro sostituzioni di dominio esplicitamente
   verificate: Villasor, Galilei-Campailla Modica, Tito Acerbo Pescara e
   IC 09 Valdonega Verona. Sono in `aliases43.csv`. Il collector sostituisce
   solo la radice identica registrata, non modifica il tuo CSV e non inventa
   indirizzi. Le fonti aggiornate entrano anche nella rotazione curata.
4. **Tavily:** mantiene il tetto di cinque query basic per slot Worker,
   fino a trenta al giorno (930 in un mese di 31 giorni, se la chiave è
   dedicata); fino a tre query con domini istituzionali pertinenti per slot,
   selezione aperta nelle altre due, una senza filtro temporale per recuperare
   archivi indicizzati meno recentemente. Tutti i risultati richiedono comunque
   lettura e verifica della fonte; i testi dei risultati di ricerca non
   vengono pubblicati come avvisi. Limite 40 pagine candidate per slot.
5. **Archivi territoriali:** fino a due pagine successive pubblicamente
   collegate nello stesso archivio; conserva il budget delle prime otto
   pubblicazioni ordinarie e due alternative, aggiunge fino a 4 ordinarie
   e una alternativa, massimo 40 tentativi di lettura dei PDF collegati.
   Continua a richiedere avviso pertinente, CDC o ruolo e scadenza esplicita.
6. **Rotazione intelligente:** fonti produttive negli ultimi sette giorni
   ottengono al massimo il 20% dei posti aggiuntivi del batch scolastico;
   resta una scuola per regione se disponibile e gli altri posti restano
   per fonti meno recentemente tentate. Memoria 4.2 invariata e compatibile:
   i nuovi campi si popolano dalle successive esecuzioni.

## Installazione (stesso repository)
1. Conserva il commit 4.2 come backup ed estrai lo ZIP.
2. Copia nella radice del repository del collector (non del progetto Android):
   ``collector.py``, ``discovery.py``, ``coverage42.py``,
   ``improvements43.py``, ``fonti43.csv``, ``aliases43.csv`` e
   ``test_43.py``. Sovrascrivi i tre moduli esistenti, aggiungi i quattro
   nuovi file. Il pacchetto contiene anche gli altri file compatibili della
   4.2 per ripristino o installazione in un repository incompleto.
3. **Non cancellare/sovrascrivere i tuoi `sources.csv` e `schools.csv`.**
   Mantieni i requisiti, i moduli 4.2 e gli altri test già presenti. Nel dubbio
   confronta le copie incluse con le personalizzazioni del tuo repository.
4. Nel workflow GitHub già attivo, `.github/workflows/collect.yml`,
   aggiungi `test_43.py` in fondo al comando di test. Non creare un secondo
   workflow. Il modello aggiornato è in `Workflow/collect.yml`; se il workflow
   in uso è personalizzato, unisci soltanto questa modifica e conserva il resto.
5. Stessi segreti, inclusi SERVER_URL, INGEST_TOKEN, TAVILY_API_KEY;
   stesso BATCH_SIZE=60 consigliato, stessa frequenza nominale di 30 minuti.
   Mantieni il prefisso cache `collector-state42-` e il file
   `.collector-state/sources42.json` per conservare la storia. Il costo
   di Actions dipende dal piano e dalla durata dei cicli.
6. Actions → workflow Raccolta interpelli → Run workflow.
   I 93 test devono passare prima della raccolta e dell'ingestione.
   Non devi aggiornare Worker/Cloudflare, né compilare nuovamente l'APK.

## Come leggere il nuovo log
- `collectorVersion: '4.3'`: conferma dell'aggiornamento.
- `regionsPlannedNames`, `regionsReadNames`, `regionsMissing`: copertura
  del piano e delle fonti non informative effettivamente consultate.
  `regionsInformationRead` e `informationSourcesRead`: fonti informative
  separate. `noticeRegions` e `noticeRegionsCount`: regioni con avvisi
  accettati nel ciclo; è normale che siano meno di quelle lette.
- `nationalChallenge`, `nationalFetchErrors`, `nationalUnknownMarkup`,
  `nationalExplicitEmpty`, `nationalTableRows`, `nationalDetailsAttempted`,
  `nationalDetailsRecognized`, `nationalDetailErrors`, `nationalRows`.
  Un valore 0 in tutti i campi nazionali può indicare che la fonte non è stata
  pianificata nel ciclo a causa del cooldown, non assenza di interpelli.
- `webQueries`, `webResults`, `webRejectedDomains`, `webRejectedTitles`,
  `webRejectedURLs`, `webDuplicateResults`, `webScopedQueries`,
  `webArchiveQueries`, `webPages` (candidate), `webPagesRead`,
  `webPagesFailed`, `webPagesSuppressed`, `webQualifiedRows`.
  Se webQueries=0 potrebbe non essere stata riservata una nuova finestra.
- `sourcesWithNotices`, `productiveSources7d`, `aliasesApplied`,
  `aliasesAvailable`, `officeArchivePages`, `stateCooldown`.

Confronta 3–5 cicli (e più giorni per la copertura), non solo un singolo log.
Né 20 regioni lette né un numero maggiore di avvisi nel ciclo sono garantiti:
dipendono da disponibilità, nuove pubblicazioni, scadenze, politiche dei siti e
tempo effettivo del runner. Se GitHub termina il job per timeout dopo la
lettura più approfondita, verifica il log prima di cambiare i parametri.

## Verifiche e limiti
- Compilazione sintattica di tutti i moduli Python.
- 63 test unitari selezionati superati localmente (inclusi 9 nuovi);
  93 definiti complessivamente. BeautifulSoup non è installata in questo
  ambiente: è stata usata una sentinella solo per importare i moduli ed eseguire
  i test che non richiedono parsing HTML; qualunque parsing HTML avrebbe
  fallito. Non è stato eseguito il resto della suite qui.
- Il workflow installa i requisiti reali ed esegue **tutti** i test prima di
  raccogliere. Non ho eseguito un deploy né una raccolta live con la tua chiave
  Tavily e il tuo Worker; le nuove fonti sono state identificate da pagine
  pubbliche indicizzate, non garantite accessibili dal runner.
- Nessun aggiramento di challenge, robots.txt o certificati HTTPS. Nessuna
  candidatura inviata dal collector. Il formato delle righe, qualityVersion=2,
  rimane lo stesso.

## Riferimenti
- [Portale nazionale](https://servizi.istruzioneliguria.gov.it/nazionali.php)
- [Vivoscuola — assunzioni a tempo determinato](https://www.vivoscuola.it/Lavorare-nella-scuola/Assunzioni/Docenti/Docenti-della-scuola-a-carattere-statale/Assunzioni-a-tempo-determinato3)
- [Vivoscuola — MAD](https://www.vivoscuola.it/Schede-informative/Domanda-di-messa-a-disposizione-MAD-per-il-personale-docente)
- [Provincia autonoma di Bolzano — albo](https://scuola-italiana.provincia.bz.it/it/albo)
- [Provincia autonoma di Bolzano — docenti a tempo determinato](https://scuola-italiana.provincia.bz.it/it/lavorare-sistema-scolastico/docenti-a-tempo-determinato)
- [Tavily Search](https://docs.tavily.com/documentation/api-reference/endpoint/search)
- [Villasor — denominazione provinciale](https://www.sardegnaautonomie.it/comuni/comune-di-villasor)

## Rollback
Ripristina il commit 4.2, mantenendo invariati Worker, database e APK.
Non cancellare il repository o le credenziali.
