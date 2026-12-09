# Jarvis Local Shell: Toolkit

Skill groups for [Jarvis Local Shell](https://github.com/tonykiran56-oss/jarvis-local-shell), an offline, whitelist-based
voice shell for Windows. This repository is **not standalone**: install the core first (see its README), then add the groups you need.

Not affiliated with Marvel/Disney; "Jarvis" here is only a working name inspired by the J.A.R.V.I.S. concept.

## Groups (tier 2: light, depend only on the core and common pip packages)

| Group | What it adds (Russian voice commands, English pack via the core `language` setting) |
|---|---|
| `system` | volume/audio devices, window management, process list and safe kill/priority, screenshots, diagnostics, settings |
| `web` | browser tabs, site search, open sites from your own list, media keys |
| `notes` | notes and plans, memory lookup, documentation search, file finder (never runs found files) |
| `voice` | switch spoken replies on/off |
| `mail` | read-only mail headers (counts, senders, subjects); the password goes to the Windows secrets store, never to settings.json |

Heavier groups (screen reading/OCR, local model modes, Telegram and proactive alerts) are not published yet.

## Install a group

```
python install_group.py system --target C:\jarvis            (dry run: shows what would be copied)
python install_group.py system --target C:\jarvis --apply --pip
cd C:\jarvis
python skills_manifest.py --lock
python tests\test_phrases.py
```

Existing files are never overwritten unless you pass `--force`. The installer also adds the group's skills to `skills_enabled.json` (a `.bak` copy is made first) and the group's known command overlaps to `tests\known_overlaps.txt`. Run it inside the activated venv so `--pip` installs there.

## Safety

Skills run with your Windows user rights. Read the code of every group before installing it. The core refuses to start
without a skill whitelist and verifies skill hashes (`skills_manifest.py --lock`). Nothing here executes model-generated code.

## License

Apache-2.0 (see `LICENSE`). Alpha quality: tested on the author's Windows 10 machines.
