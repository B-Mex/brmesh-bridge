# Vor dem Veröffentlichen auf GitHub

Kurze Liste, damit nichts Peinliches oder Privates mitgeht.

## 0. Mesh-Schlüssel — erledigt (24.08.2026)

Entschieden und umgesetzt: **Es geht kein echter Schlüssel mit.**

Nachtrag 24.08.2026: Die Bereinigung betraf zunächst nur die Dateien —
in der **Git-Historie** standen die echten Mitschnitte noch in sechs
Commits. Die Historie wurde deshalb zu einem einzigen Stand
zusammengefasst (`git checkout --orphan` + `gc --prune=now`); der Baum-Hash
blieb dabei identisch, es hat sich also kein Byte am Inhalt geändert. Die
alte Historie liegt gesichert in
`~/M1_Sicherungen/brmesh-bridge_git_vor_historienbereinigung_2026-08-24`
(enthält den Schlüssel — **niemals pushen**). Die zwei echten Mitschnitte
wurden vorher nach `pico/mitschnitte.json` gerettet und vom Selbsttest
bitgenau bestätigt.

**Merke für die Zukunft:** Ein Geheimnis aus den Dateien zu löschen
reicht nicht — es bleibt in der Historie. Gegenprobe:

```bash
git grep -n "<geheimnis>" $(git rev-list --all)
```

Echte Funkmitschnitte sind der wertvollste Test des Projekts — aber ein
mitgeschnittenes Paket enthält den Mesh-Schlüssel im Klartext. Deshalb
liegen sie nicht mehr im Code, sondern in `pico/mitschnitte.json`, die in
`.gitignore` steht. Fehlt die Datei, meldet der Selbsttest eine **LÜCKE**
und sagt, wie man sich eigene anlegt (`tools/anker_erzeugen.py`) — er
behauptet nicht, geprüft zu haben.

Alle Testschlüssel im Repo sind frei erfunden (`13579bdf`, `aabbccdd`,
`b2fd16aa`, `11223344`).

Gegenprobe vor jedem Veröffentlichen:

```bash
grep -rn "$(python3 -c "import json;print(json.load(open('pico/mitschnitte.json'))['mitschnitte'][0]['mesh_key'])" 2>/dev/null || echo KEIN_SCHLUESSEL)" . --include="*.py" --include="*.md" --include="*.json" | grep -v mitschnitte.json
```

Gibt das etwas aus (außer der ignorierten Datei selbst), **nicht
veröffentlichen**.

## 1. Platzhalter ersetzen — erledigt (24.08.2026)

Eingetragen ist `B-Mex`. Der Platzhalter `DEIN-GITHUB-NAME` stand an
diesen Stellen (nur noch hier in der Checkliste erwähnt):

- `custom_components/brmesh_bridge/manifest.json` (`codeowners`,
  `documentation`, `issue_tracker`)
- `README.md` (Klon-Adresse)

```bash
grep -rn "DEIN-GITHUB-NAME" .
```

## 2. Prüfen, dass keine Geheimnisse mitgehen

Diese Dateien stehen in `.gitignore` und dürfen **nie** ins Repo:

- `pico/bruecke_konfig.json` — enthält WLAN-Passwort, Token und Mesh-Schlüssel
- `bruecke_zugang.json` — enthält Adresse und Token

```bash
git status --porcelain            # keine der beiden Dateien darf auftauchen
grep -rn "wlan_passwort" --include="*.json" . | grep -v vorlage
```

Auch der **Mesh-Schlüssel** ist privat: Er gehört zu deinen Lampen. In der
Vorlage steht bewusst ein Platzhalter.

## 3. Prüfungen laufen lassen

```bash
python3 tests/test_alles.py
```

Muss grün sein. Der Abgleich meldet eine LÜCKE, wenn kein Herkunftsordner
gesetzt ist — das ist für ein veröffentlichtes Repo in Ordnung.

## 4. HACS-Tauglichkeit

- `hacs.json` liegt im Wurzelverzeichnis ✓
- `custom_components/brmesh_bridge/manifest.json` hat `version` ✓
- Repo braucht eine **Beschreibung** und ein **Thema** (Topic) auf GitHub,
  sonst lehnt die HACS-Prüfung ab.
- Für die offizielle HACS-Liste zusätzlich: ein Release mit Versionsnummer
  (Tag), z. B. `v1.0.0`.

## 5. Erst privat testen

Vor dem Öffentlichmachen einmal als **privates** Repo anlegen und über HACS
als benutzerdefiniertes Repository installieren. Erst wenn das durchläuft,
öffentlich schalten.
