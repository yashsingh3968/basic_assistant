# Chaos

This repository contains the base prototype for Chaos.

Chaos is a Windows voice assistant you start manually. Run `.\.venv\Scripts\python.exe chaos.py` from the project folder when you want it to listen; its microphone listener stops when you close the window. Minimizing the window leaves it running, so use the **X** or **Exit** to stop it.

## First run

1. Install Python 3.11 or newer.
2. In PowerShell, install the project packages into a local virtual environment:

   ```powershell
   py -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
   ```

3. For local natural-language intent handling, install [Ollama](https://ollama.com/) and run `ollama pull qwen3.5:2b` once.
4. Run Chaos:

   ```powershell
   .\.venv\Scripts\python.exe chaos.py
   ```

Speech recognition uses open-source Faster-Whisper `tiny.en` locally. Its model weights are installed in `models/faster-whisper-tiny.en`; no speech API key is required and command audio stays on this PC. On the supplied recording, local transcription took 2.6 seconds cold and 0.84 seconds warm. It recognized both Claude and Chrome but swapped their order, and misheard “let's cause” as “let's call.” Chaos keeps this small model loaded in RAM after its first command; closing Chaos releases it. You can choose `base.en` or `small.en` in `config.json` for a larger model, but those use more storage, memory, and CPU time. Even a local model can mishear names; app matching, configured aliases, and user-taught corrections help, but do not guarantee a match.

The wake detector uses the bundled Vosk small English model and a constrained vocabulary for the three supported wake phrases, with common “Gayos”/“Gas” pronunciation alternatives. If it finishes a phrase without a match, it resets and keeps listening for another attempt. It processes mic audio locally and does not upload or retain idle audio. Since a wake phrase must be detected before the app knows when to start, the microphone stream is open locally while Chaos is running and wake listening is active. Close Chaos with **X** or **Exit** to stop the listener. The local Ollama `qwen3.5:2b` model understands more complex commands and must be running for those; a stalled request now times out after 30 seconds so the listener can recover. These pretrained models are not trained by Chaos.

## Voice commands

Say **“Hey Chaos,” “Okay Chaos,”** or **“Let’s Cause Chaos.”** Then say a command within five seconds and pause. Chaos submits it after about 1.2 seconds of silence (settings are in `config.json`). You can also type a command or use **Start speaking** and **Stop and transcribe**.

Examples:

- “Okay Chaos, open Notepad.”
- “Hey Chaos, open Chrome.”
- “Open Chrome and search who Ada Lovelace was.”
- “Use the Yash Singh Chrome profile and Google for the latest Python release.”
- “Open YouTube.”
- “Open Claude.”
- “Play [song name] on Spotify.”
- “Open my Downloads folder.”
- “Remember that when I say ‘Chroome’, I mean Google Chrome.”

Windows Start menu apps are discovered from the app list, regular shortcuts, and pinned shortcuts, with a command-name fallback for Windows executables such as Notepad. Direct app-open requests use a local spelling-similarity matcher against discovered app names and learned aliases; short ASR filler after an app name is ignored. If several names are similarly close, Chaos asks you to clarify instead of opening the wrong one. The local language model interprets more complex natural requests and selects from installed apps, projects, folders, web search, and Spotify search actions. `native_apps` marks apps that must open as desktop apps. Claude is set as native-only here; Chaos checks its Windows app entry and Start menu shortcuts, and reports a launcher-resolution problem rather than redirecting to Claude in Chrome. `apps` remains for custom website targets; `projects` and folder search roots are optional conveniences.

For web questions and search requests, Chaos can open Google results in Chrome. Chrome profile names are read from Chrome's local profile data, and a spoken profile name is checked against those profiles before launch. If no profile is named, Chrome uses its normal default profile. Google receives the search text. If you say “this person” without giving a name or attaching an image, Chaos can only search those words; it cannot see who you mean.

For Spotify, Chaos opens the Spotify search for the requested song. Spotify must be installed and signed in. Starting playback directly is not available through the local search link; that requires Spotify account/API authorization and playback control.

## What the assistant can do

The language model can interpret varied wording and choose among a small set of actions: answer, search Google in Chrome, open a named website, open an installed app or folder, or search Spotify for a song. These actions are declared in a skill registry in `chaos.py`; the registry supplies both the model's allowed action names and the corresponding narrow executors. To add an action, define a validated executor and register its description and handler. The model does not get unrestricted control of the computer, and it cannot reliably operate arbitrary buttons or workflows inside every app. More actions need explicit integrations with the relevant Windows or app APIs. Chaos uses a local Ollama model to understand commands; it is not Gemini or Google Assistant.

Chaos can remember app nicknames and pronunciations you explicitly teach it. For example, say **“Remember that when I say ‘Chroome’, I mean Google Chrome.”** If Chaos just misheard an app name, you can also correct it in the next turn with **“No, I meant Google Chrome.”** It saves the previous spoken name as an alias in `%APPDATA%\Chaos\learned_aliases.json` and uses that correction on later commands. This is a small local correction memory, not model retraining. Teach only the intended app name; the target must be installed or configured.

Chaos can store corrections for app nicknames and pronunciations, but that is local alias memory, not model retraining. It still cannot guarantee perfect transcription or infer an app name that was completely lost by speech recognition. The Ollama language model also runs locally.

## Startup and old tray behavior

Chaos no longer adds itself to Windows startup or hides into the system tray. If an older version already added a Startup shortcut, run this once to remove it:

```powershell
python chaos.py --remove-startup
```

After that, launch Chaos yourself with `python chaos.py` whenever you need it.
