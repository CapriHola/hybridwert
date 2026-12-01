# hybridwert – Marktwert von Solar mit Speicher

Täglich nachgerechneter Benchmark für den Marktwert eines Solarparks mit Batteriespeicher am
deutschen Day-Ahead-Markt, dazu eine Settlement-Logik für hybride Stromlieferverträge (Hybrid-PPAs)
und ein Register öffentlich bekannter Verträge.

Die Methodik lehnt sich an den BESS-Co-Location-Index von BET Consulting und energy2market an und
weicht in benannten Punkten davon ab (siehe [Unterschiede zum BET-Index](#unterschiede-zum-bet-index)).
Förderung bleibt bewusst außen vor: Die Seite zeigt, was der Markt bezahlt.

## Daten

| Quelle | Inhalt | Lizenz |
|---|---|---|
| [SMARD](https://www.smard.de) (Bundesnetzagentur) | Day-Ahead-Preis DE-LU, Day-Ahead-Prognose und gemessene Solarerzeugung je Regelzone und für Deutschland, installierte PV-Leistung | CC BY 4.0, Quelle Bundesnetzagentur \| SMARD.de |
| [netztransparenz.de](https://www.netztransparenz.de) (Übertragungsnetzbetreiber) | reBAP (qualitätsgesichert, rund zehn Tage Verzug), amtliche Monatswerte Spotmarktpreis und Marktwert Solar | Quellenangabe netztransparenz.de |
| [BKG](https://gdz.bkg.bund.de) | Verwaltungsgebiete 1:1 000 000 für die Karte des Registers | Datenlizenz Deutschland Namensnennung 2.0 |

Die Datenbasis liegt in `data/` und reicht bis 01.01.2019 zurück. Day-Ahead-Preise sind bis
30.09.2025 Stundenwerte, seitdem Viertelstundenwerte; gerechnet wird durchgehend im
Viertelstundenraster.

## Was gerechnet wird

**Referenzanlage.** 20 MWp Solar an 18 MW Wechselrichterleistung, Grünstromspeicher und gemeinsamer
Netzanschluss. Standardvariante: Speicher mit 50 % der Modulleistung (10 MW) und 4 Stunden (40 MWh),
Netzanschluss 100 %. Alle Annahmen stehen in `config.json`.

**Profile.** Hauptansicht ist das nationale Solarprofil (Prognose und Hochrechnung für
Deutschland). Daneben stehen die vier Regelzonen (50Hertz, Amprion, TenneT, TransnetBW) als
Bandbreite. Der Preis ist für alle gleich (Gebotszone DE-LU). Alle Profile werden auf
1.050 kWh/kWp je Kalenderjahr normiert und unterscheiden sich damit in Form und Prognosefehler,
nicht im Ertrag. Eine Regelzone ist ein Flottenmittel über ein großes Gebiet, kein einzelner
Standort.

Was die Zonen zeigen: Der Mehrerlös des Speichers unterscheidet sich zwischen ihnen um höchstens
rund 2 %, der Marktwert von Solar allein um bis zu rund 8 % (2026), der Prognosefehler und damit die
Ausgleichsenergie deutlich stärker, aber ohne stabile Reihenfolge über die Jahre. Die Zonen geben
also eine Bandbreite des Prognoserisikos, keinen Standortvorteil.

**Profil.** Erzeugung der Regelzone geteilt durch ihre installierte Leistung ergibt den
Kapazitätsfaktor je Viertelstunde. Die installierte Leistung ist ein SMARD-Jahreswert zum 1. Januar,
linear auf Monate interpoliert (`smard.installed_monthly`). Darauf kommt eine Formkorrektur
`cf ** gamma`, weil in den gemessenen Flottendaten mittags Eigenverbrauch und Abregelung fehlen und
das Profil dadurch flacher ist als die tatsächliche Einspeisung. Das Ergebnis bleibt ein
Flottenprofil, keine einzelne Anlage. Die Normierung auf einen einheitlichen Jahresertrag trennt den
Preiseffekt vom Ertrag: Wetterjahr, Zubau im Jahresverlauf und Eigenverbrauch verzerren den
Flottenertrag, nicht aber die Form. Prognose und Messung durchlaufen dieselben Schritte, damit ihre Abweichung
erhalten bleibt.

**Kalibrierung.** `gamma` wird je Kalenderjahr so gewählt, dass der nachgerechnete Marktwert Solar
den amtlichen Monatswert von netztransparenz.de trifft (`model.calibrate_peakiness`). Der Abgleich
läuft bei jedem Lauf mit und steht als Abschnitt „Datenprüfung“ auf der Seite.

**Raster.** Speicherleistung 25, 50 oder 75 % der Modulleistung, Dauer 2 oder 4 Stunden,
Netzanschluss 100 oder 50 %. Der Speicher lädt nur aus der Anlage (Grünstromspeicher); der
Rechenkern beherrscht auch Netzladung, sie wird auf der Seite nicht ausgewiesen.

**Optimierung.** Lineares Programm je Liefertag mit perfekter Voraussicht und Vorausschau in den
Folgetag; der Speicherstand wird übertragen. Wirkungsgrad 93,4 % je Richtung (87,2 % AC-AC),
höchstens zwei Zyklen am Tag.

**Kennzahlen.** Marktwert je MWh Erzeugungspotenzial mit und ohne Speicher, Capture Price je
eingespeister MWh, Capture Rate gegen Baseload, Mehrerlös des Speichers in T€/MW/a, Zyklen,
Abregelung. Mengenbasis `pan` (pay-as-nominated, Day-Ahead-Prognose) und `pap`
(pay-as-produced, Messung).

## Settlement-Logik

Kern des Index ist eine nachrechenbare Wertbrücke für den Fahrplan, der einem Hybrid-PPA zugrunde
liegt: Was war dieses Profil am Markt wert, und was bleibt davon im Festpreis?

**Mengenbrücke.** Erzeugungspotenzial minus Abregelung bei negativen Preisen minus Lade- und
Entladeverluste ergibt die gelieferte Menge.

**Wertbrücke je MWh Erzeugungspotenzial.** Die Zerlegung geht exakt auf:

    Baseload-Preis
      + Solar-Profileffekt           (negativ: die Anlage erzeugt, wenn alle erzeugen)
      + vermiedene Negativpreise     (keine Einspeisung unter null)
      + Shift durch den Speicher     (netto nach Verlusten)
      = Bruttowert des nominierten Fahrplans

Der Bruttowert ist eine Obergrenze: perfekte Voraussicht, Day-Ahead, keine Kosten.

**Abzüge je nominierter MWh.** Ausgleichsenergie, Vermarktungsentgelt sowie Marge und Risiko
ergeben den Festpreis. Die Ausgleichsenergie gehört in den Vertragswert, nicht in den Marktwert:

- Der nominierte Fahrplan wird mit der gemessenen Erzeugung umgesetzt (`model.realise_grid_first`):
  Der Netzfahrplan hat Vorrang, der Speicher puffert. Fehlt mittags Solarstrom, lädt der Speicher
  weniger, und die Fehlmenge erscheint abends. Überschuss wird geladen oder als Mehrmenge
  eingespeist, bei negativem Preis abgeregelt.
- Kosten je Viertelstunde = (nominiert − geliefert) × reBAP, ohne Intraday-Nachhandel.
- Zum Vergleich dieselbe Rechnung für Solar allein.
- Solange der qualitätsgesicherte reBAP für einen Zeitraum fehlt, gilt die Pauschale
  `imbalance_spread_eur_mwh` je abweichender MWh.
- Vermarktungsentgelt, Marge und Risiko lassen sich aus öffentlichen Daten nicht ableiten. Die Seite
  weist sie als „+ X" aus und rechnet nur bis zu dem Preispunkt, der öffentlich nachvollziehbar ist.
  Die Werte in `config.json` dienen nur internen Rechnungen.

Ergebnis 2019 bis 2026 (Standardvariante, vier Regelzonen): Der Hybrid hat 20 bis 45 % weniger
Fehlmenge als Solar allein, sie fällt aber in teurere Viertelstunden. 2020 bis 2022 und 2025 war er
bei der Ausgleichsenergie überall günstiger, 2023 in zwei, 2024 in drei und 2026 (bis 8. November)
in allen vier Regelzonen teurer. Ausschlaggebend ist, wie knapp das System abends ist.

**Top-Bottom-Shift.** Was der Fahrplan je entladener MWh geholt hat, gegen den Top-Bottom-Spread
der tatsächlich gefahrenen Menge: je Tag die teuersten Viertelstunden für die entladene Energie
gegen die billigsten Viertelstunden mit Solarerzeugung für die geladene Energie, negative Preise als
null. Weil der Speicher oft nicht voll wird, wäre ein Vergleich mit dem Mittel über die volle
Speicherdauer schief: Der erzielte Wert läge darüber, ohne dass besser gehandelt wurde. Das
4-Stunden-Mittel gegen den Solarpreis steht zum Vergleich daneben.

**Einordnung.** Der Benchmark misst die Vermarktung im Rückblick. Ein mehrjähriger PPA bepreist
die Terminkurve; die Brücke liefert dafür die Methodik, nicht die Zahl.

## Grenzen

**Flotte statt Park.** Alle Profile sind Flottenprofile der Regelzonen, weil nur diese öffentlich
vorliegen. Für einen einzelnen Park wäre anders:

1. Der Prognosefehler ist größer, lokale Wolken mitteln sich nicht aus. Die Abweichungsmengen hier
   sind eine Untergrenze.
2. Der Fehler der Flotte ist der Solarfehler des Systems und trifft die Viertelstunden, in denen das
   System knapp ist; ein lokaler Fehler nur zum Teil. Solar allein zahlt mittags deshalb hier einen
   höheren reBAP-Aufschlag als ein einzelner Park.
3. Der Hybrid erscheint im Vergleich eher günstiger, als er für einen Park wäre, weil seine
   Fehlmenge abends landet, unabhängig davon, woher sie kommt.

Dafür ist der Index mit dem amtlichen Marktwert Solar vergleichbar, der ebenfalls auf der Flotte
beruht. In Monaten mit sehr vielen negativen Preisstunden weicht die Nachrechnung stärker ab; ein
Einstrahlungsmodell für einen festen Standort würde das beheben, braucht aber Daten, die nicht frei
verfügbar sind.

**Nicht enthalten.** Förderung, Regelleistung, Intraday-Handel, Netzentgelte und Umlagen,
Betriebskosten, Degradation. Ausgleichsenergie nur im Vertragswert.

## Unterschiede zum BET-Index

| Punkt | BET/e2m | hybridwert |
|---|---|---|
| Märkte | Day-Ahead, IDA1, ID1 nacheinander | nur Day-Ahead |
| PV-Profil | Einzelanlage, Berlin, Süd, 30°, aus Einstrahlungsdaten | Flottenprofile von vier Regelzonen mit kalibrierter Formkorrektur |
| Speichertypen | grün, grau, misch | grün |
| Wirkungsgrad | 87,3 % | 87,2 % (93,4 % je Richtung, einstellbar) |
| Zyklen | höchstens 2 pro Tag | gleich |
| Prognosefehler und Ausgleichsenergie | nicht enthalten | im Vertragswert, mit reBAP |
| Settlement-Logik für Hybrid-PPAs | – | Wertbrücke bis zum Festpreis |

Der Wirkungsgrad gilt am Netzanschlusspunkt einschließlich Hilfsenergie, liegt im üblichen Band
AC-gekoppelter Lithium-Eisenphosphat-Systeme und bewusst nahe am BET-Index, damit beide vergleichbar
bleiben.

## Register

`content/deals.json` enthält drei Teile: `schema` beschreibt die Felder, `deals` die einzelnen
Verträge, `chains` die Fälle, in denen dieselbe Anlage mehrfach verkauft wurde. Ein Eintrag ist
immer ein Vertrag zwischen zwei Parteien. Dieselbe Anlage trägt in mehreren Einträgen denselben
`asset`-Schlüssel; daraus baut die Seite die Kette.

`stage` beschreibt die Position in der Kette: `upstream` (Erzeuger an Energieunternehmen),
`downstream` (Energieunternehmen an Endabnehmer), `direkt` (Erzeuger an Endabnehmer).

Einträge mit `"verify": true` sind noch nicht gegen die Primärquelle geprüft und erscheinen auf der
Seite als „zu prüfen“.

Aufgenommen werden einzeln gemeldete, längerfristige Verträge für Solar mit Speicher, in denen der
Abnehmer zumindest einen Teil des Preisrisikos übernimmt (Festpreis, Floor, Gewinnbeteiligung oder
feste Vergütung für den Speicher). Kurzlaufende Direktvermarktungs- und Optimierungsverträge ohne
Preisabsicherung bleiben außen vor; deshalb fehlen vermutlich vor allem Anlagen aus der
Innovationsausschreibung, die über die Marktprämie vergütet werden und selten einzeln gemeldet sind.
Graustromspeicher, die auch aus dem Netz laden, stehen im
Register und sind über `charging` gekennzeichnet (`netzgeladen`, `wechselnd`); der Index rechnet nur
mit Grünstromspeichern und bildet ihren Wert nicht ab.

Ins Register kommt nur, was gegen eine veröffentlichte Quelle geprüft ist.

## Selbst rechnen

    pip install -r requirements.txt
    python -m pytest tests -q
    python run.py                 # aus der vorhandenen Datenbasis rechnen, Ausgabe in output/
    python run.py --fetch         # Datenbasis vorher fortschreiben (SMARD, netztransparenz)
    python run.py --quick         # nur die Standardvariante

Ohne Netz lässt sich der Rechenkern mit synthetischen Daten prüfen:

    python tests/demo_snapshot.py data/demo.json.gz 2026-11-13

Ein voller Lauf über alle Jahre dauert mit leerem Zwischenspeicher einige Minuten; Fahrpläne
abgeschlossener Jahre werden in `.cache/dispatch` zwischengespeichert. Für die netztransparenz-WebAPI
müssen `NT_CLIENT_ID` und `NT_CLIENT_SECRET` als Umgebungsvariablen gesetzt sein; ohne sie bleibt die
gespeicherte Datenbasis unverändert.

**Plausibilitätsprüfungen nach einem Lauf**

1. `Abdeckung in %`: Preis, Prognose und Messung nahe 100.
2. `Abgleich Marktwert Solar`: mittlere absolute Abweichung unter etwa 4 %, gewichteter Bias nahe null.
3. `fleet_yield_kwh_per_kwp`: rund 750 bis 850 kWh/kWp, gemessen gegen die installierte Leistung
   laut SMARD.

## Aufbau

| Datei | Inhalt |
|---|---|
| `config.json` | Referenzanlage, Raster, Annahmen |
| `smard.py` | Abruf der SMARD-Wochendateien, fortgeschriebene Datenbasis, installierte Leistung |
| `rebap.py`, `marktwerte.py` | reBAP und amtliche Monatswerte von netztransparenz.de |
| `model.py` | Profil, Optimierung, Umsetzung des Fahrplans, Kennzahlen, Settlement |
| `abendband.py` | Abendband: Lieferprofil, Form- und Prognosekosten |
| `run.py` | Täglicher Lauf, schreibt Indexseite und Startseite |
| `template.html`, `site/index.html` | Indexseite und Startseite, ohne externe Abhängigkeiten |
| `content/` | Register, Vertragswissen, Rahmenbedingungen, amtliche Monatswerte, Karte |
| `tools/build_map.py` | Kartengrundlage aus den BKG-Verwaltungsgebieten |
| `tests/` | Rechenprüfungen und Generator für synthetische Testdaten |
| `.github/workflows/` | `daily` (täglicher Lauf und Veröffentlichung), `check-rebap` (Zugangstest), `build-map` (Karte) |

## Hinweise

Der Index ist ein Benchmark für idealisierte Anlagen auf öffentlichen Daten, keine Anlageberatung
und keine Prognose für ein konkretes Projekt. Gestaltung, Texte und Name sind eigenständig.

Code und Betrieb werden mit Unterstützung von Claude (Anthropic) gepflegt.

## Notizen

Kurze Artikel liegen als Markdown in `content/notizen/`. Der Kopf jeder Datei nennt Titel, Datum,
Kurztext und Status. Der tägliche Lauf baut daraus je eine Seite unter `notizen/` und listet sie auf der
Startseite. Eine Notiz erscheint erst ab ihrem Datum; mit `status: entwurf` erscheint sie nie. So lassen
sich Artikel im Voraus einplanen. Ein Eintrag im Policy-Tracker kann mit `"note": "<dateiname>"` auf eine
veröffentlichte Notiz verweisen.

## Seitenaufbau

- Startseite: Kernzahl der Referenzanlage, Kurzfassung der Settlement-Logik, neueste Verträge und Notizen.
- `index/index.html` Marktwert: Index, Regelzonen, Jahre, Monatswerte, einzelne Liefertage.
- `index/vertrag.html` Vom Wert zum Vertrag: Settlement-Logik, nominiert gegen produziert, Abendband, Vertragswissen.
- `index/markt.html` Markt: Register, Vertragsketten, Rahmenbedingungen, Notizen.
- `index/methodik.html` Methodik: Datenquellen, Datenprüfung, Rechenweg.

Die vier Unterseiten entstehen aus `template.html`; welche Abschnitte eine Seite zeigt, steuert das Attribut
`data-p`. Profil, Anlage und Zeitraum wandern über die Adresse von Seite zu Seite mit.
