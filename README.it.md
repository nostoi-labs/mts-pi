# MTS Pi — Apple CarPlay sul cruscotto della Ducati Multistrada V4 S

MTS Pi porta Apple CarPlay sul **cruscotto originale da 6,5"** della Ducati Multistrada V4 S: si comanda con il
joystick al manubrio, e musica, voce del navigatore e telefonate arrivano nel casco. Gira su un **Raspberry Pi 3 A+**
con una chiavetta **Carlinkit CPC200-CCPA**, che stanno nel vano portaoggetti sul serbatoio e prendono corrente dalla
presa USB che c'è lì. Sulla moto non si modifica niente e sull'iPhone non si installa niente: il Pi si collega al
cruscotto come farebbe un telefono con l'app Ducati Connect, e per l'iPhone è un'auto con CarPlay senza fili.

Questa è la guida breve: cosa serve, come si installa, come si usa. Tutto il resto (come funziona, misure, limiti
noti, impostazioni avanzate) è nella [guida completa in inglese](README.md).

![CarPlay sul cruscotto della Multistrada V4 S](docs/photos/carplay-on-the-dashboard.jpg)

*CarPlay sul cruscotto della moto, 16 Nov 2026. La prima icona della seconda riga è il tasto che riporta alla
pagina del Pi. L'immagine sopra è quella che abbiamo scelto per la nostra chiavetta: MTS Pi non ne ha una sua, e
senza immagine il tasto è un quadrato rosso con la lettera M.*

> **Stato: beta, provata in moto** dal 16 Nov 2026. Cosa è stato provato e come: [Status](README.md#status).

> **Progetto non ufficiale, a tuo rischio.** MTS Pi è un progetto amatoriale, non un prodotto. Non è collegato a
> Ducati, Apple, Bosch, Carlinkit o Raspberry Pi, né approvato o supportato da loro. Fai le impostazioni a moto
> ferma e guida guardando la strada: la guida sicura e il rispetto del codice della strada restano a te.

## Cosa serve

- **Raspberry Pi 3 Model A+**, con un piccolo dissipatore. È l'unica scheda provata.
- **Carlinkit CPC200-CCPA**, la chiavetta "CarPlay wireless per autoradio Android" (si presenta come *AutoKit*).
  **Non** gli adattatori "da cavo a wireless" come il 2air: quelli servono solo su un'auto che ha già CarPlay. Quando
  funziona, non aggiornarne il firmware.
- **Scheda microSD**: almeno 8 GB. La scelta semplice è una 32 GB **Classe 10** (meglio se A1).
- **Un cavo corto da USB-A a micro-USB**, 15–30 cm, meglio con la spina micro-USB piegata a 90°: alimenta il Pi
  dalla presa USB del vano sul serbatoio.
- **Un computer con un lettore di schede SD** (o un adattatore USB per microSD): Mac, Windows o Linux.
- Un iPhone con CarPlay.

Circa 110 € per il Pi e la chiavetta, ai prezzi di fine 2026, più la scheda (13–23 €) e il cavo. La custodia è
facoltativa; il vano sul serbatoio ventilato (quello con la ventola nel coperchio) è caldamente consigliato per
l'estate. Dettagli su ogni pezzo: [Hardware](README.md#hardware).

## Installazione

Tre passi: scrivi la scheda sul computer, accendi il Pi, abbinalo alla moto e all'iPhone. Al Pi non servono
tastiera, schermo né Wi-Fi di casa.

### 1. Scrivi la scheda con MTS Pi Installer

**MTS Pi Installer** è un piccolo programma per Mac e Windows che prepara la scheda in un colpo solo. Si scarica
dalla [pagina Releases](https://github.com/nostoi-labs/mts-pi/releases): `MTS-Pi-Installer-0.8-mac.zip` oppure
`MTS-Pi-Installer-0.8-windows.zip` (il numero cambia con le nuove versioni).

- **Mac.** Apri lo zip e lancia *MTS Pi Installer*. È firmato e autenticato da Apple, quindi si apre come qualsiasi
  altro programma. Funziona sui Mac con chip Apple (M1 o successivi); su un Mac più vecchio con processore Intel usa
  Raspberry Pi Imager come spiegato qui sotto. Quando comincia a scrivere, macOS ti chiede la password del computer in una sua finestra che si
  chiama *authopen*: è il sistema che chiede il permesso di scrivere sulla scheda.
- **Windows.** Estrai lo zip (*Estrai tutto*), apri la cartella *MTS Pi Installer* e lancia *MTS Pi Installer.exe*,
  lasciandolo insieme agli altri file della cartella. Il programma non è ancora firmato, quindi Windows prima mostra
  "Windows ha protetto il PC" con un autore sconosciuto: clicca **Ulteriori informazioni** e poi **Esegui comunque**.
  Quando comincia a scrivere, Windows chiede se consentire all'app di apportare modifiche al dispositivo: rispondi
  **Sì**, è il permesso di scrivere sulla scheda. Lo stesso programma va sui PC Intel, AMD e Arm. La versione per
  Windows è nuova ed è stata provata meno di quella per Mac.

Il programma parla italiano o inglese (i pulsanti in alto) e ha quattro passi:

1. **Versione.** Trova su GitHub l'ultima versione della scheda, la scarica e la controlla; il file scaricato resta
   per la prossima scheda. In alternativa puoi scegliere un file che hai già.
2. **Scheda.** Metti la microSD nel lettore: compare da sola. Nell'elenco ci sono solo schede di memoria e chiavette
   USB tra 8 e 300 GB, mai i dischi del computer o i dischi esterni. Tutto quello che c'è sulla scheda scelta viene
   cancellato.
3. **Impostazioni.** Tutte facoltative, e tutte si possono cambiare dopo nel file `mtspi.txt` sulla scheda:
   - **Paese**: due lettere (IT, DE, FR, GB, US). Decide quali canali Wi-Fi può usare il Pi. Consigliato.
   - **Siri** dal casco: accesa, a meno che tu non la spenga qui.
   - **Icona in CarPlay**: l'immagine e il nome (al massimo 12 caratteri) dell'icona che da CarPlay riporta alla
     pagina del Pi. Senza, è un quadrato rosso con la M e il nome MTS.
   - **Wi-Fi di casa**: nome e password. Lontano dalla moto il Pi ci si collega, così lo raggiungi dal computer. La
     password viene cancellata dalla scheda dopo il primo avvio. In moto non serve.
   - **Per i curiosi**: tenere i registri sulla scheda, e una chiave pubblica SSH per entrare da remoto come utente
     `mtspi`.
4. **Scrittura.** Un riepilogo, una casella da spuntare per confermare che la scheda verrà cancellata, e poi il
   lavoro: scaricamento, controllo, scrittura, rilettura di tutta la scheda confrontata con l'immagine,
   impostazioni. Dai dieci ai venti minuti in tutto, secondo la scheda, quasi tutti per scrivere la scheda. Alla fine la scheda viene
   espulsa e si può togliere.

### Con un Mac Intel, con Linux, o senza il programma

Scarica l'immagine della scheda `mts-pi-….img.xz` dalla
[pagina Releases](https://github.com/nostoi-labs/mts-pi/releases) e scrivila con
[Raspberry Pi Imager](https://www.raspberrypi.com/software/): dispositivo *Raspberry Pi 3*, come sistema operativo
**Use custom** (in fondo all'elenco) e il file, poi la scheda. Riconosci la scheda dalla dimensione: il disco che
scegli viene cancellato. Se il programma chiede se applicare le impostazioni di personalizzazione, rispondi **No**.
Il contatore va oltre il 100 %: è normale, aspetta che dica che la scheda si può togliere. Paese, Wi-Fi di casa e
le altre impostazioni si scrivono poi a mano nel file `mtspi.txt` sulla scheda. Le foto di ogni passo sono nella
guida inglese: [Writing the card with Raspberry Pi Imager](README.md#writing-the-card-with-raspberry-pi-imager).

### 2. Accendi il Pi

Metti la scheda nel Pi, la Carlinkit nella sua porta USB e alimenta il Pi dalla porta micro-USB: in moto dalla presa
USB del vano sul serbatoio (1 A al massimo: non collegarci nient'altro), a casa da un alimentatore da almeno 2 A. Se
il tuo vano è quello ventilato, metti il Pi con le aperture della custodia verso l'alto e lascia libere le fessure
sul fondo.

Il primo avvio dura due o tre minuti: il Pi finisce di prepararsi, si riavvia una volta da solo e torna su con la
scheda protetta dai tagli di corrente. Fino ad allora lascialo stare. Quando **MTS Pi** compare tra i dispositivi
Bluetooth dell'iPhone e ci resta, è pronto. La luce della Carlinkit resta rossa finché CarPlay non si collega.

### Abbinamenti

Tre abbinamenti, una volta sola. Il 2 e il 3 richiedono solo il Pi e l'iPhone e si fanno anche a casa; l'1 si fa
alla moto, ferma, con il Pi acceso.

**Abbina entro due minuti dall'accensione.** Finché non conosce nessun dispositivo, il Pi resta visibile per tutto il
tempo in cui è acceso. Dopo il primo abbinamento è visibile solo per i primi due minuti dall'accensione (in moto:
dal giro di chiave), mentre i dispositivi che conosce già si collegano sempre. Quindi, per abbinare più avanti un
altro telefono o un'altra moto, spegni e riaccendi il Pi (chiave off e on) e abbina entro due minuti.

1. **Moto ↔ Pi.** Sul cruscotto: Settings › **Bluetooth** › **Pairing** › **Phone** (i nomi sono quelli del
   cruscotto in inglese) e scegli **MTS Pi**. Il cruscotto mostra un codice: scegli **Accept** (il Pi accetta da
   solo dalla sua parte). Dopo qualche secondo compare "Paired". Le foto dei passaggi sono nella guida inglese,
   alla sezione [Pairing](README.md#pairing).
2. **iPhone ↔ Pi.** Sull'iPhone: Impostazioni › Bluetooth › **MTS Pi**, e conferma il codice che mostra l'iPhone
   (il Pi accetta da solo). Poi tocca la **(i)** accanto a MTS Pi e attiva **Sincronizza contatti** (lasciando
   tutti i contatti) e le **notifiche dei messaggi**: servono al menu Telefono della moto e al nome di chi chiama.
   I due interruttori compaiono qualche secondo dopo l'abbinamento; la rubrica arriva al Pi in pochi minuti.
3. **iPhone ↔ Carlinkit.** Nello stesso elenco scegli la chiavetta (il nome comincia con **AutoKit**) e accetta di
   usare CarPlay. Ci vogliono una decina di secondi, una volta sola; da lì in poi CarPlay si collega da solo, una
   decina di secondi dopo l'avvio del Pi.

Fatti i tre abbinamenti, quello che suona in CarPlay esce nel casco, e sul cruscotto si può scegliere
**Ducati Connect**.

Se l'iPhone era abbinato direttamente alla moto, **scollegalo** dal menu Bluetooth della moto (non serve cancellare
l'abbinamento): la moto tiene un telefono alla volta, e adesso quel telefono è il Pi. Finché l'iPhone resta
nell'elenco della moto, alla chiave la moto può collegarsi a lui invece che al Pi; in quel caso Ducati Connect non ha
CarPlay, e scollegare l'iPhone dal menu Bluetooth della moto lo rimette a posto.

### Due impostazioni da non sbagliare

- **Sull'iPhone**: Impostazioni › Accessibilità › Tocco › **Instradamento audio chiamate** deve essere su
  **Automatico**, come di fabbrica. Su *Auricolare Bluetooth* l'iPhone manda la voce delle chiamate al Pi invece che
  a CarPlay, e la chiamata non arriva mai nel casco.
- **Sulla moto**: il casco va abbinato alla moto come auricolare del **pilota**. Un casco abbinato solo come
  passeggero, o solo per la musica, riceve la musica ma non le chiamate.

## In moto

1. **Giri la chiave.** Il Pi parte con la moto e si collega da solo: nelle nostre prove Ducati Connect era pronto tra
   53 e 100 secondi dopo il giro di chiave.
2. **Apri Ducati Connect** sul cruscotto: compare la pagina del Pi, e CarPlay parte da solo (si può disattivare
   nelle impostazioni del Pi).
3. **Il joystick in CarPlay**: **su e giù** spostano la selezione di un passo in quella direzione; **sinistra e
   destra** passano all'elemento precedente e a quello successivo, come la manopola di un'auto (in un'app di mappe
   è così che si raggiungono i pulsanti sulla mappa, mentre su e giù spostano la mappa); la pressione al centro
   seleziona. **Tieni il joystick su per un secondo per tornare indietro** di un livello. Tenere il joystick a
   sinistra è il modo della moto per uscire da Ducati Connect.
4. **Per tornare alla pagina del Pi**: l'icona **M** tra le app di CarPlay (un quadrato rosso con il nome MTS, oppure
   l'immagine e il nome che hai scelto nel programma). La pagina del Pi mostra cosa è collegato e ha le impostazioni:
   lingua (italiano o inglese), CarPlay all'avvio, spegnere CarPlay quando esci da Ducati Connect, qualità
   dell'immagine.
5. **Siri**: tieni il joystick **giù** per circa un secondo, aspetta il suono della moto nel casco (circa tre secondi
   dopo) oppure il riquadro verde in alto a destra sullo schermo, lo stesso che vedi durante una chiamata, e parla;
   quello che dici prima si perde. Mentre Siri ascolta il cruscotto mostra una chiamata. Vale lo stesso per tutto
   ciò che usa il microfono, per esempio la dettatura di un messaggio.
6. **Le chiamate** suonano sul cruscotto con il nome di chi chiama; rispondi e chiudi dalla moto o dal casco. Anche
   le chiamate fatte da CarPlay arrivano nel casco.
7. **Esci da Ducati Connect** quando vuoi: musica e chiamate continuano, e i menu **Music** e **Phone** della moto
   mostrano il titolo del brano, play/pausa/salta, e le ultime chiamate con i nomi.

**Aggiornamenti.** Una versione nuova si installa da un file, senza riscrivere la scheda: scarica
`mts-pi-update-….tar.gz` dalla [pagina Releases](https://github.com/nostoi-labs/mts-pi/releases) e copialo così
com'è (senza scompattarlo) nell'unità `bootfs` che il computer mostra quando la scheda è nel lettore, accanto a
`mtspi.txt`; poi rimetti la scheda nel Pi e accendilo. Il Pi installa la nuova versione, si riavvia una volta e
scrive com'è andata in `mts-pi-update-result.txt` sulla stessa unità; abbinamenti e impostazioni restano. Per tornare
alla versione precedente, metti nella stessa unità un file che si chiama `mts-pi-rollback.txt` (anche vuoto) e accendi
il Pi. Quando una versione richiede una scheda nuova, l'aggiornamento lo dice: in quel caso riscrivi la scheda con il
programma e rifai gli abbinamenti.

## Se qualcosa non va

- **Il Bluetooth con la moto cade una volta, nel primo minuto o due dopo il giro di chiave.** Torna da solo, dopo
  qualche secondo o al massimo un minuto e mezzo circa. Se la musica non torna, chiave off e on.
- **In città la musica ha brevi pause.** Con tanti dispositivi Bluetooth intorno, la musica può interrompersi per un
  attimo.
- **L'iPhone non si collega da solo al Pi quando giri la chiave.** Con alcuni iPhone succede: sull'iPhone,
  Impostazioni › Bluetooth, tocca **MTS Pi**.
- **CarPlay resta su "Connecting" per più di un minuto o due**, oppure il cruscotto dice che Ducati Connect potrebbe
  avere un problema di connessione e CarPlay non torna: chiave off e on.
- **Hai spento e riacceso il casco in viaggio e torna la voce ma non la musica**: chiave off e on.
- **Ducati Connect non ha CarPlay** e l'iPhone è ancora nell'elenco Bluetooth della moto: la moto si è collegata
  all'iPhone invece che al Pi. Scollega l'iPhone dal menu Bluetooth della moto.

Tutto il resto che sappiamo, in inglese: [Known limits](README.md#known-limits).
