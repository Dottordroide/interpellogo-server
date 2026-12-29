# InterpelloGO — aggiornamento collector 4.2 Nazionale
**29 dicembre 2026 · Dottordroide**

## Cosa cambia rispetto al 4.1
Il log precedente riportava 94 fonti programmate, 46 lette, 48 fallite, 12 avvisi pubblicati, 17 regioni pianificate e 13 regioni con fonti lette nel riepilogo strutturato. La 4.2 uniforma i nomi regionali nella pianificazione, nel conteggio e nelle liste.

- **Copertura nazionale:** piano predisposto per tutte le 20 regioni, anche quando `schools.csv` non contiene siti validi in una regione. 27 nuove fonti curate, fra uffici territoriali e siti scolastici, soprattutto nelle aree che mancavano; mantenimento delle fonti precedenti. Una fonte per regione, altre 8 fonti curate a rotazione, fino a 60 scuole da anagrafica, un ulteriore tentativo per regione non letta (massimo 10 nel ciclo, su host alternativo).
- **Memoria fonti:** priorità agli URL non ancora tentati e a quelli tentati meno recentemente; rinvio temporaneo dei siti irraggiungibili (DNS, TLS, 403, robots.txt, 404, timeout, 429). I fallimenti non sono cancellati definitivamente, ma rinviati con backoff. Ritiro di vecchi domini .gov.it solo quando un corrispondente .edu.it è già nell'anagrafica. URL malformati esclusi.
- **Redirect:** HTTPS pubblico per ogni passaggio, massimo 4 redirect, controllo robots per ogni percorso incluso quello di destinazione. Consentiti alias www/non-www e migrazioni omonime .gov.it → .edu.it; due alias istituzionali FVG espliciti. Gli altri trasferimenti di dominio restano da verificare manualmente. Le canonicalizzazioni riuscite vengono ricordate fino a una settimana; nessuna disattivazione TLS e nessun aggiramento di robots.txt. I vecchi link HTTP vengono provati in HTTPS, mai in chiaro.
- **Tavily:** sei finestre UTC quotidiane già gestite da /reserve del Worker, cinque query per finestra riuscita = massimo teorico 30 query al giorno, 930 al mese di 31 giorni, se questo è l'unico collector che usa la chiave. Venti ricerche regionali, cinque provinciali a rotazione e cinque per tipo di supplenza; risultati recenti (finestra mese), equilibrio fra query e priorità semantica opzionale. I risultati non sono avvisi finché non viene letto il testo ufficiale.
- **Uffici:** ricerca da sezioni territoriali, anche quando un archivio usa solo il codice CDC nel link. Lettura di documenti istituzionali e link ufficiali scolastici. Il codice meccanografico nel testo, se univoco, può correggere l'attribuzione territoriale del ripubblicatore; in caso di incertezza non viene assegnata una zona non comprovata.
- **Candidatura:** l'indirizzo deve essere associato a una direttiva esplicita di invio. Segreteria/PEC d'ufficio e recapiti informativi restano separati; un canale ambiguo rimane unknown. Form, PEC, email, allegati richiesti e oggetto esplicito mantengono lo schema già utilizzato dal Worker 4.1. I link a documenti da compilare non vengono scambiati per form online. Nessun invio automatizzato viene effettuato dal collector.
- **Audit:** conservati i campi già esposti dal Worker. Nuovi campi: `collectorVersion=4.2`, `regionsPlannedNames`, `regionsReadNames`, `regionsMissing`, `sourcesByRegion`, `fallbackAttempts`, `registryRows`, `registryValid`, `legacyRetired`, `schoolBatch`, `curatedSources`, `stateSources`, `stateCooldown`, `stateSuccess7d`, `canonicalConfirmed`. Le statistiche contano fonti lette, non avvisi reali in ogni regione.

## Come installare su GitHub
1. Apri **lo stesso repository del collector 4.1**, non quello Android. Conserva una copia o un commit dei file attuali.
2. Carica nella **radice** del repository i seguenti file, sostituendo quelli omonimi:
   - `collector.py`, `discovery.py`, `candidature.py`, `territori41.py`
   - `coverage42.py`, `net42.py`, `fonti42.csv`, `uffici41.csv`, `sources_reference.csv`
   - `test_41.py`, `test_42.py`
3. Mantieni i tuoi `sources.csv`, `schools.csv`, `semantic_ai.py`, `requirements.txt`, `requirements-ai.txt`, `test_collector.py`, `test_v4.py`. Ho incluso anche copie compatibili dei file Python/dei requisiti originali 4.0, utili se mancanti; non sovrascrivere eventuali tue personalizzazioni. `sources_reference.csv` è il piano originale di riserva, utilizzato soltanto se manca o è vuoto `sources.csv`. Il CSV delle 12.455 scuole non è contenuto nel pacchetto: quello già in repository resta invariato.
4. Aggiorna il workflow esistente in `.github/workflows/collect.yml`: il file `Workflow/collect.yml` è un modello basato sul workflow originale, con test e cache aggiunti. Se hai modificato il workflow dopo il 4.0, **unisci le modifiche** anziché sostituirlo ciecamente. Mantieni il nome del workflow esistente: non creare un secondo workflow di raccolta.
5. Le variabili e i segreti già configurati restano: `SERVER_URL`, `INGEST_TOKEN`, `TAVILY_API_KEY`, `ENABLE_AI`, `ENABLE_ONLINE_AI`, `ENABLE_OCR`, `BATCH_SIZE`, `CRAWLER_CONTACT`. Impostazione consigliata iniziale: BATCH_SIZE=60 (già usata nel tuo log). La frequenza rimane ogni 30 minuti. Il limite computazionale dipende dal tuo piano GitHub; non è promessa l'assenza di costi.
6. In Actions scegli il workflow di raccolta → **Run workflow**. I test devono superare il passaggio prima che il collector invii righe reali. Non è richiesta una nuova configurazione del database, né una nuova build APK: il payload `qualityVersion=2` e l'API /ingest, /complete, /sources, /reserve, /rank restano compatibili con il Worker 4.1.

## Persistenza fra i cicli
Il collector salva `.collector-state/sources42.json` in locale. Per conservare la memoria tra runner effimeri GitHub, usa i passaggi `actions/cache/restore@v4` e `actions/cache/save@v4` del workflow di esempio: ripristino prima di collector.py, salvataggio dopo l'esecuzione. Non aggiungere il file di stato a Git; contiene solo URL pubblici, esiti e date tecniche, non credenziali. Le cache possono essere espulse, in tal caso la raccolta riparte senza storico. Il dry-run non scrive nella memoria né invia all'archivio.

## Controllo dopo il deploy
Nel log verifica:
- `collectorVersion: '4.2'`
- `regionsPlanned: 20` con fonti inizialmente disponibili; `regionsRead` e `regionsMissing` sono il risultato effettivo
- `fallbackAttempts`: tentativi supplementari effettuati
- `stateCooldown`, `stateSuccess7d`, `canonicalConfirmed`
- `officesRead` e `provincesRead`, `forms`, `formLinks`, `contacts`, `officeContacts`.

Confronta 3–5 esecuzioni e la copertura su più giorni; non aspettarti 20 regioni lette in ogni ciclo. Con 60 controlli da anagrafica e 48 cicli nominali al giorno si hanno al massimo 2.880 tentativi da anagrafica/giorno, non 2.880 URL distinti garantiti. La memoria privilegia quelli mai controllati, e la copertura effettiva dipende da accessibilità, durata dei cicli, cache e limiti dei servizi. Nessun aumento della frequenza, richieste Tavily contingentate, quattro gruppi di host in parallelo.

## Verifiche svolte
- 50 test unitari selezionati eseguiti con esito positivo (pianificazione, fallback, sicurezza redirect con simulazioni, persistenza, estrazione contatti, budget query, regressioni non HTML).
- Compilazione sintattica Python di tutti i moduli e validazione YAML del workflow riuscite.
- Limite: l'ambiente di preparazione non disponeva di BeautifulSoup4 e non ha potuto installarla dalla rete. I test HTML completi, il funzionamento live su scuole/UST/Tavily, l'ingestione nel tuo Worker e la durata reale della raccolta non sono ancora verificati. In GitHub il workflow eseguirà l'intera suite con le dipendenze installate. Nessun deploy è stato eseguito.

## Alcune delle nuove fonti di partenza
La lista completa è in fonti42.csv: si tratta di pagine pubbliche identificate da risultati indicizzati o dal log precedente; accessibilità al collector non garantita.
- [UST Cosenza](https://www.istruzione.calabria.it/cosenza/category/interdoc/)
- [UST Reggio Calabria](https://www.istruzioneatprc.it/interpelli/)
- [UST Ancona](https://www.istruzione-ancona.it/category/docenti/interpelli/)
- [ATP Isernia](https://atpisernia.it/category/procedure/interpelli)
- [USR Umbria](https://istruzione.umbria.it/interpelli/)
- [UST Potenza](https://www.istruzionepotenza.it/nuovo-interpelli-nazionali-docenti/)
- [Liceo Stellini Udine](https://stelliniudine.edu.it/servizio/interpelli-per-incarichi-e-supplenze-a-s-2026-27/)
- [Liceo Regina Maria Adelaide Aosta](https://www.rmadelaide.edu.it/pagine/reclutamento-docenti---interpelli)
- [UST Matera](https://www.istruzionematera.it/2026/?catid=168)
- [IIS Teramo](https://www.iisteramo.edu.it/servizi?id=439&source=servizi-personale)

## Ripristino
In caso di errore, torna al commit 4.1: nessuna migrazione di D1 e nessun cambiamento alle API. Il pacchetto è una patch del collector, non una nuova app Android.
