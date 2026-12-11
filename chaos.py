"""Chaos: a small, local-first Windows command assistant prototype."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent
ASSET_ROOT = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
CONFIG = ROOT / "config.json"
USER_DATA = Path(os.environ.get("APPDATA", str(Path.home()))) / "Chaos"
LEARNED_ALIASES = USER_DATA / "learned_aliases.json"
_START_APPS: list[dict] | None = None
_START_MENU_SHORTCUTS: list[Path] | None = None
_WHISPER_MODEL = None
_LAST_APP_REQUEST = ""
WAKE_PHRASES = ("hey chaos", "okay chaos", "let's cause chaos")
WAKE_PHRASE_ALIASES = ("hey gayos", "okay gayos", "hey gas", "okay gas")


def load_config() -> dict:
    for path in (CONFIG, ASSET_ROOT / "config.json"):
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
    return {"apps": {}, "projects": {}}


def clean_name(value: str) -> str:
    value = re.sub(r"\s+", " ", value.strip())
    return value.strip(" \t\r\n\"'“”‘’.,!?;:…")


def wake_phrase_detected(text: str) -> bool:
    """Recognize only Chaos's wake phrases from a constrained local transcript."""
    compact = re.sub(r"[^a-z0-9]", "", str(text).casefold())
    phrases = (*WAKE_PHRASES, *WAKE_PHRASE_ALIASES)
    return any(re.sub(r"[^a-z0-9]", "", phrase) in compact for phrase in phrases)


def load_learned_aliases() -> dict[str, str]:
    try:
        aliases = json.loads(LEARNED_ALIASES.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if not isinstance(aliases, dict):
        return {}
    return {clean_name(str(alias)): clean_name(str(target))
            for alias, target in aliases.items()
            if clean_name(str(alias)) and clean_name(str(target))}


def save_learned_alias(alias: str, target: str) -> None:
    aliases = load_learned_aliases()
    aliases[clean_name(alias)] = clean_name(target)
    LEARNED_ALIASES.parent.mkdir(parents=True, exist_ok=True)
    LEARNED_ALIASES.write_text(
        json.dumps(aliases, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def learned_alias_target(value: str) -> str | None:
    """Resolve an exact or close user-taught app name from local memory."""
    wanted = re.sub(r"[^a-z0-9]", "", clean_name(value).casefold())
    if len(wanted) < 4:
        return None
    candidates = []
    for alias, target in load_learned_aliases().items():
        normalized = re.sub(r"[^a-z0-9]", "", alias.casefold())
        score = SequenceMatcher(None, wanted, normalized).ratio()
        if wanted == normalized or (len(normalized) >= 4 and score >= 0.78):
            candidates.append((score, target))
    candidates.sort(reverse=True)
    if not candidates:
        return None
    equally_close = {target for score, target in candidates if candidates[0][0] - score < 0.06}
    if len(equally_close) > 1:
        return None
    return candidates[0][1]


def closest_app_name(value: str, names: list[str]) -> tuple[str | None, list[str]]:
    """Rank app-name candidates by spelling similarity without a model call."""
    wanted = re.sub(r"[^a-z0-9]", "", clean_name(value).casefold())
    # Very short words create too many accidental matches (for example, "AI").
    if len(wanted) < 4:
        return None, []

    scores: dict[str, float] = {}
    for name in names:
        label = clean_name(name)
        normalized = re.sub(r"[^a-z0-9]", "", label.casefold())
        if not normalized:
            continue
        word_forms = re.findall(r"[a-z0-9]+", label.casefold())
        score = max(
            SequenceMatcher(None, wanted, form, autojunk=False).ratio()
            for form in (normalized, *word_forms)
        )
        current = scores.get(label)
        if current is None or score > current:
            scores[label] = score

    if not scores:
        return None, []
    ranked = sorted(scores.items(), key=lambda item: item[1], reverse=True)
    threshold = 0.84 if len(wanted) <= 5 else 0.76
    if ranked[0][1] < threshold:
        return None, []
    close = [label for label, score in ranked if ranked[0][1] - score < 0.07]
    if len(close) > 1:
        return None, close
    return ranked[0][0], []


def open_target(name: str, config: dict) -> str:
    """Open a configured app/project by name, or a path supplied by the user."""
    name = clean_name(name)
    # ASR often appends sentence punctuation or a short closing phrase to an
    # app name (for example, "Claude. That's it."). Try the text before a
    # sentence boundary when matching configured names, while retaining the
    # full original text for paths and the unknown-name message.
    candidates = [name]
    boundary = re.search(
        r"[.!?,;:](?=\s)|\b(?:there is|it is|i mean)\b",
        name,
        re.I,
    )
    if boundary:
        first_phrase = clean_name(name[:boundary.start()])
        if first_phrase and first_phrase.casefold() != name.casefold():
            candidates.append(first_phrase)

    app_aliases = {
        clean_name(alias).casefold(): clean_name(target).casefold()
        for alias, target in config.get("app_aliases", {}).items()
    }
    native_apps = {
        clean_name(app).casefold(): clean_name(app)
        for app in config.get("native_apps", [])
    }
    learned = learned_alias_target(name)
    if learned:
        app_aliases[clean_name(name).casefold()] = clean_name(learned).casefold()
    for candidate in candidates:
        key = candidate.casefold()
        key = app_aliases.get(key, key)
        if key in native_apps:
            native_name = native_apps[key]
            native_target = find_start_menu_app(native_name)
            if native_target:
                return launch_start_menu_app(native_target)
            executable = resolve_windows_command(native_name)
            if executable:
                return launch(str(executable))
            return (f'I could not resolve the {native_name} desktop launcher from Windows app entries or shortcuts. '
                    "I did not open its website.")
        for group in ("apps", "projects"):
            entries = config.get(group, {})
            for label, target in entries.items():
                if clean_name(label).casefold() == key:
                    if group == "apps":
                        installed_target = find_start_menu_app(label)
                        if installed_target:
                            return launch_start_menu_app(installed_target)
                    return launch(target)

    path_candidate = Path(os.path.expandvars(os.path.expanduser(name)))
    if path_candidate.exists():
        return launch(str(path_candidate))
    for candidate in candidates:
        installed = find_start_menu_app(candidate)
        if installed:
            return launch_start_menu_app(installed)
    for candidate in candidates:
        executable = resolve_windows_command(candidate)
        if executable:
            return launch(str(executable))
    available_names = (
        list(config.get("apps", {}))
        + list(config.get("native_apps", []))
        + list(config.get("projects", {}))
    )
    available_names.extend(installed_app_names())
    for candidate in candidates:
        closest, ambiguous = closest_app_name(candidate, available_names)
        if ambiguous:
            return (f'I found several apps close to “{candidate}”: {", ".join(ambiguous[:5])}. '
                    "Please say the full app name.")
        if closest:
            native_name = next(
                (app for app in native_apps.values() if app.casefold() == closest.casefold()),
                None,
            )
            if native_name:
                native_target = find_start_menu_app(native_name)
                if native_target:
                    return launch_start_menu_app(native_target)
                executable = resolve_windows_command(native_name)
                if executable:
                    return launch(str(executable))
                return (f'I could not resolve the {native_name} desktop launcher from Windows app entries or shortcuts. '
                        "I did not open its website.")
            for group in ("apps", "projects"):
                for label, target in config.get(group, {}).items():
                    if clean_name(label).casefold() == closest.casefold():
                        if group == "apps":
                            installed_target = find_start_menu_app(label)
                            if installed_target:
                                return launch_start_menu_app(installed_target)
                        return launch(target)
            installed = find_start_menu_app(closest)
            if installed:
                return launch_start_menu_app(installed)
    return (f'I don’t know “{name}” yet. Add it under apps or projects in config.json, '
            "or provide its full path.")


def resolve_windows_command(name: str) -> Path | None:
    """Find a plain executable by command name, including Windows System32 apps."""
    name = clean_name(name)
    compact_name = re.sub(r"\s+", "", name)
    if not re.fullmatch(r"[a-z0-9_.+-]+", compact_name, flags=re.I):
        return None
    candidates = [compact_name]
    if not Path(compact_name).suffix:
        candidates.append(compact_name + ".exe")
    for candidate in candidates:
        located = shutil.which(candidate)
        if located:
            return Path(located)
    system32 = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32"
    for candidate in candidates:
        path = system32 / candidate
        if path.is_file():
            return path
    return None


def find_folder(name: str, drive: str | None, config: dict) -> str:
    """Search user-configured roots for a folder by display name."""
    aliases = {
        clean_name(alias).casefold(): clean_name(target)
        for alias, target in config.get("folder_aliases", {}).items()
    }
    name = aliases.get(clean_name(name).casefold(), clean_name(name))
    # Downloads is a conventional Windows known folder. Prefer the signed-in
    # user's own location over a recursive search that also finds other users'
    # and apps' folders with the same name.
    wanted = re.sub(r"[^a-z0-9]", "", name.casefold())
    if wanted in {"download", "downloads"}:
        user_downloads = Path.home() / "Downloads"
        if user_downloads.is_dir() and (
            not drive or user_downloads.drive[:1].casefold() == drive.casefold()
        ):
            try:
                os.startfile(str(user_downloads))
                return f"Opening {user_downloads.name} in File Explorer."
            except (OSError, ValueError) as exc:
                return f"Could not open folder {user_downloads}: {exc}"
    roots = [Path(os.path.expandvars(os.path.expanduser(p)))
             for p in config.get("folder_search_roots", [])]
    if drive:
        roots = [Path(f"{drive.upper()}:\\")] + [p for p in roots if p.drive[:1].upper() == drive.upper()]
    hits: list[Path] = []
    skip = {"$recycle.bin", "system volume information", "windows", "program files",
            "program files (x86)", "programdata", "appdata", ".git", "node_modules"}

    for root in dict.fromkeys(roots):
        if not root.is_dir():
            continue
        root_name = re.sub(r"[^a-z0-9]", "", root.name.casefold())
        if root_name == wanted:
            hits.append(root)
        try:
            for current, dirs, _files in os.walk(root, onerror=lambda _error: None):
                current_path = Path(current)
                depth = len(current_path.relative_to(root).parts)
                dirs[:] = [d for d in dirs if d.casefold() not in skip and not d.startswith(".")]
                if depth >= 5:
                    dirs[:] = []
                for folder in dirs:
                    normalized = re.sub(r"[^a-z0-9]", "", folder.casefold())
                    if normalized == wanted or (len(wanted) >= 5 and wanted in normalized):
                        hits.append(current_path / folder)
                        if len(hits) >= 6:
                            break
                if len(hits) >= 6:
                    break
        except (OSError, ValueError):
            continue

    # Deduplicate roots that overlap, then prefer exact name matches.
    hits = list(dict.fromkeys(path.resolve() for path in hits))
    exact = [p for p in hits if re.sub(r"[^a-z0-9]", "", p.name.casefold()) == wanted]
    hits = exact or hits
    if not hits:
        where = f" on {drive.upper()} drive" if drive else " in your search folders"
        return f'I couldn’t find a folder named “{name}”{where}. You can add a search location in config.json.'
    if len(hits) > 1:
        options = "\n".join(f"  {i}. {path}" for i, path in enumerate(hits[:5], 1))
        return f'I found more than one folder named like “{name}”. Add its drive/location to the command or config:\n{options}'
    try:
        os.startfile(str(hits[0]))
    except (OSError, ValueError) as exc:
        return f"Could not open folder {hits[0]}: {exc}"
    return f"Opening folder {hits[0].name} in File Explorer."


def extract_folder_choices(message: str) -> list[str]:
    """Read numbered paths from find_folder's ambiguity response."""
    choices = []
    for line in message.splitlines():
        match = re.match(r"\s*(\d+)\.\s+(.+?)\s*$", line)
        if match and int(match.group(1)) == len(choices) + 1:
            choices.append(match.group(2))
    return choices


def folder_choice_index(reply: str, choice_count: int) -> int | None:
    """Return a zero-based numbered/ordinal folder selection, if unambiguous."""
    normalized = clean_name(reply).casefold()
    match = re.fullmatch(r"(?:number|option)?\s*(\d+)", normalized)
    if match:
        index = int(match.group(1)) - 1
        return index if 0 <= index < choice_count else None
    ordinals = {
        "first": 0, "the first one": 0, "first one": 0,
        "second": 1, "the second one": 1, "second one": 1,
        "third": 2, "the third one": 2, "third one": 2,
        "fourth": 3, "the fourth one": 3, "fourth one": 3,
        "fifth": 4, "the fifth one": 4, "fifth one": 4,
    }
    index = ordinals.get(normalized)
    return index if index is not None and index < choice_count else None


def launch(target: str) -> str:
    target = os.path.expandvars(os.path.expanduser(target))
    try:
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target):
            os.startfile(target)  # Windows URL/app protocol handler
        elif Path(target).exists():
            path = Path(target).resolve()
            if path.is_file() and path.suffix.casefold() == ".exe":
                subprocess.Popen([str(path)], cwd=str(path.parent), shell=False)
            else:
                os.startfile(str(path))
            return f"Opening {path}."
        else:
            app_id = find_start_menu_shortcut(target) or find_start_menu_app(target) or shutil.which(target)
            if not app_id:
                return (f"I couldn’t find an installed app named “{target}”. "
                        "Check its name in the Windows Start menu or add its full path to config.json.")
            if Path(app_id).is_file():
                os.startfile(app_id)
            else:
                os.startfile(f"shell:AppsFolder\\{app_id}")
        return f"Opening {target}."
    except (OSError, ValueError) as exc:
        return f"Could not open {target}: {exc}"


def launch_start_menu_app(target: str) -> str:
    """Launch a resolved shortcut or AppsFolder ID without resolving it twice."""
    path = Path(target)
    if path.is_file():
        return launch(str(path))
    return launch(f"shell:AppsFolder\\{target}")


def open_website(value: str) -> str:
    """Open a model-selected public website only through HTTP or HTTPS."""
    from urllib.parse import urlsplit

    value = clean_name(value)
    if not value or any(char.isspace() for char in value):
        return "Tell me the website name or address you want to open."
    url = value if re.match(r"^https?://", value, re.I) else f"https://{value}"
    try:
        parsed = urlsplit(url)
        if (parsed.scheme.casefold() not in {"http", "https"}
                or not parsed.hostname or parsed.username or parsed.password):
            return "I can only open a regular HTTP or HTTPS website address."
        _ = parsed.port  # Reject malformed ports before passing the URL to Windows.
    except ValueError:
        return "That website address does not look valid."
    return launch(url)


def installed_app_names() -> list[str]:
    """Return names from Start menu registrations and user-visible shortcuts."""
    global _START_APPS
    if _START_APPS is None:
        try:
            result = subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress"],
                capture_output=True, text=True, timeout=8, check=True,
            )
            _START_APPS = json.loads(result.stdout or "[]")
            if isinstance(_START_APPS, dict):
                _START_APPS = [_START_APPS]
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError):
            _START_APPS = []
    names = {app.get("Name", "").strip() for app in _START_APPS if app.get("Name")}
    names.update(shortcut.stem.strip() for shortcut in start_menu_shortcuts())
    return sorted(name for name in names if name)


def start_menu_shortcuts() -> list[Path]:
    """Collect regular and pinned Start menu shortcuts, including user pins."""
    global _START_MENU_SHORTCUTS
    if _START_MENU_SHORTCUTS is None:
        roots = [
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("ProgramData", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs",
            Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Internet Explorer"
            / "Quick Launch" / "User Pinned" / "StartMenu",
        ]
        _START_MENU_SHORTCUTS = [
            shortcut
            for root in roots if root.is_dir()
            for shortcut in root.rglob("*.lnk")
        ]
    return _START_MENU_SHORTCUTS


def chrome_profiles() -> list[dict[str, str]]:
    """Read Chrome's local profile names and their actual profile directories."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if not local_app_data:
        return []
    user_data = Path(local_app_data) / "Google" / "Chrome" / "User Data"
    try:
        state = json.loads((user_data / "Local State").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []

    info = state.get("profile", {}).get("info_cache", {})
    profiles = []
    for directory, details in info.items():
        if Path(directory).name != directory or directory in {".", ".."}:
            continue
        if not (user_data / directory).is_dir():
            continue
        name = str(details.get("name", "")).strip()
        email = str(details.get("user_name", "")).strip()
        aliases = list(dict.fromkeys(value for value in (name, email, directory) if value))
        profiles.append({"directory": directory, "name": name or directory, "aliases": aliases})
    return profiles


def find_chrome_executable() -> Path | None:
    """Locate Chrome through App Paths or its standard Windows install folders."""
    try:
        import winreg

        app_path_key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"
        for hive, subkey in (
            (winreg.HKEY_CURRENT_USER, app_path_key),
            (winreg.HKEY_LOCAL_MACHINE, app_path_key),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe"),
        ):
            try:
                with winreg.OpenKey(hive, subkey) as key:
                    executable = Path(winreg.QueryValueEx(key, "")[0])
                if executable.is_file():
                    return executable
            except OSError:
                continue
    except ImportError:
        pass

    candidates = [
        Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("PROGRAMFILES(X86)", "C:/Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    located = shutil.which("chrome.exe") or shutil.which("chrome")
    return Path(located) if located else None


def open_google_search(query: str, profile_name: str = "") -> str:
    """Open a Google search in Chrome, optionally using a named local profile."""
    from urllib.parse import urlencode

    query = clean_name(query)
    if not query:
        return "Tell me what you want me to search for."
    chrome = find_chrome_executable()
    if chrome is None:
        return "I couldn’t find Google Chrome installed on this PC."

    available_profiles = chrome_profiles()
    selected_profile = None
    if profile_name:
        wanted = clean_name(profile_name).casefold()
        matches = [profile for profile in available_profiles
                   if any(alias.casefold() == wanted for alias in profile["aliases"])]
        if len(matches) != 1:
            names = sorted({profile["name"] for profile in available_profiles})
            if names:
                return (f'I couldn’t identify the Chrome profile “{profile_name}”. '
                        f'Available profiles: {", ".join(names)}.')
            return f'I couldn’t find a Chrome profile named “{profile_name}” on this PC.'
        selected_profile = matches[0]

    search_url = "https://www.google.com/search?" + urlencode({"q": query})
    arguments = [str(chrome)]
    if selected_profile:
        arguments.append(f"--profile-directory={selected_profile['directory']}")
    arguments.append(search_url)
    try:
        subprocess.Popen(arguments, cwd=str(chrome.parent), shell=False)
    except (OSError, ValueError) as exc:
        return f"Could not open Google search in Chrome: {exc}"
    profile_label = f' using the “{selected_profile["name"]}” profile' if selected_profile else ""
    return f'Searching Google for “{query}” in Chrome{profile_label}.'


def find_start_menu_app(name: str) -> str | None:
    """Resolve a friendly name through Windows apps or Start menu shortcuts."""
    global _START_APPS, _START_MENU_SHORTCUTS
    installed_app_names()

    wanted = name.casefold()
    exact = next((app for app in _START_APPS if app.get("Name", "").casefold() == wanted), None)
    starts_with = [app for app in _START_APPS if app.get("Name", "").casefold().startswith(wanted)]
    contains = [app for app in _START_APPS if wanted in app.get("Name", "").casefold()]
    match = exact or (starts_with[0] if len(starts_with) == 1 else None)
    if match is None and len(contains) == 1:
        match = contains[0]
    if match and match.get("AppID"):
        return match["AppID"]

    # Get-StartApps can return no entries on some Windows profiles even when
    # conventional Start menu shortcuts are installed. Fall back to those.
    shortcuts = start_menu_shortcuts()
    exact_shortcuts = [p for p in shortcuts if p.stem.casefold() == wanted]
    if len(exact_shortcuts) == 1:
        return str(exact_shortcuts[0])
    partial_shortcuts = [p for p in shortcuts if wanted in p.stem.casefold()]
    if len(partial_shortcuts) == 1:
        return str(partial_shortcuts[0])
    return None


def find_start_menu_shortcut(name: str) -> str | None:
    """Find a unique Start menu shortcut by its displayed filename."""
    wanted = name.casefold()
    shortcuts = start_menu_shortcuts()
    exact = [shortcut for shortcut in shortcuts if shortcut.stem.casefold() == wanted]
    if len(exact) == 1:
        return str(exact[0])
    partial = [shortcut for shortcut in shortcuts if wanted in shortcut.stem.casefold()]
    if len(partial) == 1:
        return str(partial[0])
    return None


def normalize_power_utterance(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", clean_name(value).casefold()).strip()


def strip_wake_phrase(value: str) -> str:
    """Remove any accepted wake phrase before parsing the actual command."""
    wake_pattern = (
        r"^(?:hey\s+(?:chaos|gayos|gas)|okay\s+(?:chaos|gayos|gas)|"
        r"let['’]?s\s+cause\s+chaos)(?:[\s,;:.!?]+|$)"
    )
    return clean_name(re.sub(
        wake_pattern,
        "",
        clean_name(value),
        count=1,
        flags=re.I,
    ))


def run_power_command(action: str) -> str:
    try:
        if action == "shutdown":
            subprocess.Popen(["shutdown.exe", "/s", "/t", "0"], shell=False)
            return "Shutting down the laptop."
        if action == "restart":
            subprocess.Popen(["shutdown.exe", "/r", "/t", "0"], shell=False)
            return "Restarting the laptop."
        if action == "sleep":
            import ctypes
            ctypes.windll.powrprof.SetSuspendState(False, False, False)
            return "Putting the laptop to sleep."
        if action == "lock":
            import ctypes
            if not ctypes.windll.user32.LockWorkStation():
                return "Windows could not lock the screen."
            return "Locking the screen."
    except (OSError, AttributeError) as exc:
        return f"Could not {action} the laptop: {exc}"
    return "Unknown laptop power command."


def _handle_deterministic(command: str, config: dict) -> str:
    command = clean_name(command)
    power_phrases = {
        "hey chaos shut down the laptop i am done": "shutdown",
        "hey chaos restart it s laggy": "restart",
        "hey chaos go to sleep": "sleep",
        "hey chaos lock the screen": "lock",
    }
    action = power_phrases.get(normalize_power_utterance(command))
    if action:
        return run_power_command(action)
    command = strip_wake_phrase(command)
    music = re.match(r"^(?:please )?(?:play|put on)\s+(.+?)\s+(?:on|in)\s+spotify[.!?]*$", command, re.I)
    if music:
        song = clean_name(music.group(1))
        if song:
            from urllib.parse import quote
            return launch("spotify:search:" + quote(song, safe=""))
        return "Tell me which song you want to hear on Spotify."
    parts = re.split(
        r"\s+and\s+(?=(?:hey chaos[, ]*)?(?:please )?open\b)",
        command,
        flags=re.I,
    )
    if len(parts) > 1:
        return "\n".join(_handle_deterministic(part, config) for part in parts)
    if command.casefold() in {"help", "what can you do"}:
        return "Try: open Chrome | open folder Downloads | open folder Yash project on G drive"
    prefix = r"^(?:hey chaos[, ]*)?(?:please )?open (?:the )?folder\s+"
    # Accept both "open folder X on C drive" and the more conversational
    # "open the folder in C drive named X" form.
    folder = re.match(prefix + r"(?:on|in) ([a-z])(?: drive)?\s+(?:named|called)\s+(.+)$", command, re.I)
    if folder:
        return find_folder(clean_name(folder.group(2)), folder.group(1), config)
    folder = re.match(prefix + r"(?:named|called)\s+(.+?)(?:\s+(?:on|in) ([a-z])(?: drive)?)?$", command, re.I)
    if folder:
        return find_folder(clean_name(folder.group(1)), folder.group(2), config)
    folder = re.match(prefix + r"(.+?)(?:\s+(?:on|in) ([a-z])(?: drive)?)?$", command, re.I)
    if folder:
        return find_folder(clean_name(folder.group(1)), folder.group(2), config)
    folder_with_drive = re.match(
        r"^(?:hey chaos[, ]*)?(?:please )?open\s+(.+?)"
        r"(?:\s+(?:folder|directory))?\s+(?:on|in)\s+([a-z])(?:\s+drive)?$",
        command,
        re.I,
    )
    if folder_with_drive:
        return find_folder(clean_name(folder_with_drive.group(1)), folder_with_drive.group(2), config)
    # Also accept the common spoken order: "open Downloads folder" and
    # "open Downloads folder in C drive".
    folder_after_name = re.match(
        r"^(?:hey chaos[, ]*)?(?:please )?open\s+(?:(?:the|my)\s+)?(.+?)"
        r"\s+(?:folder|directory)(?:\s+(?:on|in)\s+([a-z])(?:\s+drive)?)?$",
        command,
        re.I,
    )
    if folder_after_name:
        return find_folder(
            clean_name(folder_after_name.group(1)), folder_after_name.group(2), config
        )
    match = re.match(
        r"^(?:(?:please|can you|could you|would you)\s+)*(?:open|launch|start|run)\s+(.+)$",
        command,
        re.I,
    )
    if match:
        global _LAST_APP_REQUEST
        requested_name = clean_name(match.group(1))
        if re.fullmatch(
            r"(?:https?://)?(?:www\.)?[a-z0-9-]+\.[a-z]{2,}(?:/[^\s]*)?",
            requested_name,
            re.I,
        ):
            return open_website(requested_name)
        known_names = {clean_name(name).casefold() for name in config.get("apps", {})}
        known_names.update(clean_name(name).casefold() for name in config.get("native_apps", []))
        known_names.update(clean_name(name).casefold() for name in installed_app_names())
        known_names.update(clean_name(name).casefold() for name in config.get("projects", {}))
        configured_aliases = {
            clean_name(alias).casefold(): clean_name(target).casefold()
            for alias, target in config.get("app_aliases", {}).items()
        }
        resolved_name = configured_aliases.get(requested_name.casefold(), requested_name.casefold())
        result = open_target(requested_name, config)
        if (
            resolved_name in known_names
            or learned_alias_target(requested_name)
            or result.startswith("Opening ")
        ):
            _LAST_APP_REQUEST = requested_name
        return result
    return "Ask me a question or request an app or folder to open."


def _skill_open_app(target: str, _value: str, _profile: str, _command: str, config: dict) -> str:
    global _LAST_APP_REQUEST
    request_match = re.search(r"\bopen\s+(?:the\s+)?(.+?)[.!?]*$", _command, re.I)
    _LAST_APP_REQUEST = clean_name(request_match.group(1)) if request_match else target
    known_names = {clean_name(name).casefold(): name for name in config.get("apps", {})}
    known_names.update({clean_name(name).casefold(): name for name in config.get("native_apps", [])})
    known_names.update({clean_name(name).casefold(): name for name in installed_app_names()})
    known_names.update({clean_name(name).casefold(): name for name in config.get("projects", {})})
    aliases = {
        clean_name(alias).casefold(): clean_name(value).casefold()
        for alias, value in config.get("app_aliases", {}).items()
    }
    key = aliases.get(target.casefold(), target.casefold())
    canonical = known_names.get(key)
    if canonical is None:
        return f"I did not open {target}: Windows did not report it as an installed app."
    return open_target(canonical, config)


def _skill_open_folder(target: str, _value: str, _profile: str, command: str, config: dict) -> str:
    path = Path(os.path.expandvars(os.path.expanduser(target)))
    if path.exists():
        return launch(str(path))
    drive_match = re.search(r"([a-z])\s+drive", command, re.I)
    drive = drive_match.group(1) if drive_match else None
    return find_folder(target, drive, config)


def _skill_open_website(target: str, _value: str, _profile: str, _command: str, _config: dict) -> str:
    return open_website(target)


def _skill_web_search(target: str, _value: str, profile: str, _command: str, _config: dict) -> str:
    return open_google_search(target, profile)


def _skill_spotify_search(target: str, _value: str, _profile: str, _command: str, _config: dict) -> str:
    if not target:
        return "Tell me which song you want to hear on Spotify."
    from urllib.parse import quote
    return launch("spotify:search:" + quote(target, safe=""))


def _skill_learn_alias(target: str, value: str, _profile: str, _command: str, config: dict) -> str:
    known_targets = {clean_name(name).casefold(): name for name in config.get("apps", {})}
    known_targets.update({clean_name(name).casefold(): name for name in installed_app_names()})
    known_targets.update({clean_name(name).casefold(): name for name in config.get("projects", {})})
    canonical = known_targets.get(value.casefold())
    if not target or len(target) > 80:
        return "Tell me the short nickname or pronunciation you want me to remember."
    if canonical is None:
        return f'I can’t learn “{value}” yet because it is not an installed app or configured project.'
    try:
        save_learned_alias(target, canonical)
    except OSError as exc:
        return f"I understood the correction, but could not save it: {exc}"
    return f'I’ll remember “{target}” as {canonical} on this PC.'


# Each action publishes its own description for the local model and its own
# validated executor. Add capabilities here instead of extending a long
# intent-specific branch in handle(). Executors receive only parsed fields and
# the existing config; there is intentionally no arbitrary shell/code tool.
SKILL_REGISTRY = {
    "open_app": {
        "description": "Open an installed app or configured project. Set target to an exact allowed name.",
        "executor": _skill_open_app,
    },
    "open_folder": {
        "description": "Find and open a folder by name, or open a path the user supplied.",
        "executor": _skill_open_folder,
    },
    "open_website": {
        "description": "Visit a named website. Set target to its real domain; do not invent a site.",
        "executor": _skill_open_website,
    },
    "web_search": {
        "description": "Search Google in Chrome. Set target to the useful query and profile to an exact local Chrome profile name or an empty string.",
        "executor": _skill_web_search,
    },
    "spotify_search": {
        "description": "Find a song on Spotify. This opens search; it does not claim playback started.",
        "executor": _skill_spotify_search,
    },
    "learn_alias": {
        "description": "Only when explicitly asked, remember a short spoken nickname in target for an exact installed app or configured project name in value.",
        "executor": _skill_learn_alias,
    },
}



def ask_local_assistant(
    command: str,
    config: dict,
    previous_app_request: str = "",
) -> dict:
    """Ask the local Ollama model to answer or classify one safe open request."""
    import urllib.error
    import urllib.request

    assistant = config.get("assistant", {})
    endpoint = assistant.get("endpoint", "http://127.0.0.1:11434/api/chat")
    model = assistant.get("model", "qwen3.5:2b")
    app_names = sorted(
        set(config.get("apps", {}).keys())
        | set(config.get("native_apps", []))
        | set(installed_app_names())
    )
    project_names = sorted(config.get("projects", {}).keys())
    profile_names = sorted({profile["name"] for profile in chrome_profiles()})
    learned_aliases = load_learned_aliases()
    action_names = list(SKILL_REGISTRY)
    schema = {
        "type": "object",
        "properties": {
            "intent": {"type": "string", "enum": ["answer", *action_names, "clarify"]},
            "target": {"type": "string"},
            "value": {"type": "string"},
            "profile": {"type": "string"},
            "reply": {"type": "string"},
        },
        "required": ["intent", "target", "value", "profile", "reply"],
        "additionalProperties": False,
    }
    instructions = (
        "You are Chaos, a local Windows voice assistant. Understand ordinary natural wording. "
        "Choose one action from the registered skills below when appropriate. For factual who/what/when/where "
        "questions or explicit lookups, prefer web_search. If the user names a Chrome profile, put its exact "
        "name in profile; otherwise use an empty string. For direct factual answers, use intent=answer. "
        "Correct likely app-name pronunciation/transcription errors using the supplied installed-app names "
        "and user-taught aliases. For unclear requests, use intent=clarify and ask one short question. "
        "If the current message is clearly correcting the immediately previous app request (for example, "
        "'No, I meant Chrome'), and a recent app phrase is supplied below, use intent=learn_alias with "
        "target set to that exact recent phrase and value set to the exact corrected installed app/project. "
        "Only do this when the user is clearly correcting that app request; do not infer a correction from "
        "an unrelated new command. "
        "Never create a path, command, or script. Do not perform shutdown, restart, lock, sleep, deletion, "
        "purchases, or settings. Skills and limits:\n"
        + "\n".join(f"- {name}: {spec['description']}" for name, spec in SKILL_REGISTRY.items())
        + "\n"
        "Return one JSON object with intent, target, value, profile, reply.\n"
        f"Allowed app/project names: {json.dumps(app_names + project_names, ensure_ascii=True)}\n"
        f"Available Chrome profile names: {json.dumps(profile_names, ensure_ascii=True)}\n"
        f"User-taught app aliases: {json.dumps(learned_aliases, ensure_ascii=True)}\n"
        f"Recent app phrase from the immediately previous request: {json.dumps(previous_app_request, ensure_ascii=True)}"
    )
    payload = {
        "model": model,
        "stream": False,
        "format": schema,
        "keep_alive": assistant.get("keep_alive", 0),
        "think": False,
        "options": {"temperature": 0, "num_predict": 120},
        "messages": [
            {"role": "system", "content": instructions},
            {"role": "user", "content": command},
        ],
    }
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(
            request,
            timeout=max(5, float(assistant.get("request_timeout_seconds", 30))),
        ) as response:
            result = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        details = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Ollama assistant request failed: {details}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError("Could not reach Ollama. Make sure the Ollama app is running.") from exc

    try:
        answer = json.loads(result.get("message", {}).get("content", ""))
    except json.JSONDecodeError as exc:
        raise RuntimeError("The local assistant returned invalid structured output.") from exc
    if not isinstance(answer, dict) or answer.get("intent") not in {"answer", *action_names, "clarify"}:
        raise RuntimeError("The local assistant returned an invalid response shape.")
    return answer


def handle(command: str, config: dict) -> str:
    """Keep exact actions deterministic; use the local model for natural requests and Q&A."""
    global _LAST_APP_REQUEST
    previous_app_request = _LAST_APP_REQUEST
    _LAST_APP_REQUEST = ""
    simple = _handle_deterministic(command, config)
    command_text = strip_wake_phrase(clean_name(command))
    direct_open = re.match(
        r"^(?:(?:please|can you|could you|would you)\s+)*(?:open|launch|start|run)\s+.+$",
        command_text,
        re.I,
    )
    compound_follow_up = re.search(
        r"\b(?:and then|then|and)\s+(?:search|type|write|play|open|click|go|navigate)\b",
        command_text,
        re.I,
    )
    if direct_open and not compound_follow_up:
        return simple
    needs_model = (
        simple.startswith("Ask me a question")
        or simple.casefold().startswith(("i don", "i couldn"))
    )
    if not needs_model or not config.get("assistant", {}).get("enabled", True):
        return simple

    try:
        answer = ask_local_assistant(
            strip_wake_phrase(clean_name(command)),
            config,
            previous_app_request=previous_app_request,
        )
    except Exception as exc:
        return f"{simple}\nLocal AI is unavailable: {exc}"

    intent = answer.get("intent")
    target = clean_name(str(answer.get("target", "")))
    value = clean_name(str(answer.get("value", "")))
    profile = clean_name(str(answer.get("profile", "")))
    reply = str(answer.get("reply", "")).strip()
    if intent in {"answer", "clarify"}:
        return reply or "I could not form a reply. Please try that another way."
    skill = SKILL_REGISTRY.get(intent)
    if skill:
        if intent != "open_app":
            _LAST_APP_REQUEST = ""
        return skill["executor"](target, value, profile, command, config)
    return "I could not understand that request. Please try again."

def run_cli() -> None:
    print("Chaos local prototype — type help or open <app/project/path>; type quit to exit.")
    config = load_config()
    while True:
        try:
            command = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nChaos stopped.")
            break
        if command.casefold() in {"quit", "exit"}:
            break
        print(f"Chaos: {handle(command, config)}")


def startup_shortcut_path() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise OSError("The Windows user startup folder is unavailable.")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Chaos.lnk"


def remove_startup_shortcut() -> str:
    shortcut = startup_shortcut_path()
    shortcut.unlink(missing_ok=True)
    return "Removed Chaos from Windows startup."


def run_gui() -> None:
    import queue
    import time
    from collections import deque
    if getattr(sys, "frozen", False):
        tcl_root = ASSET_ROOT / "assets" / "tcl"
        os.environ["TCL_LIBRARY"] = str(tcl_root / "tcl_library")
        os.environ["TK_LIBRARY"] = str(tcl_root / "tk_library")
    import tkinter as tk
    from PIL import Image, ImageTk

    config = load_config()
    root = tk.Tk()
    root.title("Chaos")
    root.geometry("780x560")
    root.minsize(600, 430)
    root.configure(bg="#100D1B")

    palette = {
        "background": "#100D1B", "panel": "#191528", "panel_light": "#211B34",
        "border": "#332748", "text": "#F5F0FF", "muted": "#AAA0BC",
        "purple": "#A855F7", "purple_hover": "#9333EA", "lavender": "#D8B4FE",
        "green": "#4ADE80", "user": "#D8B4FE", "chaos": "#F5F0FF",
    }
    frame = tk.Frame(root, bg=palette["background"], padx=22, pady=20)
    frame.pack(fill="both", expand=True)
    frame.columnconfigure(0, weight=1)
    frame.rowconfigure(2, weight=1)

    header = tk.Frame(frame, bg=palette["background"])
    header.grid(row=0, column=0, sticky="ew")
    header.columnconfigure(1, weight=1)
    logo_path = ASSET_ROOT / "assets" / "chaos_spiral.png"
    logo = ImageTk.PhotoImage(Image.open(logo_path).convert("RGBA").resize((58, 58)))
    root._chaos_logo = logo
    tk.Label(header, image=logo, bg=palette["background"], bd=0).grid(
        row=0, column=0, rowspan=2, padx=(0, 13), sticky="w"
    )
    tk.Label(header, text="Chaos", bg=palette["background"], fg=palette["text"],
             font=("Segoe UI Semibold", 23)).grid(row=0, column=1, sticky="sw")
    tk.Label(header, text="Your voice, your command.", bg=palette["background"],
             fg=palette["muted"], font=("Segoe UI", 10)).grid(row=1, column=1, sticky="nw")
    tk.Label(header, text="LOCAL WAKE WORD", bg="#1B2B27", fg=palette["green"],
             font=("Segoe UI Semibold", 8), padx=11, pady=7).grid(
                 row=0, column=2, rowspan=2, sticky="e")

    tk.Label(frame, text="Say  Hey Chaos,  Okay Chaos,  or  Let's Cause Chaos",
             bg=palette["background"], fg=palette["lavender"],
             font=("Segoe UI Semibold", 10)).grid(row=1, column=0, sticky="w", pady=(22, 10))

    history_card = tk.Frame(frame, bg=palette["panel"], highlightthickness=1,
                            highlightbackground=palette["border"])
    history_card.grid(row=2, column=0, sticky="nsew")
    history_card.rowconfigure(0, weight=1)
    history_card.columnconfigure(0, weight=1)
    history = tk.Text(history_card, height=12, wrap="word", state="disabled",
                      font=("Segoe UI", 10), bg=palette["panel"], fg=palette["text"],
                      insertbackground=palette["lavender"], selectbackground="#624087",
                      relief="flat", padx=16, pady=14, spacing1=3, spacing3=8,
                      borderwidth=0, highlightthickness=0)
    history.grid(row=0, column=0, sticky="nsew")
    history.tag_configure("You", foreground=palette["user"], font=("Segoe UI Semibold", 10))
    history.tag_configure("Chaos", foreground=palette["chaos"], font=("Segoe UI Semibold", 10))
    history.tag_configure("Body", foreground=palette["muted"])
    scrollbar = tk.Scrollbar(history_card, command=history.yview, bg=palette["panel"],
                             troughcolor=palette["panel"], activebackground=palette["purple"],
                             relief="flat", width=10, bd=0)
    scrollbar.grid(row=0, column=1, sticky="ns", padx=(0, 3), pady=4)
    history.configure(yscrollcommand=scrollbar.set)

    composer = tk.Frame(frame, bg=palette["background"])
    composer.grid(row=3, column=0, sticky="ew", pady=(14, 0))
    composer.columnconfigure(0, weight=1)
    command_var = tk.StringVar()
    entry_shell = tk.Frame(composer, bg=palette["border"], padx=1, pady=1)
    entry_shell.grid(row=0, column=0, sticky="ew")
    entry = tk.Entry(entry_shell, textvariable=command_var, bg=palette["panel_light"],
                     fg=palette["text"], insertbackground=palette["lavender"],
                     selectbackground="#624087", relief="flat", bd=0,
                     font=("Segoe UI", 10), highlightthickness=0)
    entry.pack(fill="x", ipady=12, padx=10)

    def make_button(parent, label, bg, hover, fg):
        return tk.Button(parent, text=label, bg=bg, fg=fg, activebackground=hover,
                         activeforeground=fg, relief="flat", bd=0, padx=16, pady=10,
                         cursor="hand2", font=("Segoe UI Semibold", 9),
                         disabledforeground="#81778F")

    button = make_button(composer, "Open", palette["purple"], palette["purple_hover"], palette["text"])
    button.grid(row=0, column=1, padx=(10, 0))
    voice_button = make_button(composer, "Start speaking", palette["panel_light"],
                               "#302544", palette["lavender"])
    voice_button.grid(row=0, column=2, padx=(8, 0))
    status_row = tk.Frame(frame, bg=palette["background"])
    status_row.grid(row=4, column=0, sticky="ew", pady=(11, 0))
    status_var = tk.StringVar(value="Starting local wake-word listener (microphone active)...")
    tk.Label(status_row, text="?", bg=palette["background"], fg=palette["purple"],
             font=("Segoe UI", 9)).pack(side="left", padx=(0, 7))
    tk.Label(status_row, textvariable=status_var, bg=palette["background"],
             fg=palette["muted"], font=("Segoe UI", 9), anchor="w").pack(side="left", fill="x", expand=True)
    tk.Label(status_row, text="Mic active for wake word · close Chaos to stop", bg=palette["background"],
             fg="#766C88", font=("Segoe UI", 8)).pack(side="right")

    try:
        root.iconbitmap(str(ASSET_ROOT / "assets" / "chaos_spiral.ico"))
    except (OSError, tk.TclError):
        pass

    def write_history(message: str) -> None:
        history.configure(state="normal")
        if ": " in message:
            speaker, body = message.split(": ", 1)
            if speaker in {"You", "Chaos"}:
                history.insert("end", f"{speaker}: ", speaker)
                history.insert("end", body + "\n", "Body")
            else:
                history.insert("end", message + "\n", "Body")
        else:
            history.insert("end", message + "\n", "Body")
        history.see("end")
        history.configure(state="disabled")

    pending_folder_choices: list[str] = []

    def submit(_event: object = None) -> None:
        nonlocal pending_folder_choices
        command = command_var.get().strip()
        if not command:
            return
        command_var.set("")
        write_history(f"You: {command}")
        button.configure(state="disabled")

        preset_result = None
        if pending_folder_choices:
            choice_index = folder_choice_index(command, len(pending_folder_choices))
            if choice_index is not None:
                selected = pending_folder_choices[choice_index]
                pending_folder_choices = []
                preset_result = f"Opening selected folder: {selected}."
                try:
                    os.startfile(selected)
                except (OSError, ValueError) as exc:
                    preset_result = f"Could not open folder {selected}: {exc}"
            elif re.fullmatch(
                r"(?:number|option)?\s*(?:\d+|first|second|third|fourth|fifth|"
                r"(?:the\s+)?(?:first|second|third|fourth|fifth)\s+one)",
                clean_name(command).casefold(),
            ):
                preset_result = f"Please choose a number from 1 to {len(pending_folder_choices)}."
            else:
                # A new command starts a new request; don't let an old choice
                # accidentally hijack it later.
                pending_folder_choices = []

        def work() -> None:
            started = time.perf_counter()
            try:
                result = preset_result if preset_result is not None else handle(command, config)
            except Exception as exc:
                result = f"Chaos error: {exc}"
            elapsed = time.perf_counter() - started
            root.after(0, lambda: finish(result, elapsed))

        def finish(result: str, elapsed: float) -> None:
            nonlocal pending_folder_choices
            pending_folder_choices = extract_folder_choices(result)
            write_history(f"Chaos: {result} (processing {elapsed:.2f}s)")
            button.configure(state="normal")
            if automatic_processing.is_set():
                automatic_processing.clear()
                status_var.set("Wake-word mic active; waiting for Chaos.")
            else:
                entry.focus_set()

        threading.Thread(target=work, daemon=True).start()

    audio_queue: queue.Queue = queue.Queue(maxsize=80)
    audio_chunks = []
    audio_lock = threading.Lock()
    manual_recording = threading.Event()
    automatic_processing = threading.Event()
    stop_listener = threading.Event()
    window_closing = threading.Event()

    def ui_after(callback) -> None:
        if window_closing.is_set():
            return
        try:
            root.after(0, callback)
        except tk.TclError:
            pass

    def voice_finished(
        transcript: str | None,
        error: str | None = None,
        automatic: bool = False,
    ) -> None:
        voice_button.configure(state="normal", text="Start speaking")
        button.configure(state="normal")
        if automatic:
            status_var.set("Command heard. Processing it...")
        if error:
            if automatic:
                automatic_processing.clear()
                status_var.set("Wake-word mic active; waiting for Chaos.")
            write_history(f"Chaos: Voice input failed: {error}")
        # The wake detector already confirmed activation. The ASR transcript
        # may contain only the command (the wake phrase can fall outside its
        # retained audio), so do not require Whisper to repeat the wake words.
        elif transcript and clean_name(transcript):
            command_var.set(transcript)
            submit()
        else:
            if automatic:
                automatic_processing.clear()
                status_var.set("Wake-word mic active; waiting for Chaos.")
            write_history("Chaos: I didn't hear a command.")

    def transcribe_recording(audio, automatic: bool = False) -> None:
        started = time.perf_counter()
        try:
            transcript = transcribe_audio(audio)
            elapsed = time.perf_counter() - started
            ui_after(lambda: write_history(f"Chaos: Speech transcription took {elapsed:.2f}s."))
            ui_after(lambda: voice_finished(transcript, automatic=automatic))
        except Exception as exc:
            error = str(exc)
            ui_after(lambda error=error: voice_finished(None, error, automatic))

    def toggle_voice() -> None:
        if not manual_recording.is_set():
            with audio_lock:
                audio_chunks.clear()
            manual_recording.set()
            voice_button.configure(text="Stop and transcribe")
            status_var.set("Manual recording: pauses will not submit the command.")
            write_history("Chaos: Manual recording. Click Stop and transcribe when you finish.")
            return

        manual_recording.clear()
        with audio_lock:
            chunks = list(audio_chunks)
            audio_chunks.clear()
        if not chunks:
            voice_finished(None)
            return
        import numpy as np
        audio = np.concatenate(chunks).reshape(-1)
        voice_button.configure(state="disabled", text="Transcribing...")
        button.configure(state="disabled")
        write_history("Chaos: Transcribing audio...")
        threading.Thread(target=transcribe_recording, args=(audio,), daemon=True).start()

    def wake_listener_worker() -> None:
        try:
            import numpy as np
            import sounddevice as sd

            wake_config = config.get("wake_listening", {})
            wake_backend = str(wake_config.get("backend", "vosk")).casefold()
            spotter = None
            spotter_stream = None
            wake_recognizer = None
            if wake_backend == "vosk":
                from vosk import KaldiRecognizer, Model, SetLogLevel

                SetLogLevel(-1)
                model_dir = ASSET_ROOT / "models" / "vosk-model-small-en-us-0.15-runtime"
                if not model_dir.is_dir():
                    raise RuntimeError(f"Wake model is missing: {model_dir}")
                wake_model = Model(str(model_dir))
                grammar = json.dumps(
                    [*WAKE_PHRASES, *WAKE_PHRASE_ALIASES, "[unk]"],
                    ensure_ascii=False,
                )
                wake_recognizer = KaldiRecognizer(wake_model, 16000, grammar)
            elif wake_backend == "sherpa-onnx":
                import sherpa_onnx

                model_dir = ASSET_ROOT / "models" / "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
                spotter = sherpa_onnx.KeywordSpotter(
                    tokens=str(model_dir / "tokens.txt"),
                    encoder=str(model_dir / "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
                    decoder=str(model_dir / "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
                    joiner=str(model_dir / "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
                    keywords_file=str(model_dir / "chaos_keywords.txt"),
                    num_threads=1,
                    keywords_score=1.5,
                    keywords_threshold=0.25,
                    provider="cpu",
                )
                spotter_stream = spotter.create_stream()
            else:
                raise ValueError(f"Unknown wake listener backend: {wake_backend}")

            silence_timeout = max(0.8, float(wake_config.get("silence_timeout_seconds", 1.2)))
            command_start_timeout = max(
                silence_timeout,
                float(wake_config.get("command_start_timeout_seconds", 5.0)),
            )
            rms_threshold = float(wake_config.get("voice_rms_threshold", 0.008))
            pre_roll_chunks = max(1, int(float(wake_config.get("pre_roll_seconds", 1.5)) * 10))
            pre_roll = deque(maxlen=pre_roll_chunks)

            def reset_detector() -> None:
                if wake_backend == "vosk":
                    wake_recognizer.Reset()
                else:
                    spotter.reset_stream(spotter_stream)

            def capture(indata, _frames, _time_info, _status) -> None:
                chunk = indata[:, 0].copy()
                try:
                    audio_queue.put_nowait(chunk)
                except queue.Full:
                    try:
                        audio_queue.get_nowait()
                    except queue.Empty:
                        pass
                    try:
                        audio_queue.put_nowait(chunk)
                    except queue.Full:
                        pass

            mode = "wake"
            was_manual = False
            command_chunks = []
            command_started = 0.0
            last_voice = 0.0
            heard_command_voice = False

            with sd.InputStream(
                samplerate=16000,
                channels=1,
                dtype="float32",
                blocksize=1600,
                callback=capture,
            ):
                ui_after(lambda: (
                    status_var.set("Wake-word mic active; waiting for Chaos."),
                    write_history("Chaos: Say Hey Chaos, Okay Chaos, or Let's Cause Chaos."),
                ))
                while not stop_listener.is_set():
                    try:
                        samples = audio_queue.get(timeout=0.2)
                    except queue.Empty:
                        continue

                    now = time.monotonic()
                    if manual_recording.is_set():
                        if not was_manual:
                            was_manual = True
                            mode = "wake"
                            pre_roll.clear()
                            reset_detector()
                        with audio_lock:
                            audio_chunks.append(samples)
                        continue
                    if was_manual:
                        was_manual = False
                        mode = "wake"
                        pre_roll.clear()
                        reset_detector()
                    if automatic_processing.is_set():
                        mode = "wake"
                        pre_roll.clear()
                        reset_detector()
                        continue

                    if mode == "wake":
                        pre_roll.append(samples)
                        if wake_backend == "vosk":
                            pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()
                            complete = wake_recognizer.AcceptWaveform(pcm)
                            recognized = json.loads(
                                wake_recognizer.Result() if complete else wake_recognizer.PartialResult()
                            )
                            detected = wake_phrase_detected(
                                recognized.get("text", recognized.get("partial", ""))
                            )
                            if complete and not detected:
                                reset_detector()
                                pre_roll.clear()
                        else:
                            spotter_stream.accept_waveform(16000, samples)
                            while spotter.is_ready(spotter_stream):
                                spotter.decode_stream(spotter_stream)
                            detected = bool(spotter.get_result(spotter_stream))
                        if detected:
                            mode = "command"
                            command_chunks = list(pre_roll)
                            pre_roll.clear()
                            command_started = now
                            last_voice = now
                            heard_command_voice = False
                            reset_detector()
                            ui_after(lambda: (
                                status_var.set("Wake phrase heard. Listening for your command..."),
                                write_history("Chaos: Wake phrase detected. Listening for your command."),
                            ))
                        continue

                    command_chunks.append(samples)
                    rms = float(np.sqrt(np.mean(np.square(samples))))
                    if rms >= rms_threshold:
                        heard_command_voice = True
                        last_voice = now

                    idle_too_long = (
                        not heard_command_voice
                        and now - command_started >= command_start_timeout
                    )
                    command_finished = heard_command_voice and now - last_voice >= silence_timeout
                    if idle_too_long or command_finished:
                        captured = np.concatenate(command_chunks).reshape(-1)
                        mode = "wake"
                        command_chunks = []
                        pre_roll.clear()
                        reset_detector()
                        if command_finished:
                            automatic_processing.set()
                            ui_after(lambda: (
                                status_var.set("Transcribing your command..."),
                                write_history("Chaos: Silence timeout reached. Transcribing command..."),
                            ))
                            threading.Thread(
                                target=transcribe_recording,
                                args=(captured, True),
                                daemon=True,
                            ).start()
                        else:
                            ui_after(lambda: status_var.set("Wake-word mic active; waiting for Chaos."))
                            ui_after(lambda: write_history(
                                "Chaos: No command heard; wake listener is ready again."
                            ))
        except Exception as exc:
            error = str(exc)
            ui_after(lambda error=error: (
                status_var.set(f"Wake listener unavailable: {error}"),
                write_history(f"Chaos: Wake listener unavailable: {error}"),
                voice_button.configure(state="disabled"),
            ))

    def quit_application() -> None:
        window_closing.set()
        stop_listener.set()
        manual_recording.clear()
        root.destroy()

    button.configure(command=submit)
    voice_button.configure(command=toggle_voice)
    entry.bind("<Return>", submit)
    entry.focus_set()
    write_history("Chaos is starting its local wake phrase listener.")
    root.protocol("WM_DELETE_WINDOW", quit_application)
    threading.Thread(target=wake_listener_worker, daemon=True).start()
    root.mainloop()


def transcribe_audio(audio) -> str:
    speech_config = load_config().get("speech_recognition", {})
    backend = speech_config.get("backend", "faster-whisper").casefold()

    if backend == "ollama":
        import base64
        import io
        import urllib.error
        import urllib.request
        import wave

        import numpy as np

        samples = np.asarray(audio, dtype=np.float32).reshape(-1)
        if samples.size == 0:
            return ""
        if float(np.sqrt(np.mean(np.square(samples)))) < 0.005:
            return ""
        if samples.size > 16000 * 60:
            raise ValueError("Ollama speech recognition supports recordings up to about 60 seconds.")

        pcm = (np.clip(samples, -1.0, 1.0) * 32767).astype("<i2").tobytes()
        wav_buffer = io.BytesIO()
        with wave.open(wav_buffer, "wb") as wav_file:
            wav_file.setnchannels(1)
            wav_file.setsampwidth(2)
            wav_file.setframerate(16000)
            wav_file.writeframes(pcm)

        request_body = {
            "model": speech_config.get("model", "frozenlab/qwen3-asr:1.7b"),
            "stream": False,
            "keep_alive": speech_config.get("keep_alive", 0),
            "messages": [{
                "role": "user",
                "content": "",
                "images": [base64.b64encode(wav_buffer.getvalue()).decode("ascii")],
            }],
        }
        endpoint = speech_config.get(
            "endpoint", "http://127.0.0.1:11434/api/chat"
        )
        request = urllib.request.Request(
            endpoint,
            data=json.dumps(request_body).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=180) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            details = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Ollama speech recognition failed: {details}") from exc
        except urllib.error.URLError as exc:
            raise RuntimeError(
                "Could not reach Ollama. Make sure the Ollama app is running."
            ) from exc

        transcript = result.get("message", {}).get("content", "").strip()
        if "<asr_text>" in transcript:
            transcript = transcript.split("<asr_text>", 1)[1]
        return transcript.strip()

    if backend == "faster-whisper":
        global _WHISPER_MODEL
        if _WHISPER_MODEL is None:
            try:
                from faster_whisper import WhisperModel
            except ImportError as exc:
                raise RuntimeError(
                    "Install the local speech model package with `python -m pip install -r requirements.txt`."
                ) from exc
            model_cache = speech_config.get("download_root")
            if model_cache:
                model_cache = Path(os.path.expandvars(str(model_cache)))
                if not model_cache.is_absolute():
                    model_cache = ROOT / model_cache
                model_cache.mkdir(parents=True, exist_ok=True)
            model_name = str(speech_config.get("model", "tiny.en"))
            model_path = Path(os.path.expandvars(model_name))
            if not model_path.is_absolute():
                candidates = (ROOT / model_path, ASSET_ROOT / model_path)
                model_path = next((path for path in candidates if path.is_dir()), candidates[0])
            if model_path.is_dir():
                model_name = str(model_path)
            _WHISPER_MODEL = WhisperModel(
                model_name,
                device=speech_config.get("device", "cpu"),
                compute_type=speech_config.get("compute_type", "int8"),
                cpu_threads=max(1, int(speech_config.get("cpu_threads", 2))),
                download_root=str(model_cache) if model_cache else None,
            )
        model = _WHISPER_MODEL
        names = sorted(set(load_config().get("apps", {}).keys()) | set(installed_app_names()))[:32]
        if names:
            initial_prompt = "Windows voice command. App names may include: " + ", ".join(names)
        else:
            initial_prompt = "Windows voice command with app and folder names."
        try:
            segments, _info = model.transcribe(
                audio,
                language=speech_config.get("language", "en") or None,
                beam_size=max(1, int(speech_config.get("beam_size", 5))),
                vad_filter=True,
                condition_on_previous_text=False,
                initial_prompt=initial_prompt,
            )
            transcript = " ".join(segment.text.strip() for segment in segments).strip()
        finally:
            if not speech_config.get("keep_model_loaded", False):
                _WHISPER_MODEL = None
                del model
                import gc
                gc.collect()
        return transcript

    raise ValueError(f"Unknown speech recognition backend: {backend}")


def main() -> None:
    args = set(sys.argv[1:])
    if "--remove-startup" in args:
        print(remove_startup_shortcut())
    elif "--cli" in args:
        run_cli()
    elif "--self-check" in args:
        validate_wake_assets()
    else:
        run_gui()


def validate_wake_assets() -> None:
    wake_backend = str(load_config().get("wake_listening", {}).get("backend", "vosk")).casefold()
    if wake_backend == "vosk":
        from vosk import Model

        model_dir = ASSET_ROOT / "models" / "vosk-model-small-en-us-0.15-runtime"
        if not model_dir.is_dir():
            raise FileNotFoundError(f"Wake model is missing: {model_dir}")
        Model(str(model_dir))
    elif wake_backend == "sherpa-onnx":
        import sherpa_onnx

        model_dir = ASSET_ROOT / "models" / "sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01"
        sherpa_onnx.KeywordSpotter(
            tokens=str(model_dir / "tokens.txt"),
            encoder=str(model_dir / "encoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
            decoder=str(model_dir / "decoder-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
            joiner=str(model_dir / "joiner-epoch-12-avg-2-chunk-16-left-64.int8.onnx"),
            keywords_file=str(model_dir / "chaos_keywords.txt"),
            num_threads=1,
            provider="cpu",
        )
    else:
        raise ValueError(f"Unknown wake listener backend: {wake_backend}")


if __name__ == "__main__":
    main()
