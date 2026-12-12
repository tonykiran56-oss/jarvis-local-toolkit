# Jarvis Local Shell: Toolkit

Skill groups for [Jarvis Local Shell](https://github.com/tonykiran56-oss/jarvis-local-shell), an offline, whitelist-based
voice shell for Windows. This repository is **not standalone**: install the core first (see its README), then add the groups you need.

Not affiliated with Marvel/Disney; "Jarvis" here is only a working name inspired by the J.A.R.V.I.S. concept.
The assistant's name and wake words are configurable in the core (see "Core and persona" in its README).

## Groups

Tier 2: light, depend only on the core and common pip packages.

| Group | What it adds (Russian voice commands, English pack via the core `language` setting) |
|---|---|
| `system` | volume/audio devices, window management, process list and safe kill/priority, screenshots, diagnostics, settings |
| `web` | browser tabs, site search, open sites from your own list, media keys |
| `notes` | notes and plans, memory lookup, documentation search, file finder (never runs found files) |
| `voice` | switch spoken replies on/off |
| `mail` | read-only mail headers (counts, senders, subjects); the password goes to the Windows secrets store, never to settings.json |

Heavier groups, **not installed unless you choose them** (need more memory, extra programs or models; read the code first):

| Group | What it adds |
|---|---|
| `wellbeing` | proactive reminders (water, eyes, stretch, disk, temperature), app-time "pilot", optional Telegram control. Needs the core; temperature and disk rules need `system`, Telegram `/run` needs a work-mode script. The bot token comes only from the `TG_BOT_TOKEN` and `TG_CHAT_ID` environment variables or the Windows secrets store, never from files in this repository |
| `screen` | reads the screen (Windows OCR, window text via UI Automation, optional local vision model) and can click buttons in windows. Screen and window text is treated as data, never as instructions; clicks are whitelist-based and confirmed; screenshots are never sent anywhere. Extra pip packages (`winrt-*`, `uiautomation`, ...) |
| `smart` | local language-model modes (fast / code / deep), second-PC cluster, GPU modes, work-mode launcher. Needs llama.cpp or KoboldCpp and GGUF models, which are **not** included (KoboldCpp is AGPL: link only). Needs 16 GB RAM or more for comfortable use |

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

Apache-2.0 (see `LICENSE`). Alpha quality: tested on the author's Windows 10 machines. Third-party packages, models and voices keep their own licenses (see `THIRD_PARTY_LICENSES.md` in the core repository).
