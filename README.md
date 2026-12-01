# Iris

Die Botin für deine Agent-Skills. Eine private Sammlung, verteilt auf Mac und Linux, mit Verknüpfungen für Codex, Claude Code, Hermes, Cursor, Gemini CLI, Antigravity, GitHub Copilot und OpenCode.

Antigravity in T3 Code nutzt die globalen Verzeichnisse `~/.gemini/config/skills` und `~/.gemini/antigravity-cli/skills`. Iris bindet beide ein, sobald `~/.gemini` vorhanden ist. `~/.gemini/skills` gehört zu Gemini CLI und reicht für Antigravity nicht aus.

## MacBook einmalig einrichten

Voraussetzungen: Git, Python 3.9+ und GitHub-Zugriff auf dieses private Repository. Zum Beispiel `gh auth login` und `gh auth setup-git`.

```bash
git clone https://github.com/n-bross/iris.git "$HOME/.local/share/iris"
bash "$HOME/.local/share/iris/setup-mac.sh"
```

Das Setup sammelt die global installierten Skills deines MacBooks aus den bekannten Agent-Verzeichnissen (inklusive `.agents/skills` und `.codex/skills`), veröffentlicht sie im privaten Repository, verknüpft sie für die vorhandenen Agenten und aktiviert alle 15 Minuten einen Abgleich über launchd. T3 Code nutzt die Skills des jeweiligen Agenten; es gibt keine gesonderte Iris-T3-Kopie.

Skills aus Projektverzeichnissen oder Plugins werden nicht automatisch eingesammelt. Einen zusätzlichen Speicherort kannst du ausdrücklich importieren:

```bash
cd "$HOME/.local/share/iris"
python3 iris.py import /pfad/zu/weiteren/skills
python3 iris.py publish
```

## Benutzung

```bash
python3 ~/.local/share/iris/iris.py sync     # Änderungen holen und verteilen
python3 ~/.local/share/iris/iris.py import   # Neu lokal installierte Skills einsammeln
python3 ~/.local/share/iris/iris.py publish  # Eigene Änderungen committen und hochladen
python3 ~/.local/share/iris/iris.py auto     # Nativen Timer installieren
```

`publish` committet nur `skills/` und `variants/` und bricht ab, wenn außerhalb davon Änderungen vorgemerkt (gestaged) sind. Symlinks in Skills werden nur übernommen, wenn sie innerhalb des Skills bleiben; Skills mit Links nach außen oder Link-Schleifen werden beim Import übersprungen und gemeldet. `setup-mac.sh` prüft vorher, dass das Zielverzeichnis wirklich der Iris-Checkout ist, und führt Abgleich, Import, Veröffentlichung und Timer-Einrichtung unter einer Sperre aus (`iris.py setup`).

Bestehende lokale Skills mit abweichendem Inhalt werden erhalten, beim Verknüpfen übersprungen und gemeldet. Der übrige Abgleich läuft weiter. Identische lokale Kopien werden vor dem Verknüpfen unter `~/.local/state/iris/backups/` gesichert. System-Skills und Plugin-Caches bleiben außerhalb der Sammlung.

Bei gleichnamigen importierten Skills bleibt die vorhandene Bibliotheksversion aktiv; beim ersten Import gewinnt der zuerst gefundene Skill (`~/.agents/skills` wird zuerst durchsucht). Abweichende Varianten werden vollständig unter `variants/<name>/<Inhalts-Hash>/` aufbewahrt und mitveröffentlicht, aber nicht zusätzlich aktiviert. Das verhindert, dass beispielsweise mehrere generierte `built-in-browser`-Versionen aus `synced/` den Import anderer Skills stoppen. Varianten können agent-spezifische Tools voraussetzen; ihre Dateiverteilung installiert diese Tools nicht.

Änderungen an verknüpften Skills ändern die gemeinsame lokale Sammlung. Danach `publish` ausführen. Automatische Updates holen nur veröffentlichte Änderungen; lokale Änderungen stoppen den Abgleich. Gleichzeitige Änderungen auf mehreren Rechnern können einen Git-Konflikt erfordern. Änderungen werden nie automatisch verworfen. Neu installierte Agenten werden beim nächsten Abgleich erkannt. Manche Agenten benötigen einen neuen Thread oder Neustart.

## Automatik verwalten

macOS: Logs unter `~/.local/state/iris/`; deaktivieren mit `launchctl bootout gui/$(id -u) ~/Library/LaunchAgents/dev.n-bross.iris.plist` und anschließend die plist löschen.

Linux: `systemctl --user status iris.timer`, Logs mit `journalctl --user -u iris.service`; deaktivieren mit `systemctl --user disable --now iris.timer`. Für Betrieb ohne Login muss der Benutzer-Systemd-Manager laufen (gegebenenfalls Linger aktivieren).

## Grenzen

Iris verteilt SKILL.md-Verzeichnisse einschließlich ihrer Ressourcen. Agent-spezifische Tools, MCP-Verbindungen, Zugangsdaten und Programme werden nicht mitinstalliert. Plugin-Skills bleiben bei ihrem Plugin-Manager. Windows und reine Cloud-Agenten sind bislang nicht angebunden.

## Tests

```bash
python3 -m unittest discover -s tests -v
```
