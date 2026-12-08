import subprocess
import os
import json
import logging
import re
import threading
import time
from typing import Optional, Dict, Any
from config import CLAUDE_CLI_PATH, ANTHROPIC_API_KEY, USE_CLAUDE_CLI, STORAGE_DIR
from core.settings_store import load_settings, record_claude_usage, get_claude_quota_summary, reset_claude_quota_counter, save_live_claude_quota

logger = logging.getLogger("ClaudeBridge")


class ClaudeQuotaExceededError(RuntimeError):
    """Raised when the active Claude account hits its 5h/rate limit so jobs can pause & resume cleanly."""
    pass


class ClaudeUnavailableError(RuntimeError):
    """Ni le compte Claude (CLI) ni une clé API n'ont pu répondre : on arrête au lieu d'inventer un texte."""


QUOTA_KEYWORDS = ("rate limit", "usage limit", "hit your limit", "quota", "429", "limit reached", "too many requests")


class ClaudeBridge:
    """
    Bridge allowing the app to communicate with Claude using either:
    1. Claude Code CLI (authenticated with Claude Pro/Max subscription, 0 extra API cost)
    2. Anthropic API Key (if provided)
    3. Autonomous local fallback so the app always remains testable

    Also tracks live 5h quota usage and supports 1-click Claude account switching from the UI.
    """

    _last_mode: str = "unknown"
    _cached_cli_auth: Optional[bool] = None
    _cli_auth_checked_at: float = 0.0
    _cli_version_cache: Dict[str, str] = {}
    CLI_AUTH_TTL_S = 300
    _login_state: Dict[str, Any] = {"running": False, "url": "", "output": "", "done": False}

    @classmethod
    def _api_mode(cls) -> bool:
        """Clé API de l'utilisateur prioritaire si elle est choisie (ou en version publique), ou si le CLI manque."""
        from core import anthropic_api
        if not anthropic_api.has_api_key():
            return False
        try:
            from core.edition import is_public
            if is_public():
                return True
        except Exception:
            pass
        if load_settings().get("claude", {}).get("auth_mode") == "api":
            return True
        return not (USE_CLAUDE_CLI and os.path.exists(CLAUDE_CLI_PATH))

    @classmethod
    def _api_query(cls, prompt: str, system_prompt: Optional[str], action: str, model: Optional[str]) -> str:
        from core import anthropic_api
        alias = model or load_settings().get("claude", {}).get("model") or "sonnet"
        text, usage = anthropic_api.complete(prompt, system_prompt, alias)
        cls._last_mode = "anthropic_api"
        record_claude_usage(len(prompt) + len(system_prompt or ""), len(text), mode="anthropic_api", action=action,
                            canonical_model=anthropic_api.model_id(alias), **usage)
        return text

    @classmethod
    def check_status(cls, live_probe: bool = False) -> Dict[str, Any]:
        cli_exists = os.path.exists(CLAUDE_CLI_PATH)
        cli_version = ""
        cli_authenticated = False
        auth_email = ""
        message = ""

        if cli_exists:
            # `claude --version` coûte ~0,1 s et ne change qu'à la mise à jour du CLI (date du fichier)
            try:
                mtime = str(os.path.getmtime(os.path.realpath(CLAUDE_CLI_PATH)))
            except OSError:
                mtime = ""
            cli_version = cls._cli_version_cache.get(mtime, "")
            if not cli_version:
                try:
                    v_res = subprocess.run([CLAUDE_CLI_PATH, "--version"], capture_output=True, text=True, timeout=5)
                    cli_version = v_res.stdout.strip()
                    if cli_version:
                        cls._cli_version_cache = {mtime: cli_version}
                except Exception:
                    cli_version = "inconnu"

            # Fast auth check via `claude auth status` (< 1s), revérifié périodiquement
            # (une déconnexion faite hors de ClipRoll doit finir par se voir)
            stale = time.time() - cls._cli_auth_checked_at > cls.CLI_AUTH_TTL_S
            if live_probe or cls._cached_cli_auth is None or stale:
                try:
                    st_res = subprocess.run(
                        [CLAUDE_CLI_PATH, "auth", "status"],
                        capture_output=True,
                        text=True,
                        timeout=8,
                    )
                    m = re.search(r"\{[\s\S]*\}", st_res.stdout)
                    if m:
                        parsed = json.loads(m.group(0))
                        cli_authenticated = bool(parsed.get("loggedIn"))
                        auth_email = parsed.get("email") or parsed.get("accountEmail") or ""
                    else:
                        cli_authenticated = False
                except Exception:
                    cli_authenticated = False

                cls._cached_cli_auth = cli_authenticated
                cls._cli_auth_checked_at = time.time()
                if cli_authenticated:
                    message = f"Connecté à ton compte Claude Pro/Max{f' ({auth_email})' if auth_email else ''}"
                else:
                    message = "Claude Code non connecté — clique sur « Connecter un compte Claude »"
            else:
                cli_authenticated = bool(cls._cached_cli_auth)
                message = (
                    "Connecté à ton compte Claude Pro/Max"
                    if cli_authenticated
                    else "Claude Code non connecté — clique sur « Connecter un compte Claude »"
                )

        from core import anthropic_api as _aapi
        has_api_key = _aapi.has_api_key()
        if has_api_key and cls._api_mode():
            mode = "anthropic_api"
            message = "Connecté via ta clé API Anthropic"
        elif USE_CLAUDE_CLI and cli_exists and cli_authenticated:
            mode = "claude_cli"
        elif has_api_key:
            mode = "anthropic_api"
            message = "Connecté via clé API Anthropic"
        else:
            mode = "fallback"
            if not message:
                message = "Mode démo autonome"

        return {
            "mode": mode,
            "connected": mode in ("claude_cli", "anthropic_api"),
            "model": load_settings().get("claude", {}).get("model", "opus"),
            "effort": load_settings().get("claude", {}).get("effort", "medium"),
            "cli_exists": cli_exists,
            "cli_path": CLAUDE_CLI_PATH,
            "cli_version": cli_version,
            "cli_authenticated": cli_authenticated,
            "email": auth_email,
            "has_api_key": has_api_key,
            "message": message,
            "quota": get_claude_quota_summary(),
            "login_flow": dict(cls._login_state),
        }

    @classmethod
    def logout_cli(cls) -> Dict[str, Any]:
        """Disconnects current Claude CLI account so user can switch to another Claude Pro/Max account."""
        if not os.path.exists(CLAUDE_CLI_PATH):
            return {"ok": False, "message": "Claude CLI introuvable"}
        subprocess.run([CLAUDE_CLI_PATH, "auth", "logout"], capture_output=True, text=True, timeout=15)
        cls._cached_cli_auth = False
        reset_claude_quota_counter()
        return {"ok": True, "message": "Compte Claude déconnecté et compteur de quota réinitialisé."}

    @classmethod
    def start_login_cli(cls) -> Dict[str, Any]:
        """
        Triggers `claude auth login` in the background (opens the Mac browser for OAuth)
        and captures any authorization URL printed to stdout/stderr.
        """
        if not os.path.exists(CLAUDE_CLI_PATH):
            return {"ok": False, "message": "Claude CLI introuvable"}

        cls._login_state = {"running": True, "url": "", "output": "Ouverture de la page de connexion Anthropic...", "done": False}

        def _worker():
            try:
                proc = subprocess.Popen(
                    [CLAUDE_CLI_PATH, "auth", "login"],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                )
                lines = []
                if proc.stdout:
                    for line in proc.stdout:
                        clean = line.strip()
                        if clean:
                            lines.append(clean)
                            url_m = re.search(r"https://[^\s]+", clean)
                            if url_m:
                                cls._login_state["url"] = url_m.group(0)
                            cls._login_state["output"] = "\n".join(lines[-5:])
                proc.wait(timeout=180)
                cls._login_state["running"] = False
                cls._login_state["done"] = True
                cls._cached_cli_auth = None
                reset_claude_quota_counter()
            except Exception as e:
                cls._login_state["running"] = False
                cls._login_state["output"] = f"Erreur login : {e}"

        threading.Thread(target=_worker, daemon=True).start()
        return {"ok": True, "message": "Connexion Claude lancée — valide dans ton navigateur !", "login_flow": cls._login_state}

    @classmethod
    def sync_real_quota(cls) -> Dict[str, Any]:
        """
        Queries Claude CLI with --output-format stream-json --verbose on Haiku (ultra-cheap)
        to capture the REAL server-side Anthropic 5h & 7d utilization (`rate_limit_event`).
        """
        if not os.path.exists(CLAUDE_CLI_PATH):
            return get_claude_quota_summary()
        try:
            res = subprocess.run(
                [CLAUDE_CLI_PATH, "-p", "OK", "--output-format", "stream-json", "--verbose", "--no-session-persistence", "--model", "haiku"],
                capture_output=True,
                text=True,
                timeout=25,
            )
            for line in res.stdout.splitlines():
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                    if ev.get("type") == "rate_limit_event" and ev.get("rate_limit_info"):
                        save_live_claude_quota(ev["rate_limit_info"])
                except Exception:
                    continue
        except Exception as e:
            logger.warning(f"sync_real_quota error: {e}")
        return get_claude_quota_summary()

    @classmethod
    def query(
        cls,
        prompt: str,
        system_prompt: Optional[str] = None,
        action: str = "agent_query",
        model: Optional[str] = None,
    ) -> str:
        total_in = len(prompt) + len(system_prompt or "")

        # 0. Clé API de l'utilisateur, quand c'est le mode choisi
        if cls._api_mode():
            return cls._api_query(prompt, system_prompt, action, model)

        failure = ""
        # 1. Try Claude CLI first if enabled
        if USE_CLAUDE_CLI and os.path.exists(CLAUDE_CLI_PATH):
            try:
                c_cfg = load_settings().get("claude", {})
                chosen_model = (model or c_cfg.get("model", "opus")).strip().lower()
                if chosen_model not in ("opus", "sonnet", "haiku"):
                    chosen_model = c_cfg.get("model", "opus")
                chosen_effort = c_cfg.get("effort", "medium")
                sandbox_dir = STORAGE_DIR / "_claude_sandbox"
                sandbox_dir.mkdir(parents=True, exist_ok=True)
                cmd = [
                    CLAUDE_CLI_PATH, "-p", prompt,
                    "--output-format", "stream-json",
                    "--verbose",
                    "--no-session-persistence",
                    "--tools", "",
                    "--strict-mcp-config",
                    "--model", chosen_model,
                    "--effort", chosen_effort,
                ]
                if system_prompt:
                    cmd.extend(["--system-prompt", system_prompt])

                result = subprocess.run(cmd, capture_output=True, text=True, timeout=240, cwd=str(sandbox_dir))
                combined_err = (result.stderr + "\n" + result.stdout).strip()
                if result.returncode == 0 and result.stdout.strip() and "Not logged in" not in result.stdout:
                    cls._last_mode = "claude_cli"
                    cls._cached_cli_auth = True
                    out_txt = ""
                    real_cost = 0.0
                    in_tok = 0
                    out_tok = 0
                    cache_tok = 0
                    canon_model = chosen_model
                    cli_error = ""

                    for line in result.stdout.splitlines():
                        line = line.strip()
                        if not line.startswith("{"):
                            continue
                        try:
                            ev = json.loads(line)
                            if ev.get("type") == "rate_limit_event" and ev.get("rate_limit_info"):
                                save_live_claude_quota(ev["rate_limit_info"])
                            elif ev.get("type") == "result" and "result" in ev:
                                if ev.get("is_error"):
                                    # message d'erreur de la CLI, pas une réponse : traité plus bas
                                    cli_error = str(ev.get("result") or "")[:200]
                                    continue
                                out_txt = str(ev.get("result") or "").strip()
                                real_cost = float(ev.get("total_cost_usd") or 0.0)
                                u = ev.get("usage") or {}
                                in_tok = int(u.get("input_tokens") or 0)
                                out_tok = int(u.get("output_tokens") or 0)
                                cache_tok = int(u.get("cache_creation_input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0)
                                mu = ev.get("modelUsage") or {}
                                if mu:
                                    canon_model = next(iter(mu.keys()), chosen_model)
                        except Exception:
                            continue

                    if not out_txt and cli_error:
                        if any(k in cli_error.lower() for k in QUOTA_KEYWORDS):
                            raise ClaudeQuotaExceededError(f"Quota Claude atteint : {cli_error}")
                        raise RuntimeError(f"Claude a répondu par une erreur : {cli_error}")
                    if not out_txt:
                        out_txt = result.stdout.strip()

                    record_claude_usage(
                        total_in,
                        len(out_txt),
                        mode="claude_cli",
                        action=action,
                        cost_usd=real_cost,
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        cache_tokens=cache_tok,
                        canonical_model=canon_model,
                    )
                    return out_txt
                else:
                    low_err = combined_err.lower()
                    if any(k in low_err for k in QUOTA_KEYWORDS):
                        raise ClaudeQuotaExceededError(f"Quota Claude atteint : {combined_err[:180]}")
                    if "not logged in" in low_err or "please run /login" in low_err:
                        cls._cached_cli_auth = False
                        failure = "ton compte Claude n'est pas connecté"
                        logger.warning("Claude CLI non connecté.")
                    else:
                        failure = f"Claude a répondu par une erreur ({combined_err[:160]})"
                        logger.warning(f"Claude CLI error: {combined_err[:200]}")
            except ClaudeQuotaExceededError:
                raise
            except Exception as e:
                failure = f"Claude n'a pas répondu ({str(e)[:160]})"
                logger.warning(f"Claude CLI execution failed: {e}")
        else:
            failure = "Claude n'est pas installé sur cet ordinateur"

        # 2. Repli : clé API de l'utilisateur (ou ANTHROPIC_API_KEY)
        from core import anthropic_api as _aapi
        if _aapi.has_api_key():
            try:
                return cls._api_query(prompt, system_prompt, action, model)
            except Exception as e:
                failure = f"la clé API Anthropic a échoué ({str(e)[:160]})"
                logger.error(f"Anthropic API request failed: {e}")

        # 3. Texte de démonstration : réservé aux tests (CLIPOA_DEMO_FALLBACK=1). Avant, il était renvoyé en
        #    silence : une vidéo (et la nuit, le Pilote auto) se fabriquait avec un script générique
        #    « Le secret derrière… » et une validation qualité inventée « 9/10 VALIDE ».
        if os.getenv("CLIPOA_DEMO_FALLBACK") == "1":
            cls._last_mode = "fallback"
            logger.warning("Mode démo autonome actif.")
            return cls._generate_fallback(prompt, system_prompt or "")
        cls._last_mode = "unavailable"
        raise ClaudeUnavailableError(
            f"Impossible d'écrire avec l'IA : {failure or 'Claude ne répond pas'}. "
            "Connecte ton compte Claude dans Connexions (ou ajoute ta clé API), puis relance."
        )

    @classmethod
    def query_with_images(
        cls,
        prompt: str,
        image_paths: list,
        action: str = "vision",
        model: Optional[str] = None,
        timeout: int = 420,
    ) -> str:
        """
        Fait regarder des images à Claude (CLI) : les images sont copiées dans un dossier isolé et SEUL
        l'outil « Read » est autorisé (aucune commande, aucun MCP, aucun autre fichier).
        """
        import shutil
        import uuid as _uuid
        if cls._api_mode():
            from core import anthropic_api
            alias = model or load_settings().get("claude", {}).get("model") or "sonnet"
            text, usage = anthropic_api.complete_with_images(prompt, [str(p) for p in image_paths], alias, timeout=timeout)
            record_claude_usage(len(prompt), len(text), mode="anthropic_api", action=action,
                                canonical_model=anthropic_api.model_id(alias), **usage)
            return text
        if not (USE_CLAUDE_CLI and os.path.exists(CLAUDE_CLI_PATH)):
            raise RuntimeError("Claude CLI indisponible pour l'analyse d'images.")
        c_cfg = load_settings().get("claude", {})
        chosen_model = (model or c_cfg.get("model", "opus")).strip().lower()
        if chosen_model not in ("opus", "sonnet", "haiku"):
            chosen_model = c_cfg.get("model", "opus")
        vis_dir = STORAGE_DIR / "_claude_vision" / _uuid.uuid4().hex[:10]
        vis_dir.mkdir(parents=True, exist_ok=True)
        names = []
        try:
            for i, src in enumerate(image_paths):
                name = f"image_{i + 1}{os.path.splitext(str(src))[1] or '.jpg'}"
                shutil.copyfile(str(src), str(vis_dir / name))
                names.append(name)
            full_prompt = (
                f"Les images à regarder sont dans le dossier courant : {', '.join(names)}. "
                "Ouvre-les TOUTES avec l'outil Read avant de répondre.\n\n" + prompt
            )
            cmd = [
                CLAUDE_CLI_PATH, "-p", full_prompt,
                "--output-format", "stream-json", "--verbose",
                "--no-session-persistence",
                "--tools", "Read",
                "--allowedTools", "Read",
                "--strict-mcp-config",
                "--model", chosen_model,
            ]
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=str(vis_dir))
            combined = (result.stderr + "\n" + result.stdout)
            if any(k in combined.lower() for k in QUOTA_KEYWORDS) and result.returncode != 0:
                raise ClaudeQuotaExceededError(f"Quota Claude atteint : {combined[:180]}")
            out_txt = ""
            for line in result.stdout.splitlines():
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                if ev.get("type") == "rate_limit_event" and ev.get("rate_limit_info"):
                    save_live_claude_quota(ev["rate_limit_info"])
                elif ev.get("type") == "result" and "result" in ev:
                    out_txt = str(ev.get("result") or "").strip()
                    u = ev.get("usage") or {}
                    record_claude_usage(
                        len(full_prompt), len(out_txt), mode="claude_cli", action=action,
                        cost_usd=float(ev.get("total_cost_usd") or 0.0),
                        input_tokens=int(u.get("input_tokens") or 0), output_tokens=int(u.get("output_tokens") or 0),
                        cache_tokens=int(u.get("cache_creation_input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0),
                        canonical_model=chosen_model,
                    )
            if not out_txt:
                raise RuntimeError(f"Claude n'a pas répondu à l'analyse d'images : {combined[-300:]}")
            return out_txt
        finally:
            shutil.rmtree(str(vis_dir), ignore_errors=True)

    @classmethod
    def stream_query(
        cls,
        prompt: str,
        system_prompt: Optional[str] = None,
        action: str = "agent_stream",
        model: Optional[str] = None,
        timeout: int = 240,
    ):
        """
        Streame la réponse de Claude CLI en direct (`text_delta`) pour une latence quasi-instantanée
        identique à l'app native.
        """
        if cls._api_mode():
            from core import anthropic_api
            alias = model or load_settings().get("claude", {}).get("model") or "sonnet"
            usage: Dict[str, int] = {}
            parts = []
            for chunk in anthropic_api.stream(prompt, system_prompt, alias, usage_out=usage):
                parts.append(chunk)
                yield chunk
            record_claude_usage(len(prompt) + len(system_prompt or ""), len("".join(parts)), mode="anthropic_api",
                                action=action, canonical_model=anthropic_api.model_id(alias), **usage)
            return
        if not (USE_CLAUDE_CLI and os.path.exists(CLAUDE_CLI_PATH)):
            yield cls.query(prompt, system_prompt=system_prompt, action=action, model=model)
            return

        c_cfg = load_settings().get("claude", {})
        chosen_model = (model or c_cfg.get("model", "opus")).strip().lower()
        if chosen_model not in ("opus", "sonnet", "haiku"):
            chosen_model = c_cfg.get("model", "opus")
        chosen_effort = c_cfg.get("effort", "medium")
        sandbox_dir = STORAGE_DIR / "_claude_sandbox"
        sandbox_dir.mkdir(parents=True, exist_ok=True)

        cmd = [
            CLAUDE_CLI_PATH, "-p", prompt,
            "--output-format", "stream-json",
            "--verbose",
            "--include-partial-messages",
            "--no-session-persistence",
            "--tools", "",
            "--strict-mcp-config",
            "--model", chosen_model,
            "--effort", chosen_effort,
        ]
        if system_prompt:
            cmd.extend(["--system-prompt", system_prompt])

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
            cwd=str(sandbox_dir),
        )
        chunks = []
        real_cost = 0.0
        in_tok = 0
        out_tok = 0
        cache_tok = 0
        canon_model = chosen_model
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line or not line.startswith("{"):
                    continue
                try:
                    ev = json.loads(line)
                except Exception:
                    continue
                et = ev.get("type")
                if et == "rate_limit_event" and ev.get("rate_limit_info"):
                    save_live_claude_quota(ev["rate_limit_info"])
                elif et == "stream_event":
                    se = ev.get("event") or {}
                    if se.get("type") == "content_block_delta":
                        delta = (se.get("delta") or {}).get("text") or ""
                        if delta:
                            chunks.append(delta)
                            yield delta
                elif et == "result":
                    if ev.get("is_error") and not chunks:
                        # Erreur renvoyée par la CLI (« Not logged in · Please run /login », quota…) :
                        # ne jamais la streamer comme si c'était le script écrit par l'IA.
                        err_txt = str(ev.get("result") or ev.get("subtype") or "erreur inconnue")[:200]
                        low = err_txt.lower()
                        if any(k in low for k in QUOTA_KEYWORDS):
                            raise ClaudeQuotaExceededError(f"Quota Claude atteint : {err_txt}")
                        if "not logged in" in low or "please run /login" in low or "invalid api key" in low:
                            cls._cached_cli_auth = False
                            raise ClaudeUnavailableError(
                                "Impossible d'écrire avec l'IA : ton compte Claude n'est pas connecté. "
                                "Connecte ton compte Claude dans Connexions (ou ajoute ta clé API), puis relance.")
                        raise RuntimeError(f"Erreur Claude CLI : {err_txt}")
                    real_cost = float(ev.get("total_cost_usd") or 0.0)
                    u = ev.get("usage") or {}
                    in_tok = int(u.get("input_tokens") or 0)
                    out_tok = int(u.get("output_tokens") or 0)
                    cache_tok = int(u.get("cache_creation_input_tokens") or 0) + int(u.get("cache_read_input_tokens") or 0)
                    mu = ev.get("modelUsage") or {}
                    if mu:
                        canon_model = next(iter(mu.keys()), chosen_model)
                    if not chunks and ev.get("result"):
                        txt = str(ev["result"])
                        chunks.append(txt)
                        yield txt
            proc.wait(timeout=15)
            out_txt = "".join(chunks)
            if not out_txt and proc.returncode != 0:
                err_txt = (proc.stderr.read() if proc.stderr else "")[:200]
                if any(k in err_txt.lower() for k in QUOTA_KEYWORDS):
                    raise ClaudeQuotaExceededError(f"Quota Claude atteint : {err_txt}")
                raise RuntimeError(f"Erreur Claude CLI : {err_txt or proc.returncode}")
            record_claude_usage(
                len(prompt) + len(system_prompt or ""),
                len(out_txt),
                mode="claude_cli",
                action=action,
                cost_usd=real_cost,
                input_tokens=in_tok,
                output_tokens=out_tok,
                cache_tokens=cache_tok,
                canonical_model=canon_model,
            )
        finally:
            if proc.poll() is None:
                try:
                    proc.kill()
                except Exception:
                    pass

    @classmethod
    def _generate_fallback(cls, prompt: str, system_prompt: str = "") -> str:
        sys_head = system_prompt.strip().lower()[:140]
        p_low = prompt.lower()

        if "tu es le monteur" in sys_head or "moments viraux" in p_low:
            matches = re.findall(r"\[(\d+\.?\d*)s\s*-\s*(\d+\.?\d*)s\]", prompt)
            max_t = float(matches[-1][1]) if matches else 60.0
            clip_len = min(40.0, max(15.0, max_t / 3.0))
            clips = []
            for idx in range(3):
                start = round(idx * clip_len, 2)
                if start >= max_t - 5:
                    break
                end = round(min(max_t, start + clip_len), 2)
                clips.append({
                    "start_sec": start,
                    "end_sec": end,
                    "title": f"Extrait viral #{idx + 1}",
                    "hook_screen_text": f"LE SECRET #{idx + 1}",
                    "viral_score": round(9.1 - idx * 0.3, 1),
                    "reason": "Passage autonome à fort potentiel de rétention."
                })
            return json.dumps({"clips": clips}, ensure_ascii=False)

        if "tu es le stratège" in sys_head or "lundi au vendredi" in p_low:
            niche = "ta thématique"
            for line in prompt.splitlines():
                if "niche" in line.lower() or "thématique" in line.lower():
                    niche = line.split(":", 1)[-1].strip() or niche
                    break
            plan = {
                "semaine": [
                    {"jour": "Lundi", "angle": "Le choc", "titre": f"L'erreur n°1 en {niche} que 90% font encore", "promesse": "Éviter le piège le plus coûteux"},
                    {"jour": "Mardi", "angle": "Histoire", "titre": f"Comment un déclic en {niche} a tout changé en 30 jours", "promesse": "Preuve concrète et émotion"},
                    {"jour": "Mercredi", "angle": "Guide pratique", "titre": f"La méthode en 3 étapes pour maîtriser {niche}", "promesse": "Plan actionnable à sauvegarder"},
                    {"jour": "Jeudi", "angle": "Mythe démonté", "titre": f"Non, tu n'as pas besoin de ça pour réussir en {niche}", "promesse": "Créer le débat en commentaires"},
                    {"jour": "Vendredi", "angle": "Vision", "titre": f"Ce qui va exploser en {niche} dans les 6 prochains mois", "promesse": "Prendre de l'avance sur la tendance"},
                ]
            }
            return json.dumps(plan, ensure_ascii=False)

        if "tu es le contrôle" in sys_head or "évalue ce script" in p_low:
            return json.dumps({
                "score_global": "9.0/10",
                "decision": "VALIDE",
                "points_forts": ["Accroche directe avec arrêt du scroll", "Rythme oral court et percutant"],
                "points_faibles": ["Vérifier le rythme sur les 3 premières secondes"]
            }, ensure_ascii=False)

        if "tu es le cloneur" in sys_head or "recette de ce short" in p_low:
            return json.dumps({
                "hook_formula": "Arrête tout : [ERREUR_COMMUNE] te coûte [CONSÉQUENCE]",
                "narrative_arc": ["Choc initial (0-3s)", "Révélation du piège (3-18s)", "Solution en 1 règle (18-40s)", "Appel à l'action (40-50s)"],
                "visual_cues": ["Texte hook centré", "Sous-titres mot-par-mot contrastés", "Rythme rapide"],
                "ending_technique": "Question ouverte pour déclencher les commentaires",
                "reusable_template": "Hook choc -> Constat -> Règle clé -> CTA commentaire"
            }, ensure_ascii=False)

        sujet = "ce sujet"
        for line in prompt.splitlines():
            if "sujet" in line.lower() or "topic" in line.lower():
                sujet = line.split(":", 1)[-1].strip() or sujet
                break

        return json.dumps({
            "title": f"Le secret derrière {sujet[:42]}",
            "hook_spoken": f"Tu ne vas pas croire ce qui se cache vraiment derrière {sujet[:40]}.",
            "hook_screen_text": "LE VRAI SECRET...",
            "full_spoken_script": (
                f"Presque tout le monde passe à côté de ce détail sur {sujet}. "
                "En surface, tout semble normal, mais un mécanisme caché change complètement la donne. "
                "Dès que tu comprends cette règle simple, tu ne regardes plus jamais le sujet de la même façon. "
                "Tu l'avais remarqué ? Commente OUI ou NON."
            ),
            "social_caption": f"Ce que presque personne ne remarque sur {sujet} #shorts #storytelling #createur #video"
        }, ensure_ascii=False)
