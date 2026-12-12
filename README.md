<p align="center"><img src="custom_components/extended_shuttercontrol/brand/logo@2x.png" alt="Extended ShutterControl" height="96"></p>

# Extended ShutterControl

Zentrale Rollladensteuerung für Abend und Morgen als Home Assistant Integration.
Herausgeber: **DS16Labs**. Version **1.5.1**. Benötigt Home Assistant 2025.3 oder neuer
(das Integrations-Icon erscheint ab 2026.3).

## Installation

### Über den Marketplace (Home Assistant 2026.11 oder neuer)
1. Einstellungen, Marketplace, oben rechts "Add from link".
2. `https://github.com/DS16Labs/ha-extended-shuttercontrol` eintragen, Typ Integration.
3. "Install" wählen. Die Einrichtung startet direkt.

Nach einem **Update** zeigt Home Assistant unter Einstellungen, Reparaturen „Neustart erforderlich“. Erst nach dem
Neustart arbeitet die neue Version mit ihren Texten. Siehe auch [Alte oder englische Texte nach einem Update](#alte-oder-englische-texte-nach-einem-update).

### Manuell
1. Den Ordner `custom_components/extended_shuttercontrol` nach `/config/custom_components/` kopieren.
   Der Ordner muss entpackt dort liegen, eine ZIP-Datei wird nicht gelesen.
2. Home Assistant neu starten.
3. Einstellungen, Geräte & Dienste, Integration hinzufügen, "Extended ShutterControl".

## Konzept

Beim Hinzufügen wählst du zwischen zwei Eintragsarten:

| Eintragsart | Zweck |
| --- | --- |
| Rollladengruppe | Ein Eintrag pro Fenster oder Raum: Rollläden, Fensterkontakte und alle Regeln |
| Zentrale Steuerung | Einmalig: Automatik, Urlaubsmodus und Pause für alle Gruppen, Buttons „Alle schließen“ und „Alle öffnen“ |

**Rollladengruppe.** Im ersten Schritt wählst du Name, Rollläden und Fensterkontakte (einzelne Sensoren oder
eine Kontakt-Gruppe). Alle drei Angaben sind Pflicht. Jeder Rollladen gehört zu genau einer Gruppe, sonst würden
zwei Gruppen denselben Rollladen gegeneinander steuern. Mit „Einstellungen übernehmen von“ kopierst du alle
Regeln einer bestehenden Gruppe, außer Name, Rollläden, Fensterkontakten und Positionen je Rollladen. Auf den
folgenden Seiten passt du sie bei Bedarf an.

Die Seiten „Abend: Schließen“, „Morgens: Öffnen“ und „Positionen und Fenster“ sind in Abschnitte gegliedert,
z. B. „Auslöser: Uhrzeit“, „Auslöser: Zeitplan und Helfer“, „Auslöser: Sonne“, „Auslöser: Helligkeit“ und
„Zeitgrenzen“.

Jede Eingabe wird beim Absenden geprüft. Fehler nennen, was zu tun ist. Fehler in Feldern eines Abschnitts
erscheinen gesammelt oben im Formular, jeweils mit Abschnitt und Feld, z. B. „Auslöser: Helligkeit ›
Helligkeitssensor: …“. Ein ausgefülltes Feld, das in der gewählten Kombination nichts bewirken würde, wird
ebenfalls gemeldet.

Ab Schritt 2 gibt es unten den Schalter "Zurück zum vorherigen Schritt": aktivieren und absenden. Die Eingaben
der aktuellen Seite bleiben erhalten. Später änderst du die Einstellungen abschnittsweise über das Zahnrad
der Integration.

## Funktionen

### Abend: Schließen
Auslöser (kombinierbar): fester Zeitpunkt, Zeit-Helfer (`input_datetime`, nur Uhrzeit), Zeitplan,
Nachtmodus-Helfer, Sonnenuntergang mit Versatz, Sonnenhöhe, Helligkeit. Dazu "Frühestens" und "Spätestens".
Sonne, Sonnenhöhe und Helligkeit lösen höchstens einmal pro 12 Stunden aus. Zeitpunkte, Zeitplan und Helfer
lösen immer aus.

### Morgens: Öffnen (optional)
Fester Zeitpunkt, Zeit-Helfer, Ende eines Zeitplans, Ausschalten des Nachtmodus-Helfers, Sonnenaufgang mit
Versatz und "Frühestens". Option "Nur öffnen, wenn geschlossen" lässt von Hand geöffnete Rollläden in Ruhe.

### Arbeitstage, Wochenenden und Feiertage
Mit einem Sensor der Home-Assistant-Integration [Workday](https://www.home-assistant.io/integrations/workday/)
gelten an freien Tagen eigene Zeiten. Wochenenden und Feiertage werden gleich behandelt.

1. Workday einrichten: Einstellungen, Geräte & Dienste, Integration hinzufügen, "Workday". Land und Bundesland
   wählen, Arbeitstage Montag bis Freitag. Eigene freie Tage wie Urlaub lassen sich dort ergänzen.
2. In Extended ShutterControl unter "Abend: Schließen" den Arbeitstag-Sensor wählen.
3. Die Felder "vor freien Tagen" (Abend) und "an freien Tagen" (Morgen) ausfüllen.

| | Arbeitstag | Freier Tag |
| --- | --- | --- |
| Abend | feste Uhrzeit, Zeit-Helfer, Frühestens, Spätestens | eigene Werte am Abend **vor** einem freien Tag, also z. B. freitags, samstags und vor Feiertagen |
| Morgen | feste Uhrzeit, Zeit-Helfer, Frühestens | eigene Werte **am** freien Tag selbst |

- Ein leeres Frei-Feld bedeutet: An freien Tagen wird dieser Auslöser nicht verwendet.
- Sonnenuntergang, Sonnenhöhe, Helligkeit, Sonnenaufgang, Zeitpläne und der Nachtmodus-Helfer gelten an allen
  Tagen. "Frühestens" und "Spätestens" begrenzen sie je nach Tagesart.
- Gibt der Sensor keine Auskunft, gilt die Arbeitstag-Zeit und das Protokoll enthält eine Warnung.
- Die Sensoren "Nächstes Schließen" und "Nächstes Öffnen" zeigen im Attribut "Tagesart", welche Zeiten gelten.

### Positionen und Fenster
- Positionen für geschlossen, Lüftung und geöffnet sind einstellbar (0 % = zu, 100 % = offen).
- Positionen je Rollladen: Über das Zahnrad, „Positionen je Rollladen“, bekommt ein einzelner Rollladen eigene
  Werte. Leere Felder übernehmen den Wert der Gruppe, alle Felder leeren entfernt die Abweichung.
- Fenster gekippt: Lüftungsposition. Fenster offen: nachts Lüftungsposition, tagsüber ganz auf.
  Für einfache Kontakte (nur offen/zu) gibt es die Option "Offenes Fenster wie gekippt behandeln".
- Nach dem Schließen des Fensters fährt der Rollladen zurück, optional nur innerhalb einer Zeitspanne.
  Von Hand verstellte Rollläden bleiben unberührt.
- Mückenmodus: Wird nach Sonnenuntergang ein Fenster geöffnet, gehen die Lichter im selben Bereich aus.
  Ausnahmen sind wählbar.
- Fenster-offen-Meldung aufs Handy (Companion App) mit Button "Rollladen schließen". Die Meldung verschwindet
  beim Schließen des Fensters. Der Button schließt sofort wie ein Wandtaster.

### Aussperrsicherung
Schalter "Aussperrsicherung", standardmäßig an. Die Wartezeit stellst du unter "Positionen und Fenster" ein.
- Ist ein Fenster oder eine Tür beim Schließen ganz offen, bleiben die Rollläden oben. Sobald es zu ist,
  warten sie die eingestellte Zeit (Standard 10 Sekunden) und schließen dann. Wird es in der Wartezeit wieder
  geöffnet, beginnt das Warten von vorn. Der Status zeigt "Wartet auf Fenster".
- Gekippt fährt auf die Lüftungsposition.
- Gilt für den Abendlauf, den Button "Jetzt schließen" und das Zurückfahren nach dem Lüften.
  Nicht für den Sturmschutz und nicht für den Button in der Fenster-offen-Meldung.
- Alle Kontakte eines Eintrags wirken auf alle seine Rollläden. Soll eine Balkontür nur ihren eigenen
  Rollladen sperren, lege für sie einen eigenen Eintrag an.
- Ausschalten während des Wartens löst keine sofortige Fahrt aus. Die Rollläden schließen dann ohne
  Wartezeit, sobald das Fenster zu ist.

### Handbetrieb
Fährt jemand einen Rollladen per Taster, App oder eine andere Automation, erkennt die Integration das und lässt
ihn für die eingestellte Dauer in Ruhe („Handbetrieb respektieren“ unter „Positionen und Fenster“, Abschnitt
„Schutz“). Standard ist 0 = aus.
- Gilt für Abend- und Morgenlauf, Fensterlogik, Zurückfahren und Aussperrsicherung.
- Die Buttons „Jetzt schließen“, „Jetzt öffnen“, „Alle …“ und der Button in der Fenster-offen-Meldung heben den
  Handbetrieb auf. Der Sturmschutz fährt immer.
- Nach Ablauf wird nichts nachgeholt. Die Automatik greift wieder beim nächsten Auslöser.
- Während eine eigene Fahrt läuft (bis zum Ziel, höchstens 3 Minuten), gelten Positionsänderungen als eigene
  Fahrt. Ein Eingriff in diesem Zeitraum wird deshalb nicht erkannt.

### Anwesenheit, Pause und Sturm
- Urlaubsmodus (Schalter oder automatisch bei Abwesenheit): zufällig verzögerter Start zur
  Anwesenheitssimulation, gekippte Fenster zählen als geschlossen.
- Pause: ein oder mehrere `input_boolean`-Helfer, wahlweise pausiert "AN" oder "AUS". Bei mehreren müssen alle
  im Pausier-Zustand sein. Endet die Pause, wird ein inzwischen aktiver Nachtmodus nachgeholt.
- Pause mit Dauer: Aktion `extended_shuttercontrol.pause` mit Eintrag und Dauer, vorzeitig beenden mit
  `extended_shuttercontrol.resume`. Auf die Zentrale Steuerung angewendet, pausiert sie alle Gruppen. Der Sensor
  „Pausiert bis“ zeigt das Ende.
- Sturmschutz: Windsensor oder Wetter-Entität mit Schwelle. Bei Überschreitung fahren die Rollläden hoch
  oder, im Panzer-Modus, herunter. Der Sturmschutz hat Vorrang vor allem anderen.

Beispiel für eine Pause von 3 Stunden (die Eintrags-ID wählst du im Aktionseditor aus):

```yaml
action: extended_shuttercontrol.pause
data:
  config_entry_id: 01JXXXXXXXXXXXXXXXXXXXXXXX
  duration: "03:00:00"
```

Prioritäten: Sturmschutz, Pause, Aussperrsicherung, Nacht, Komfortfunktionen.

### Fensterkontakt ohne Auskunft
Gibt ein Fensterkontakt keine Auskunft (leere Batterie, Funkstörung, gelöschte Entität), gilt er beim Schließen
als offen. Mit Aussperrsicherung bleiben die Rollläden dann oben, ohne sie fahren sie nur auf die
Lüftungsposition. Der Ausfall selbst bewegt keinen Rollladen. Hält er länger als 2 Minuten an, erscheint unter
Einstellungen, Reparaturen ein Hinweis mit dem Namen des Kontakts. Ist der Kontakt wieder erreichbar,
verschwindet der Hinweis und wartende Rollläden schließen wie gewohnt.

### Zentrale Steuerung
Einmalig als eigene Eintragsart. Ihre Schalter wirken auf alle Gruppen:

| Schalter | Wirkung auf jede Gruppe |
| --- | --- |
| „Automatik aller Gruppen“ | aus = alle Gruppen inaktiv, egal wie ihr eigener Schalter steht |
| „Urlaubsmodus aller Gruppen“ | an = Urlaubsregeln in allen Gruppen |
| „Pause aller Gruppen“ | an = alle Gruppen pausiert |

Die eigenen Schalter der Gruppen bleiben unverändert. Wird die Zentrale gelöscht, arbeiten die Gruppen
wieder allein.

### Logbuch und Testmodus
- Jeder Vorgang erscheint im Logbuch beim Status-Sensor der Gruppe, mit Grund und Zielposition, z. B.
  „Schließen (Sonnenuntergang): Wohnzimmer links auf 0 %“ oder „wartet auf geschlossenes Fenster: Balkontür“.
  Auch übersprungene Läufe, der Mückenmodus und ausgefallene Kontakte werden vermerkt.
- Schalter „Testmodus“: Die Steuerung rechnet alles wie gewohnt durch, schaltet aber nichts, weder Rollläden
  noch Lichter oder Handy-Meldungen. Im Logbuch steht, was passiert wäre. Ideal, um neue Einstellungen
  gefahrlos auszuprobieren. Der Testmodus übersteht Neustarts, also nach dem Ausprobieren wieder ausschalten.

## Entitäten

| Entität | Zweck |
| --- | --- |
| Schalter "Automatik" | Schaltet alle automatischen Läufe ein oder aus |
| Schalter "Urlaubsmodus" | Anwesenheitssimulation |
| Schalter "Aussperrsicherung" | Siehe oben |
| Schalter "Testmodus" | Siehe oben (unter Konfiguration des Geräts) |
| Button "Jetzt schließen" / "Jetzt öffnen" | Sofortiger Lauf, unabhängig von Automatik und Pause, nie gegen den Sturmschutz |
| Sensor "Status" | Aus, Bereit, Wartet, Fährt, Pausiert, Sturmschutz, Wartet auf Fenster |
| Sensor "Nächstes Schließen" / "Nächstes Öffnen" | Zeitpunkt des nächsten planbaren Auslösers, mit Auslöser als Attribut |
| Sensor "Pausiert bis" | Ende einer Pause mit Dauer (eigene oder die der Zentrale) |
| Sensor "Fahrten …" je Rollladen | Diagnose: Fahrten der Integration gesamt, Attribute für heute und für Fahrten von Hand |
| Sensor "Letzter Lauf" | Diagnose |

Zentrale Steuerung: Schalter „Automatik aller Gruppen“, „Urlaubsmodus aller Gruppen“, „Pause aller Gruppen“,
Buttons „Alle schließen“, „Alle öffnen“, Sensor „Pausiert bis“.

Die Schalter behalten ihren Zustand über Neustarts. Nachtmodus-Helfer und Helligkeit sind nicht planbar.
Sie stehen bei den Zeit-Sensoren im Attribut "Zusätzliche, nicht planbare Auslöser" und können früher auslösen.

## Events

- `extended_shuttercontrol_finished` nach jedem Lauf, mit `phase`, `reason`, `moved`, `ventilation`,
  `lockout_waiting`, `skipped`, `failed`, `vacation_mode`, `test_mode` und `free_day` (nur mit Arbeitstag-Sensor).
- `extended_shuttercontrol_storm` beim Sturmschutz, mit `moved` und `mode`.

Beispiel für eine Benachrichtigung:

```yaml
alias: "Rollläden: Abendlauf melden"
triggers:
  - trigger: event
    event_type: extended_shuttercontrol_finished
conditions:
  - condition: template
    value_template: "{{ trigger.event.data.phase == 'evening' }}"
actions:
  - action: notify.notify
    continue_on_error: true
    data:
      message: >-
        {{ trigger.event.data.name }}: {{ trigger.event.data.moved | length }} geschlossen,
        {{ trigger.event.data.lockout_waiting | length }} warten auf ein Fenster.
mode: single
```

## Diagnose und Fehlermeldungen

### Alte oder englische Texte nach einem Update
Zeigt ein Formular nach einem Update Buttons ohne Text, kleine englische Feldnamen wie `covers` oder
Abschnittstitel wie `time_triggers`, stammen die Texte noch aus der vorherigen Version. Home Assistant lädt die
Übersetzungen einer Integration nur beim Start, die Oberfläche hält sie zusätzlich im Browser.
1. Home Assistant neu starten (Einstellungen, Reparaturen, „Neustart erforderlich“, oder den Container neu starten).
2. Danach die Seite im Browser neu laden (Strg+F5). In der Companion App den Frontend-Cache in den
   Einstellungen der App unter Fehlerbehebung zurücksetzen oder die App einmal schließen.

### Weitere Hinweise

- Fehlen konfigurierte Rollläden oder Fensterkontakte, erscheint unter Einstellungen, Reparaturen ein Hinweis.
- Über die drei Punkte der Integration, "Diagnose herunterladen", erhältst du Einstellungen und Zustand als
  Datei. Sie enthält keine Zugangsdaten.
- Fehler bitte als [Issue](https://github.com/DS16Labs/ha-extended-shuttercontrol/issues) melden, mit
  Diagnose-Datei und Protokollauszug (Filter `extended_shuttercontrol`).

## Entfernen

1. Einstellungen, Geräte & Dienste, Extended ShutterControl: bei jedem Eintrag über die drei Punkte „Löschen“.
   Gespeicherter Zustand und Reparaturhinweise des Eintrags werden dabei entfernt.
2. Bei Installation über den Marketplace dort „Entfernen“ wählen, bei manueller Installation den Ordner
   `custom_components/extended_shuttercontrol` löschen.
3. Home Assistant neu starten.

Die Rollläden bleiben in ihrer letzten Position stehen.

## Bekannte Einschränkungen

- Handbetrieb wird während einer laufenden eigenen Fahrt (bis zum Ziel, höchstens 3 Minuten) nicht erkannt.
- Die Windschwelle wird ohne Umrechnung mit dem Wert der Quelle verglichen.
- Gesammelte Fehlermeldungen in Formularen erscheinen in der Systemsprache von Home Assistant.

## Änderungen

**1.5.1**
- Seite „Morgens öffnen“ heißt jetzt „Morgens: Öffnen“ (englisch „Morning: Opening“).
- Alle Texte überarbeitet: Feldnamen innerhalb der Abschnitte kürzer, Verweise einheitlich in „…“, jeder Seite und
  jedem Feld eine Beschreibung. Das Auswahlmenü beim Hinzufügen erklärt beide Eintragsarten.
- Neu: Ein Rollladen kann nur noch in einer Gruppe stehen. Bestehende Doppelungen werden beim nächsten Bearbeiten
  gemeldet. Bis dahin gilt eine Fahrt der einen Gruppe für die andere nicht als Handbetrieb.
- Fahrten-Sensoren von Rollläden, die aus einer Gruppe entfernt wurden, werden automatisch gelöscht.
- Diagnose: Gerätenamen der Companion App sind geschwärzt.
- README: Abschnitte zu alten Texten nach einem Update, Entfernen und bekannten Einschränkungen.

**1.5.0**
- Neu: Formulare in Abschnitte gegliedert. Die Auslöser für Abend und Morgen sind nach Art getrennt
  (Uhrzeit, Zeitplan und Helfer, Sonne, Helligkeit, Zeitgrenzen).
- Neu: Handbetrieb wird erkannt. Von Hand gefahrene Rollläden bleiben für eine einstellbare Dauer unberührt.
- Neu: Pause mit Dauer über die Aktionen `pause` und `resume`, Sensor „Pausiert bis“.
- Neu: Fahrtenzähler je Rollladen.
- Neu: Positionen je Rollladen, abweichend von der Gruppe.
- Neu: Eintragsart „Zentrale Steuerung“ für Automatik, Urlaub und Pause aller Gruppen sowie „Alle schließen“
  und „Alle öffnen“.
- Neu: „Einstellungen übernehmen von“ beim Anlegen einer Gruppe.

**1.4.0**
- Neu: Logbuch-Einträge für jeden Vorgang, mit Grund und Zielposition.
- Neu: Schalter „Testmodus“. Alles wird berechnet und im Logbuch vermerkt, aber nichts geschaltet.
- Neu: Ein Fensterkontakt ohne Auskunft gilt beim Schließen als offen. Nach 2 Minuten erscheint ein
  Reparaturhinweis, der von selbst verschwindet, wenn der Kontakt wieder erreichbar ist. Bisher galt er als
  geschlossen, sodass die Aussperrsicherung nicht griff.
- Neu: Vor jedem Release prüft GitHub die Integration mit hassfest, dem Prüfwerkzeug von Home Assistant.

**1.3.0**
- Neu: Eigene Schließ- und Öffnungszeiten für Wochenenden und Feiertage über einen Workday-Sensor.
  Abends gelten sie vor einem freien Tag, morgens am freien Tag. Ohne Auskunft des Sensors gilt die
  Arbeitstag-Zeit.
- Neu: Attribut "Tagesart" an den Sensoren "Nächstes Schließen" und "Nächstes Öffnen", Feld `free_day` im
  Ereignis `extended_shuttercontrol_finished`.

**1.2.2** Erste Veröffentlichung.

## Lizenz

MIT, siehe [LICENSE](LICENSE).
