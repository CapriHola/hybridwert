---
title: Redispatch mit Speicher am NVP: warum es kompliziert bleibt
date: 2026-12-09
summary: Abregeln am Netzverknüpfungspunkt klingt einfach. Wie ein Netzbetreiber im Engpass in Solar mit Speicher eingreift, regelt aber Redispatch 2.0, und dort kosten PV und Speicher sehr unterschiedlich.
status: fertig
---

*Stand der Recherche: 8.12.2026. Grundlage sind die Konsultationsdokumente in Version 1.0 vom 6.11.2026, noch keine beschlossenen Regeln.*

## Kurzfassung

Die Einigung zu EEG und Netzpaket lässt Strom oberhalb der Anschlussgrenze vor dem Netzverknüpfungspunkt (NVP) speichern. Wie ein Netzbetreiber im Engpass in eine Anlage mit Speicher eingreift, regelt aber nicht das Gesetz, sondern Redispatch 2.0. Dazu haben die Übertragungsnetzbetreiber bis zum 4.12.2026 ein 220-seitiges Rahmendokument und ein 297-seitiges Prozessdokument des BDEW konsultiert.

- **Der NVP ist kein Abrufort:** Abgerufen wird eine steuerbare Ressource (SR), die aus einer oder mehreren technischen Ressourcen (TR) besteht. Wie PV und Speicher zusammengefasst werden, entscheidet über die Wirkung eines Eingriffs.
- **Betriebsweise entscheidet:** Grünstromspeicher und PV werden zu einer SR zusammengefasst, Graustromspeicher und PV grundsätzlich getrennt geführt.
- **Füllstand wird Pflichtdatum:** Speicher melden Füllstand, Arbeitsvolumen und Zyklengrenzen. Daraus leitet der Netzbetreiber Planung und Ausfallarbeit ab.
- **Laden aus PV im Abruf wird verrechnet:** Lädt der Speicher während einer Redispatch-Maßnahme aus der PV, wird das im bilanziellen Ausgleich zum Intraday-Durchschnittspreis korrigiert.

## Anschlussgrenze ist nicht Redispatch

Eine feste Anschlussgrenze ist eine Eigenschaft der Anlage, ein Redispatch-Abruf ein Eingriff in einen Fahrplan. Beides wirkt am NVP, folgt aber verschiedenen Regeln.

| | Anschlussgrenze (SAL/rSAL) | Redispatch-Abruf |
| --- | --- | --- |
| Grundlage | EEG/EnWG nach der Einigung | Redispatch 2.0, Festlegung BK6-23-241 |
| Wann | Dauerhaft, planbar | Im Engpass, kurzfristig (Abruf in der Regel 30 Minuten vor der Viertelstunde) |
| Bezugsgröße | Einspeisung am NVP | Sollwert für die steuerbare Ressource (Psoll), bezogen auf deren Nettonennleistung |
| Entschädigung | Keine, Teil der Anschlussbedingungen | Bilanzieller Ausgleich und Ausfallarbeit |

Im Rahmendokument taucht der NVP fast nur als Bezugspunkt für Sensitivitäten auf, also wie stark eine Ressource auf einen Engpass wirkt. Einen Abruf am NVP kennt es nicht. Ob ein Eingriff die PV drosselt oder nur die Einspeisung, hängt deshalb davon ab, welche Anlagen hinter dem Anschluss zu einer steuerbaren Ressource zusammengefasst sind. Im Aufforderungsfall verteilt der Einsatzverantwortliche (EIV) den Abruf auf die Anlagen, im Duldungsfall steuert der Netzbetreiber selbst.

## Wie die Konsultation Speicher einordnet

Entscheidend ist, aus welchen Anlagen die steuerbare Ressource besteht. Das Rahmendokument (Kap. 8.2, Anhang C) leitet das aus der Betriebsweise des Speichers ab. Vorrang hat, Eingriffe in die Selbstversorgung auszuschließen.

| Fall (Anhang C) | Betriebsweise | Steuerbare Ressource | Folge |
| --- | --- | --- | --- |
| C 1.1 | Graustromspeicher, Stand-alone | Alle Speicher-TR in einer SR | Für alle zulässigen Abrufarten nutzbar |
| C 1.2 | Speicher mit Verbrauch hinter derselben Marktlokation | Speicher und Verbrauch in einer SR | Abruf adressiert die netzwirksame Änderung am Netzanschlusspunkt |
| C 1.3 | Speicher mit Erzeugung, Netzbezug möglich (Graustrom) | Speicher und Erzeugung grundsätzlich getrennt | Unterschiedliche Kostenstrukturen dürfen nicht vermischt werden |
| C 1.4 | Grünstromspeicher: lädt nur aus EE, speist nur ins Netz | Speicher und Erzeugung in einer SR, bei gemeinsamer erzeugender Marktlokation | Netzwirksame Bezugsleistung des Speichers wird mit null gemeldet |

Für Solar mit Grünstromspeicher ist das die günstige Variante: PV und Speicher werden gemeinsam abgerufen, im Aufforderungsfall verteilt der EIV den Abruf auf die Anlagen und kann den Speicher laden, statt die PV zu drosseln. Das entspricht dem, was die Abregelung am NVP politisch will. Für Graustromspeicher gilt das nicht. Dort bleiben PV und Speicher getrennte Ressourcen, auch wenn sie am selben NVP hängen.

## Was ein Abruf beim Grünstromspeicher auslöst

Mit dem Speicher wird aus einem Leistungseingriff ein Energieproblem: Ob der Speicher die Menge aufnehmen kann, hängt vom Füllstand ab. Die Konsultation baut deshalb die Planung um den Füllstand herum auf.

1. **Planungsdaten:** Gemeldet werden Füllstand, Arbeitsvolumen, Füllstandsgrenzen und optional eine Zyklengrenze. Planungsdaten gibt es nur für die gesamte SR; Erzeugung und Speicher werden saldiert (Kap. 8.4).
2. **Neue Stammdaten:** Wirkungsgrad, Lade- und Entladeleistung, Werteverzehr, geplante Jahresbetriebsstunden und Zyklen (Kap. 3.1.3, 8.3). Ist die Zyklengrenze erschöpft, steht der Speicher ab dieser Viertelstunde grundsätzlich nicht mehr zur Verfügung.
3. **Abruf:** Der Netzbetreiber gibt Limitierungen für Erzeugung, Verbrauch oder beides vor (Kap. 8.6). Je nach Fall sind die Energiegrenzen des Speichers zu beachten oder irrelevant. Ein Sonderredispatch darf sie verletzen; die Mehrkosten trägt der Netzbetreiber.
4. **Bilanzieller Ausgleich:** Er läuft auf Ebene der SR. Lädt der Speicher während einer Maßnahme ungeplant aus der PV, wird dieser Verbrauch über den Intraday-Durchschnittspreis (ID-AEP) korrigiert (Kap. 8.7).
5. **Ausfallarbeit:** Relevant ist nur die entgangene Erzeugung bei negativem Redispatch. Die Ausfallarbeiten von Speicher und PV werden addiert. Die Erzeugung des Speichers wird aus der Füllstandsänderung abgeleitet, bei DC-gekoppelten Anlagen ohne eigene Messung aus dem nutzbaren Energiegehalt (Kap. 8.8).

Nichtbeanspruchbarkeiten und gemeldete Selbstversorgung gehen in die Ausfallarbeit ein, wenn sie vorher gemeldet wurden. In ein gemeldetes Selbstversorgungsband darf der Netzbetreiber nur in gesetzlichen Ausnahmefällen eingreifen (Kap. 3.4, 6.1.4).

## Solar und Speicher kosten unterschiedlich

Auf dem Papier klingt es elegant: Solarpark und Speicher werden als eine Anlage behandelt, und der Netzbetreiber muss sich nicht darum kümmern, was hinter dem Anschluss passiert. In der Praxis steckt darin ein Problem, denn ein Eingriff kostet bei beiden etwas völlig anderes.

Wird die PV gedrosselt, ist der Fall schnell erzählt. Der Strom wird nicht erzeugt, der Betreiber verliert den Marktwert dieser Viertelstunde, und das war's. Mittags ist das oft wenig, und bei negativen Preisen spart der Betreiber sogar Geld.

Beim Speicher ist es komplizierter. Er verliert keinen Strom, er verschiebt ihn, und das hat Folgen für den Rest des Tages. Lädt er im Abruf, ist er vielleicht schon voll, wenn später die günstigere Ladung kommt, die er eigentlich eingeplant hatte. Jeder zusätzliche Zyklus nutzt die Batterie ab, und beim Ein- und Ausspeichern gehen rund 10 bis 15 % verloren. Die Kosten der PV entstehen in der Viertelstunde des Eingriffs, die des Speichers in den Stunden danach.

Die Konsultation bildet diesen Unterschied nur zum Teil ab. Als Ausfallarbeit zählt bei der gemeinsamen Ressource nur die entgangene Erzeugung; lädt der Speicher, wird seine Leistung in der Rechnung auf null gesetzt (Kap. 8.7.1, 8.8.2). Eigene Kostenblätter entfallen im Standardfall (Kap. 8.5). Abnutzung und Zyklen fließen über Stammdaten ein, nicht über den einzelnen Abruf. Was dem Speicher am Abend fehlt, weil er mittags für das Netz geladen hat, taucht in der Rechnung nicht auf.

Interessant ist, dass die Konsultation das Problem selbst kennt. Bei Graustromspeichern sollen PV und Speicher getrennt bleiben, ausdrücklich „aufgrund unterschiedlicher Kostenstrukturen“ (Anhang C 1.3). Beim Grünstromspeicher fasst sie beide trotzdem zusammen, weil sie Eingriffe in die Selbstversorgung vermeiden will. Die Kostenfrage ist dort dieselbe, sie wird nur nicht gelöst.

Für Betreiber muss das kein Nachteil sein. Im Aufforderungsfall entscheiden sie selbst, ob sie die PV drosseln oder den Speicher laden, und wählen das Günstigere. Teuer wird es dann, wenn Drosseln nicht reicht und der Speicher laden muss: Die Kosten, die dabei entstehen, werden nicht entschädigt.

## Was das für Hybrid-PPAs heißt

Für Verträge über Solar mit Speicher wird der Einsatzverantwortliche zur Schlüsselrolle. Wer Füllstand und Fahrplan meldet, bestimmt mit, was ein Abruf kostet und wie er entschädigt wird.

- **Rollen klären:** Der Vertrag sollte festlegen, wer EIV ist, wer die Planungsdaten mit Füllstand liefert und wer die Ausfallarbeit mit dem Netzbetreiber abstimmt. Antwortet der Betreiber nicht fristgerecht, gilt die Berechnung des Netzbetreibers als abgestimmt.
- **Planwert- oder Prognosemodell:** Im Planwertmodell gleicht der Netzbetreiber den Bilanzkreis aus, im Prognosemodell gibt es stattdessen Aufwendungsersatz. Ein Wechsel ins Planwertmodell ist nur quartalsweise mit sechs Monaten Vorlauf möglich.
- **Speicherbetrieb dokumentieren:** Nur ein Speicher, der nachweislich nicht aus dem Netz lädt, wird mit der PV gemeinsam abgerufen. Graustrom-Optionen im Vertrag verändern die Redispatch-Behandlung.
- **Selbstversorgung und Nichtbeanspruchbarkeit melden:** Was nicht vorher gemeldet ist, zählt bei der Ausfallarbeit nicht. Das gehört in die Pflichten des Vermarkters.
- **Index unverändert:** Der Hybridwert-Index rechnet weiter ohne Redispatch. Die Regeln entscheiden über ein Upside oder Risiko je Standort, nicht über den Marktwert im Benchmark.

## Offene Punkte und nächste Schritte

Die Dokumente sind ein Branchenvorschlag, keine Festlegung. Die Übertragungsnetzbetreiber wollen die überarbeiteten Prozesse am 26.2.2027 an die Bundesnetzagentur übergeben; die kann danach weitere Prozesse nachfordern.

| Datum | Schritt |
| --- | --- |
| 7.5.2026 | Beschluss BK6-23-241: neuer bilanzieller Ausgleich, Auftrag an die Übertragungsnetzbetreiber |
| 1.10.2026 | Anlage BilAReM gilt |
| 6.11.2026 | Rahmen- und Prozessdokument Version 1.0 |
| 9.11.–4.12.2026 | Konsultation |
| 7.12.2026–10.1.2027 | Veröffentlichung der Stellungnahmen, Auswertung und Überarbeitung durch die Übertragungsnetzbetreiber |
| 1.1.2027 | Geplante Festlegung zur Kostenerstattung im unbilanzierten Redispatch (BK8-26-001-A) |
| 11.–24.1.2027 | Abstimmung und Konsolidierung mit dem BDEW |
| Termin offen | Workshop mit der gesamten Branche zu den Konsolidierungsergebnissen |
| 25.1.–25.2.2027 | Finale Anpassungen |
| 26.2.2027 | Übergabe an die Bundesnetzagentur |

Zeitplan laut Konsultationsunterlagen der Übertragungsnetzbetreiber.

Offen für Solar mit Speicher:

- Wie die neue Anschlussgrenze (SAL/rSAL) in die Planungsdaten eingeht, etwa als Nichtbeanspruchbarkeit oder als geänderte Nettonennleistung
- Wie Abrufe abgelehnt werden können, wenn die Zyklengrenze erreicht ist, und wer Garantiekosten trägt; das Rahmendokument nennt das noch juristisch zu prüfen
- Ob die Verrechnung der PV-Ladung zum Intraday-Durchschnittspreis den Anreiz zum Einspeichern im Abruf schmälert
- Wie Mischbetrieb nach MiSpeL (Grün- und Graustrom mit messtechnischer Abgrenzung) eingeordnet wird

## Quellen

- [netztransparenz.de: Konsultation zur Fortentwicklung Redispatch 2.0 (Frist 4.12.2026)](https://www.netztransparenz.de/de-de/Systemdienstleistungen/Betriebsfuehrung/Redispatch/Konsultation-zur-Fortentwicklung-Redispatch-20-2026)
- [BDEW: Rahmendokument für die Weiterentwicklung des Redispatch 2.0, V1.0, 6.11.2026](https://www.netztransparenz.de/cdn/files/de6b51f4-349f-49ba-5ecb-08df2daf3b62/rahmendokument%20f%C3%BCr%20die%20weiterentwicklung%20des%20redispatch%202.0_bdew.pdf)
- [BDEW: Detailprozesse für die Weiterentwicklung des Redispatch 2.0, V1.0, 6.11.2026](https://www.netztransparenz.de/cdn/files/545494f1-2310-447a-5ec4-08df2daf3b62/detailprozesse%20f%C3%BCr%20die%20weiterentwicklung%20des%20redispatch%202.0_bdew.pdf)
- [Bundesnetzagentur: Beschluss BK6-23-241 vom 07.05.2026](https://www.bundesnetzagentur.de/DE/Beschlusskammern/1_GZ/BK6-GZ/2023/BK6-23-241/BK6-23-241_beschluss_vom_07.05.26.pdf?__blob=publicationFile&v=1)
- [Bundesnetzagentur: BK8-26-001-A, Kostenerstattung im unbilanzierten Redispatch](https://www.bundesnetzagentur.de/DE/Beschlusskammern/1_GZ/BK8-GZ/2026/2026_3-Steller/BK8-26-001/BK8-26-001-A_Eckpunktepapier.html?nn=801456)
- [Battery-News: Was das Netzanschlusspaket für Batteriespeicher ändern könnte (4.12.2026)](https://battery-news.de/2026/12/04/574-gigawatt-angefragt-54-gigawatt-zugesagt-was-das-netzanschlusspaket-fuer-batteriespeicher-aendern-koennte/)
