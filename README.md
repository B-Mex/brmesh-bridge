# BRMesh Bridge

BRMesh-Lampen in Home Assistant — **ohne Hersteller-Cloud, ohne Handy, ohne
zweiten Rechner in der Kette.**

Diese billigen Lampen (BRMesh, BRLight und Verwandte, alle nach dem
Broadlink-Fastcon-Verfahren) lassen sich sonst nur mit der Hersteller-App
schalten. Sie sprechen weder WLAN noch Zigbee, sondern reine
**Bluetooth-Rundrufe** — die kann Home Assistant nicht senden.

Diese Integration nimmt dafür einen **Raspberry Pi Pico W** (rund 7 €). Er
hängt an einem beliebigen USB-Netzteil, ist über WLAN erreichbar und funkt
selbst. Home Assistant spricht ihn direkt an:

```
Home Assistant  ──HTTP──▶  Pico W  ──Bluetooth──▶  Lampen
```

**Kein weiterer Rechner ist beteiligt.** Wer außer Home Assistant noch
etwas hat, das schalten soll (Sprachassistent, Skript, zweite Wohnung),
spricht dieselbe Brücke an — alle gleichrangig, keiner von einem anderen
abhängig.

---

## Was es kann

| | |
|---|---|
| Ein/Aus, Dimmen | ja, stufenlos |
| Farbe | ja, volles Farbrad |
| Weiß | ja, über den **eigenen Weißkanal** der Lampe (nicht aus RGB gemischt) |
| Effekt „Disko" | ja — die Lampe führt ihn danach selbst weiter |
| Räume/Gruppen | ja, eine Entität je Raum |
| Zustand | Was zuletzt gesendet wurde, auch von anderen Absendern |
| Räume anlernen | ja, aus Home Assistant heraus — ohne Kabel und ohne Rechner |
| Disko-Tempo | ein Regler für alle Räume (`number.brmesh_bridge_disko_tempo`) |

**Was nicht geht:** Die Lampen sind reine Empfänger und melden nichts
zurück. Wer sie mit der Hersteller-App umstellt, sieht das in Home
Assistant nicht. Das ist die Grenze des Verfahrens, kein Fehler.

---

## Was du brauchst

* Einen **Raspberry Pi Pico W** (oder Pico 2 W) mit MicroPython **1.20 oder
  neuer** — ältere Fassungen haben kein Bluetooth.
* Ein USB-Datenkabel (viele Kabel übertragen nur Strom — die häufigste
  Stolperfalle).
* Deine Lampen, eingerichtet in der Hersteller-App, und dein Handy.
* Ein 2,4-GHz-WLAN (der Pico kann kein 5 GHz).

---

## Einrichten

### 1. Den Pico vorbereiten

```bash
git clone https://github.com/B-Mex/brmesh-bridge
cd brmesh-bridge
pip install pyserial mpremote
python3 tools/einrichten.py
```

Der Assistent führt durch alles und fragt unterwegs nur nach dem, was er
nicht selbst herausfinden kann:

1. **Werkzeuge und Pico prüfen** — auch, ob Bluetooth an Bord ist.
2. **WLAN-Zugang** (bleibt auf deinem Rechner und dem Pico).
3. **Mesh-Schlüssel deiner Lampen.** Der steht in keiner App sichtbar. Die
   üblichen Anleitungen verlangen ein Android-Gerät mit `adb logcat` — hier
   hört der Pico stattdessen mit, während du in der App eine Lampe
   schaltest, und rechnet den Schlüssel aus dem Funkspruch zurück. Zur
   Sicherheit wird das Paket damit neu gebaut und Byte für Byte verglichen:
   Was hier herauskommt, ist bewiesen und nicht geraten.
4. **Räume anlernen.** Die Raumnummer steht ebenfalls im Funkspruch — du
   drückst in der App, tippst den Namen ein, fertig. Die Lampe muss dabei
   nicht sichtbar sein.
5. **Aufspielen und prüfen**, inklusive Abnahme von außen.

Am Ende stehen Adresse, Port und Token da — die drei Angaben für Home
Assistant.

> **Läuft auf deinem Rechner ein Ollama?** Dann bietet der Assistent an,
> Fehlermeldungen in ruhigem Deutsch zu erklären. Rein freiwillig, nur
> `localhost`, und ohne Ollama läuft alles genauso.

### 2. Die Integration installieren

**Über HACS** (empfohlen): HACS → Integrationen → ⋮ → *Benutzerdefiniertes
Repository* → diese Adresse eintragen, Kategorie *Integration* → installieren
→ Home Assistant neu starten.

**Von Hand:** Ordner `custom_components/brmesh_bridge` nach
`/config/custom_components/` kopieren, Home Assistant neu starten.

### 3. Hinzufügen

*Einstellungen → Geräte & Dienste → Integration hinzufügen → „BRMesh
Bridge"*, dann Adresse, Port und Token eintragen. Für jeden angelernten Raum
erscheint ein Licht.

Die Eingabe wird sofort geprüft: erst, ob überhaupt eine Brücke antwortet,
dann das Token — Letzteres über `/pruef`, das ein Paket baut und wieder
wegwirft. Ein falsches Token fällt also auf, **ohne dass im Haus Licht
angeht**.

---

## Ein Dashboard, das sich sehen lässt

Home Assistant zeigt neue Lampen zunächst als schlichte Kacheln. Die
Integration bringt deshalb schon von sich aus **sprechende Namen und
passende Symbole** mit (Sofa fürs Wohnzimmer, Herd für die Küche, Teddy
fürs Kinderzimmer) — auch mit Umlauten, obwohl die Räume auf der Brücke
klein und ohne Umlaut heißen müssen.

Wer mehr will, findet in [`beispiele/dashboard.yaml`](beispiele/dashboard.yaml)
ein fertiges Layout zum Einsetzen: eine Lichtkarte je Raum mit
Helligkeitsring, eine Reihe Schnellknöpfe (*Alle Warm, Alle Rot, Alle
Grün, Alle Blau, Alle aus*) und einen Diskoknopf je Raum plus einen für
alle zusammen.

Einsetzen: *Dashboard bearbeiten → ⋮ → Rohkonfiguration bearbeiten* und
den Abschnitt unter `sections:` einfügen. Die Entitätsnamen hängen an
deinen eigenen Raumnamen — welche es gibt, zeigt *Entwicklerwerkzeuge →
Zustände* mit dem Filter `brmesh`.

Der Diskomodus läuft dort als **Effekt der Lampe**, nicht als Skript: Die
Lampe führt ihn selbst weiter, bis ein normaler Befehl kommt.

---

## Später einen Raum dazulernen — ohne Rechner

Wer in der Hersteller-App eine neue Gruppe anlegt, muss sie der Brücke
beibringen. Dafür braucht es **kein USB-Kabel und keinen Rechner** — es geht
direkt aus Home Assistant, unter *Entwicklerwerkzeuge → Aktionen*:

1. **`BRMesh Bridge: Räume finden (lauschen)`** ausführen und **währenddessen
   in der App den gewünschten Raum schalten.** Die Lampen funken nur, während
   die App tatsächlich sendet — deshalb muss das gleichzeitig passieren.
   Die Antwort nennt die gehörten Raumnummern und sagt dazu, welche schon
   einen Namen haben.
2. **`BRMesh Bridge: Raum anlernen`** mit Nummer und Wunschnamen (klein, ohne
   Umlaute, z. B. `waschkueche`). Die Integration lädt sich selbst neu, und
   der Raum ist als Lampe da — mit passendem Anzeigenamen und Symbol.

`Raum vergessen` macht es rückgängig.

**Wichtig: Es werden Räume angelernt, keine einzelnen Lampen.** Wer in der
App eine einzelne Lampe antippt statt einer Gruppe, sieht sie in der Antwort
unter `einzelne_lampen` — mit dem Hinweis, dass sie erst in der
Hersteller-App **einem Raum zugeordnet** werden muss, bevor sie sich
einbinden lässt. Das ist keine Einschränkung dieser Integration, sondern
liegt am Protokoll: Ein Befehl an eine einzelne Lampe trägt gar keine
Raumnummer, an der man sie wiedererkennen könnte.

Die Antwort nennt außerdem `davon_gedeutet` neben `gehoerte_pakete`. Sind
Pakete zu hören, aber keines lässt sich deuten, gehören die Lampen zu einem
anderen Mesh-Schlüssel — dann meldet der Dienst den gehörten Schlüssel mit.

> Meldet der Dienst `mesh_key_passt_nicht`, hört die Brücke Lampen, die zu
> einem anderen Schlüssel gehören — sie liefert den gehörten Schlüssel gleich
> mit. Das ist der bequemste Weg, eine Brücke nachträglich auf andere Lampen
> umzustellen.

---

## Zwei Empfehlungen

* **Dem Pico im Router eine feste IP geben.** Sonst wandert die Adresse beim
  nächsten Neustart, und Home Assistant sucht ins Leere.
* **Den Pico dort platzieren, wo er die Lampen gut erreicht.** Er braucht
  nur Strom — je zentraler, desto zuverlässiger der Funk.

---

## Sicherheit

* Die Brücke nimmt **nur benannte Räume und Befehle** an. Rohe Funkpakete
  kann man ihr nicht unterschieben.
* Jeder schaltende Zugriff braucht das **Token**. Ohne Token gibt es nur
  Auskunft (Version, Räume, letzter Befehl).
* Der Mesh-Schlüssel liegt auf dem Pico, nicht in Home Assistant.
* Die Brücke spricht **nur im lokalen Netz**. Sie ins Internet zu stellen
  ist nicht vorgesehen und keine gute Idee.

---

## Prüfen

```bash
python3 tests/test_alles.py
```

Läuft ohne Hardware. Zusätzlich prüfbar, ob der Pico wirklich dieselben
Bytes rechnet wie dein Rechner — das ist der eigentliche Beweis, dass
Firmware und Prüfungen zusammenpassen:

```bash
python3 tests/test_bruecke.py     # braucht bruecke_zugang.json
```

---

## Der Mesh-Schlüssel — was er ist und wie man ihn bekommt

Deine Lampen sprechen verschlüsselt. Der Schlüssel sind vier Bytes, die
beim Einrichten in der Hersteller-App vergeben wurden; sichtbar ist er
dort nirgends. Die verbreiteten Anleitungen holen ihn mit einem
Android-Gerät über `adb logcat` — mit einem iPhone geht das gar nicht.

**Hier braucht es das nicht.** Der Schlüssel steht in jedem gefunkten
Paket im Klartext:

> Die Nutzlast wird mit Nullen auf zwölf Byte aufgefüllt, und diese
> Füllbytes werden mit dem Schlüssel XOR-verknüpft. `0 XOR k` ergibt `k`
> — also stehen dort die Schlüsselbytes selbst.

Der Einrichtungs-Assistent (`tools/einrichten.py`) macht genau das: Er
lässt den Pico zuhören, während du in der App eine Lampe schaltest, liest
den Schlüssel aus und **prüft ihn nach**, indem er das Paket damit neu
baut und Byte für Byte vergleicht. Was dabei herauskommt, ist bewiesen
und nicht geraten.

**Was der Schlüssel wert ist:** Er gilt nur für deine Lampen und nur in
Bluetooth-Reichweite — im Haus oder davor. Wer ihn hat, kann dort Licht
schalten. Kein Zugang zum Netz, zu Konten oder anderen Geräten. Trotzdem
gehört er niemandem sonst, deshalb:

**Er wandert nie ins Repo.** Er liegt in `pico/bruecke_konfig.json` und
auf dem Pico selbst — beides steht in `.gitignore` bzw. gar nicht unter
Versionskontrolle. Ein `git pull` fasst diese Dateien nicht an; dein
Schlüssel überlebt jedes Update. Nur bei einem frischen Klon richtest du
einmal neu ein (oder kopierst die beiden Dateien mit).

## Wie es funktioniert

Wen es interessiert, warum diese Lampen so eigen sind — die Punkte, an denen
alle Nachbauten scheitern:

* **Die Farbreihenfolge im Paket ist Blau, Rot, Grün.** Nicht RGB. Wer RGB
  annimmt, schickt Grün und wundert sich.
* **Helligkeit läuft 0–127**, weil das oberste Bit des ersten Bytes das
  Ein-Bit ist. Ein Helligkeitsbyte *mit* Ein-Bit liest die Lampe als
  schlichtes „an" und wirft den Wert weg.
* **Weiß kommt nicht aus RGB.** Die Lampe hat einen eigenen Kanal für warmes
  und kaltes Weiß, beide 0–127. Werte darüber verwirft sie stillschweigend,
  statt sie zu kappen.
* **Dieselbe Sequenznummer wirkt kein zweites Mal** (Wiederholungsschutz).
  Deshalb zählt die Brücke zentral hoch — auch wenn mehrere Absender
  durcheinander schalten.
* **Räume werden über die Nutzlast unterschieden, nicht über die Adresse.**
  Alle Raumbefehle gehen an Mesh-Gruppe 42; der Raum steht hinter dem
  Kopfbyte `0xA8`. Beim Effekt ist es genau umgekehrt — da *ist* der Raum die
  Adresse.
* **Die CRC ist CRC-16/X-25** über Adresse und Körper, Adresse vorwärts. Die
  verbreiteten Vorlagen rechnen sie anders und treffen damit kein echtes
  Paket. (Kurioserweise prüft die Lampe die CRC gar nicht — richtig ist es
  trotzdem, sonst lässt sich der Schlüssel nicht zurückrechnen.)

---

## Dank

Das Protokoll ist nicht selbst erforscht, sondern zwei Bastler-Umsetzungen
nachempfunden. Der Code hier ist neu geschrieben; die Algorithmen mussten
funktional gleich bleiben, sonst gehorchen die Lampen nicht:

* [ArcadeMachinist/brMeshMQTT](https://github.com/ArcadeMachinist/brMeshMQTT)
  (ohne Lizenzdatei — deshalb wurde von dort nichts übernommen, nur das
  Verfahren nachvollzogen)
* [dennispg/esphome-fastcon](https://github.com/dennispg/esphome-fastcon) (MIT)

## Lizenz

MIT — siehe [LICENSE](LICENSE).

Der Code ist eigenständig geschrieben. Übereinstimmen mussten allein die
Algorithmen (Paketaufbau, CRC-16/X-25, Schlüsselableitung) — sonst
gehorchen die Lampen nicht. Verfahren als solche sind nicht
urheberrechtlich geschützt, die konkrete Ausformulierung schon; von den
oben genannten Projekten wurde daher kein Quelltext übernommen.
