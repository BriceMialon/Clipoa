# CLAUDE.md — ClipRoll

Règles de relais avec Antigravity (branches, PR, `docs/HANDOFF.md`, décisions réservées à Brice) : voir `AGENTS.md`.

@AGENTS.md

## Commandes
- Dossier principal : `/Users/brice/.gemini/antigravity/scratch/shortcrew_clone` (le seul qui a `storage/`, donc les clés API et les comptes).
- Tests d'un module : `./venv/bin/python -m unittest tests.test_<module>`
- Suite complète : `./venv/bin/python -m unittest discover -s tests`
- Redémarrer l'app sur `localhost:8080` (logs dans `/tmp/clipoa_server.log`) :
  ```bash
  lsof -ti :8080 | xargs kill -9 2>/dev/null || true
  nohup ./venv/bin/python app.py > /tmp/clipoa_server.log 2>&1 &
  sleep 3 && curl -s -o /dev/null -w "HTTP %{http_code}\n" http://127.0.0.1:8080/
  ```

## Pièges
- Python 3.9 : pas de backslash dans une expression `{...}` de f-string.
- Blender 5.3 (`/Applications/Blender.app/Contents/MacOS/Blender`) : `image_settings.media_type = 'VIDEO'` avant `file_format = 'FFMPEG'`. Rendu multi-plans en `BLENDER_WORKBENCH` 540×960 @ 12 fps pour rester sous le timeout.
- Claude CLI (`~/.local/bin/claude`) est appelé dans le bac à sable vide `storage/_claude_sandbox` avec `--tools "" --strict-mcp-config` et `stream-json` (`core/claude_bridge.py`).
- `storage/` n'est pas dans Git : ne jamais écraser `storage/settings.json` (clés API) ni `storage/social_accounts.json` (OAuth). Bloqué aussi par `.claude/settings.json`.
- Marque visible = ClipRoll, mais les identifiants techniques restent `clipoa` (`CLIPOA_*`, `~/Library/Clipoa`, `~/.clipoa`, clés localStorage, Workers). Logos de `static/logos/` : ne pas les recolorer.

## Décisions qui ne se lisent pas dans le code
- Distribution : rendu en local chez chaque utilisateur (Mac puis Windows), chacun branche sa propre IA (clé API Anthropic par défaut), licence signée + relais OAuth réservé aux clients. Plan : https://claude.ai/artifact/5yjk1RkhEWqRjMJRFogR3E
- Édition publique (`CLIPOA_EDITION=public`, `core/edition.py`) : toute nouvelle fonction risquée (CGU, code exécuté, données de tiers) doit y être rattachée.
- Le code bpy écrit par l'IA passe toujours par `core/code_guard.py` avant Blender.
- Portable : pas de chemin ni de nom perso dans le code (chemins relatifs à `BASE_DIR`), pas de nouveau `.command` ni d'AppleScript (portage Windows prévu).
- Le détail des nouveautés va dans `docs/HISTORIQUE.md`, pas ici.
