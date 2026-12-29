# InterpelloGO — 4.4 Nazionale
**Dottordroide · 29 dicembre 2026**

Aggiornamento del collector a partire dal pacchetto 4.3 e dal suo hotfix 4.3.1.
Non cambia il Worker Cloudflare, non altera il database delle candidature, non
richiede un nuovo APK né un nuovo token. Rimane il payload qualityVersion=2.

## Perché questo aggiornamento
Nel log 4.3.1 l'archivio è stato aggiornato in 5m 24s con 12 righe, 63 fonti lette
su 110, 19 regioni e 34 province. Il portale nazionale riconosceva 172 righe di
elenco e ha recuperato un avviso valido; Trentino-Alto Adige era stato letto.
Emilia-Romagna risultava non letta; quattro uffici provinciali emiliani avevano
subito timeout. Tavily riportava zero query, senza dirne il motivo. I due uffici
siciliani di Palermo e Messina riportavano inoltre un TypeError
("unsupported operand type(s) for +: 'int' and 'NoneType'").

## Novità

### Correzione del collector e recupero regionale
- Corretto il predicato candidate_title: restituisce sempre un booleano. Il
  conteggio delle pubblicazioni ordinarie e alternative non genera più il
  TypeError dei due uffici siciliani. Conservato il fix 4.3.1 per
  "Nessun interpello disponibile".
- 13 nuove fonti curate: 10 in Emilia-Romagna (8 siti/sezioni scolastiche e
  2 bacheche InterpelloWeb riferite a scuole precise), più gli archivi di
  Frosinone, Venezia e Treviso. Non equivalgono a 13 fonti già lette dal runner:
  sono pagine identificate pubblicamente da fonti istituzionali.
- Nelle otto posizioni di rotazione curata già previste, fino a tre sono
  riservate al recupero: massimo due in Emilia-Romagna e una per una regione
  non letta recentemente. Viene favorita la diversità delle origini e
  dell'infrastruttura; per ogni regione rimasta scoperta, un primo fallback
  e, con disponibilità, un secondo su altra origine (massimo 10 totali).
  Un host già fallito nel ciclo non viene forzato. Il tempo effettivo e la
  raggiungibilità non sono garantiti.
- Un massimo di metà delle posizioni curate rimanenti privilegia fonti
  produttive, per lasciare spazio alle fonti non ancora testate o meno
  recentemente consultate. Il batch anagrafico consigliato rimane 60.
- Memoria delle regioni non lette nell'ultimo giorno nello stesso file di
  cache 4.2, compatibile con le vecchie registrazioni di stato.
- Otto ulteriori indirizzi scolastici sostitutivi da riscontro istituzionale:
  Grosseto 5, Cassano allo Ionio, Bologna 13, Cardano Pavia, Varese 3,
  Quezzi Genova, Moro Lamanna Mesoraca, Isole Eolie Lipari. Totale 12 alias
  insieme alla 4.3. Nessun dominio è costruito automaticamente, nessun CSV
  originale viene modificato.

### Archivi e AI
- Bacheche InterpelloWeb: soltanto le sezioni pubbliche, specifiche della
  scuola, indicate dall'istituto o dall'ufficio territoriale. Vengono seguiti
  esclusivamente link di documenti PDF pubblicati su quella pagina e
  riconosciuti per struttura e parametri. Massimo 10 documenti candidati
  per bacheca, con rotazione; avvisi già chiusi o scaduti sono esclusi.
  Nessun accesso ad aree personali e nessun endpoint privato.
- Le pagine che contengono solo un messaggio "JavaScript richiesto" sui
  portali noti sono segnalate separatamente: non le si interpreta come
  archivi vuoti e non si tenta di aggirare il problema.
- Recupero dei titoli accanto a pulsanti come "Leggi tutto", delle
  formulazioni alternative di ricerca docenti e ATA e delle scadenze
  esplicite del tipo "Scadenza interpello ore HH:MM del GG/MM/AAAA".
- Stesso modello locale MiniLM, stessi requisiti e cache. Aggiornati i
  riferimenti semantici per comprendere meglio supplenze di sostegno e ATA.
  Un candidato con ruolo/CDC esplicito può essere recuperato anche con
  punteggio AI basso, nel limite dei quattro candidati alternativi.
  Il documento originale deve comunque fornire evidenza dell'avviso,
  ruolo/CDC e scadenza, e superare i filtri di validità. Non si inventano
  CDC, scadenze o email. Nessuna candidatura inviata.
- Diagnosticati i candidati alternativi letti, gli scarti per evidenza,
  ruolo, scadenza e qualificazione; "alternativeAccepted" include gli
  accettati anche senza modello. "aiExtraAccepted" indica candidati
  alternativi accettati dopo valutazione semantica disponibile, non una
  prova che l'AI da sola abbia causato il recupero.

### Tavily
Restano 5 query basic per finestra riservata dal Worker, 6 finestre al giorno
(30 query/giorno, 930 in 31 giorni se la chiave è dedicata). Nessun aumento
della quota e nessun reset delle prenotazioni. Le nuove fonti entrano nel
repertorio dei domini istituzionali. Ecco cosa significa webStatus:

- missing_key: TAVILY_API_KEY assente/vuota.
- slot_already_used: il Worker ha risposto con slot null, finestra già
  prenotata; non è un errore Tavily. webNextWindowUTC indica la prossima.
- reserve_error o invalid_reservation: errore di accesso/risposta del Worker.
- search_error: tutte le query sono fallite; partial: solo alcune.
- no_results: tutte le query riuscite senza risultati.
- filtered: risultati presenti, ma nessun URL candidato dopo i filtri.
- candidates: URL candidati; non significa che siano avvisi validi.
- dry_run: nessuna chiamata Tavily in modalità di prova.

webErrorKinds espone codici HTTP/timeout/connessione o tipo d'errore,
mai chiavi o corpi delle risposte. webQueryOutcomes contiene conteggi
per query e modalità di ricerca; webPagesRead e webQualifiedRows misurano
la lettura effettiva. Un eventuale 401/403/429 richiede controllo dei
segreti o del servizio, non un aggiramento delle protezioni.

## Installazione
1. Conserva il commit 4.3.1 come backup e scarica/estrai lo ZIP.
2. Nella radice dello **stesso repository interpellogo-server**, sostituisci:
   collector.py, discovery.py, coverage42.py, semantic_ai.py.
3. Aggiungi: improvements44.py, fonti44.csv, aliases44.csv, test_44.py.
   Gli altri file inclusi sono copie compatibili della release precedente:
   non è necessario sostituirli se li hai già e non sono mancanti.
4. Mantieni **sources.csv** e **schools.csv** originali (non sono inclusi).
5. Nel workflow GitHub esistente aggiungi test_44.py al comando dei test:
   `python -m unittest -q test_collector.py test_v4.py test_41.py test_42.py test_43.py test_44.py`
   Il modello già aggiornato è Workflow/collect.yml; non creare un secondo
   workflow né sovrascrivere personalizzazioni non correlate. Mantieni
   prefisso cache collector-state42- e file .collector-state/sources42.json.
6. Actions → Run workflow. I 110 test sono definiti prima del collector; la
   raccolta può proseguire solo se tutti i test applicabili passano.
   Nessun cambiamento a SERVER_URL, INGEST_TOKEN, TAVILY_API_KEY,
   ENABLE_AI, frequenza di raccolta, Cloudflare o APK.

## Verifiche svolte e limiti
- Compilazione sintattica dei moduli, YAML, CSV e integrità ZIP.
- 77 test locali selezionati superati (63 preesistenti e 14 nuovi);
  fra questi la regressione del TypeError segnalato e i test della
  diagnostica Tavily, memoria regionale e recupero su infrastrutture diverse.
- Verificato il piano senza anagrafica: tutte le 20 regioni pianificate e
  più origini indipendenti in Emilia-Romagna.
- Qui BeautifulSoup non è installata: la suite HTML completa non è stata
  eseguita; per la selezione locale è stata usata una sentinella di import
  che fallisce se invocata, e mock nei test che simulano il DOM. In CI
  vengono installate le dipendenze reali e vengono eseguiti tutti i 110 test.
  Il nuovo parser delle bacheche pubbliche e il modello aggiornato non sono
  ancora stati testati sui siti live dal tuo runner. Non è stato eseguito
  un deploy o utilizzata la tua chiave Tavily.
- Per confrontare i risultati leggi collectorVersion='4.4', recoveryAnchors,
  recoveryRegions, regionsMissing, sourcesWithNotices, noticeRegions,
  aliasesApplied, portalDocumentLinks, portalRows, jsShellPages, webStatus,
  webErrorKinds e i contatori alternativi. Confronta più cicli e più giorni:
  non è garantito che un singolo ciclo produca più di 12 interpelli o
  che tutte e 20 le regioni siano raggiungibili ogni volta.
- Rollback: ripristina il commit 4.3.1. Nessuna migrazione di D1.

## Evidenze delle nuove fonti
Le 13 nuove fonti e gli otto alias sono nei rispettivi CSV. Alcuni riferimenti:
- IC 8 Modena: https://www.ic8modena.edu.it/interpello/
- IC 4 Modena (esempio di avviso che indica InterpelloWeb):
  https://www.ic4modena.edu.it/interpello-per-1-posto-di-sostegbo-scuola-primaria-al-30-06-27/
- Bacheca IC 4 Modena:
  https://interpelloweb.it/interpelli-supplenze/istituto/MOIC85100D/
- UST Parma (tabella pubblica, collegamento alla bacheca di IC Fidenza):
  https://pr.istruzioneer.gov.it/interpelli-docenti/
- IC 22 Bologna: https://www.ic22bo.edu.it/pagine/interpelli
- UST Frosinone: https://www.uspistruzione.fr.it/wp2/category/graduatorie/interpello-nazionale
- UST Venezia: https://venezia.istruzioneveneto.gov.it/argomenti/personale/docenti/interpelli/
- UST Treviso: https://treviso.istruzioneveneto.gov.it/archivio-news/nomine-td-docenti/
