# Chaos Project Report

**Report date:** 7 December 2026  
**Project location:** `G:\yashproject\basic assisttant`  
**Status:** Working prototype; several core interactions are implemented, with known reliability and OS integration limits.

## 1. What the project is

Chaos is a locally run Windows voice assistant written in Python. The user starts it manually with `python chaos.py` (or the project virtual environment's Python). It provides a desktop window, a local wake-word listener, local speech transcription, app/folder launching, browser search, and a small set of additional actions. Chaos is not a general-purpose trained AI model and is not Google Assistant or Gemini.

## 2. What it is supposed to do

- Wait locally for “Hey Chaos,” “Okay Chaos,” or “Let’s Cause Chaos,” including several pronunciation variants.
- After the wake phrase, capture one command, transcribe it, run the matching action, then return to wake-word mode.
- Accept typed commands and manual record/transcribe commands as alternate inputs.
- Open installed Windows apps and folders; search Google in Chrome; use Chrome profiles when the request names one; and open Spotify search for a requested song.
- Use a local language model for flexible intent interpretation when that service is available. Avoid API keys and paid cloud inference.
- Stop audio capture and release the listener when the user closes the Chaos window.

The intended wake behavior is that only the wake-word detector processes idle audio; full command transcription starts after a wake phrase. The current Python microphone stream still has to remain open while software wake detection is active. See sections 10 and 11.

## 3. Current progress

- Tkinter desktop interface and manual start/exit flow are implemented. Chaos no longer installs itself in Windows startup or minimizes to a persistent tray process.
- Local Faster-Whisper `tiny.en` transcription and local wake-word detection are wired into the GUI. The project includes Vosk and sherpa-onnx wake-model files; the active backend is selected in `config.json`.
- Direct app-open requests use Windows app/shortcut discovery and spelling similarity, with configured aliases and a small local correction memory. Claude is configured as native-only so it should not silently fall back to its website.
- Folder commands now accept “open Downloads folder” and “open download folder in C drive.” The usual signed-in user's Downloads folder is preferred when it matches the requested drive.
- If a folder search returns numbered matches, the GUI now supports selecting one by saying or typing its number (or an ordinal such as “second one”).
- The GUI labels the microphone state as wake-word listening so the Windows mic indicator is not misrepresented as full-command transcription.
- The local assistant configuration points to Ollama at `127.0.0.1:11434` using `qwen3.5:2b`. The screenshots supplied for this report show that Chaos could not reach Ollama. During this report, `ollama list` also failed while attempting to start the server because Windows denied access to Ollama's log files; the model's installed/running state is therefore unverified.

## 4. Tests

Checks run for this report:

- `python -m unittest discover -s tests -v`: **23 tests passed**. They cover action routing, app spelling and native-app behavior, folder phrase parsing, Downloads known-folder preference, numbered folder choice parsing, wake phrases, and the configured local speech model path.
- `python -m py_compile chaos.py tests\test_chaos_skills.py`: **passed**.

These are local code-level tests. App launches are mocked where relevant. They do not verify the physical microphone, wake detection in a noisy room, real Windows app launches, Chrome profiles, Spotify playback, or an available Ollama model. The screenshot reports are real user-observed issues, not test results.

## 5. Tools and models used

- Python and a project-local `.venv`.
- Tkinter/Pillow for the desktop interface and icons.
- `sounddevice` and NumPy for microphone audio capture and signal handling.
- Faster-Whisper / CTranslate2 with the local `tiny.en` model for speech-to-text.
- Vosk small English and sherpa-onnx keyword-spotting model assets for local wake-word detection; `config.json` selects the active wake backend.
- Optional Ollama local HTTP service for natural-language intent interpretation, configured for `qwen3.5:2b`.
- PyInstaller and `Chaos.spec` for a packaged Windows build.
- Python `unittest` for the checked test suite.

No speech API key is configured. The ASR and wake models are local. Ollama is a separate local service and must be running with the configured model available before Chaos can use its flexible intent fallback.

## 6. Language

- Main implementation and tests: **Python**.
- Configuration and model/packaging metadata: **JSON** and **PyInstaller spec**.
- Documentation: **Markdown**.
- The UI text, example commands, constrained wake phrase vocabulary, and Faster-Whisper model are English-focused (`tiny.en`).

## 7. File structure and responsibilities

| File or directory | Purpose |
|---|---|
| `chaos.py` | Application entry point, Tkinter UI, wake listener, speech transcription, app/folder discovery, command parsing, skill registry, Ollama request, Chrome/Spotify actions, and startup-shortcut cleanup. |
| `config.json` | App aliases, folders/search roots, speech model/backend settings, wake-listener thresholds, and local Ollama endpoint/model settings. |
| `tests/test_chaos_skills.py` | Isolated unit tests; avoids launching real apps. |
| `requirements.txt` | Runtime packages: audio capture, NumPy, wake detection, UI image support, and Faster-Whisper. |
| `requirements-build.txt` | Build dependencies for the standalone executable. |
| `Chaos.spec` | PyInstaller build recipe and model, icon, and Tcl/Tk asset inclusion. |
| `models/faster-whisper-tiny.en/` | Local speech-to-text model files. |
| `models/vosk-model-small-en-us-0.15-runtime/` | Runtime wake-word model files. |
| `models/vosk-model-small-en-us-0.15/` | Larger/original Vosk model directory retained in the project. |
| `models/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01/` | sherpa-onnx keyword spotter model, tokens, and Chaos keyword file. |
| `models/faster-whisper-cache/` | Local model download/cache directory. |
| `assets/` | Chaos icon and bundled UI assets. |
| `README.md` | User-facing setup, commands, limits, and run instructions. |
| `ASSISTANT_RESEARCH.md` | Prior notes about assistant design/model research. |
| `PROJECT_REPORT.md` | This project and issue report. |
| `.venv/`, `build/`, `dist/` | Local environment, packaging intermediates, and generated build output; these are not source modules. |

## 8. End goal

The goal is to make Chaos a manually launched, low-resource Windows assistant that recognizes a wake phrase, understands natural spoken requests without requiring a hosted API key, launches the intended apps, folders, and websites reliably, searches the web or Spotify when asked, recovers cleanly from misrecognition, and exits without leaving a background process or microphone stream running. Over time, Chaos should grow into one unified personal computer assistant with Gemini-, ChatGPT-, Claude-, and Grok-style capabilities and a Friday-like voice and computer-control experience. The user should be able to speak naturally, hold a continuing conversation, ask questions, request research or summaries, and have Chaos carry out safe, clearly understood tasks across Windows apps, folders, browsers, and supported services. It should remember user-approved preferences and corrections, adapt to the user's app names and speaking style, recover when speech recognition is uncertain, and explain what it did.

The target capability set includes:

- **Conversation and reasoning:** answer questions, follow context across turns, explain decisions, summarize information, brainstorm, and help with writing, planning, and problem solving.
- **Voice interaction:** reliable wake-word handling, fast speech-to-text, spoken responses if enabled, turn-taking, clarification when a command is ambiguous, and an easy way to stop listening.
- **Computer assistance:** discover and launch installed apps, choose the requested Chrome profile, open folders and websites, search the web, find media, and perform additional app actions through supported integrations.
- **Personalization and memory:** learn corrections, aliases, preferred apps, and user-approved routines over time, with visible controls to review, edit, or erase stored information. This is bounded personalization, not a claim that the model retrains itself from every conversation.
- **Multimodal work:** eventually handle images, documents, and screen context when the user explicitly provides or shares them, subject to local hardware and privacy controls.
- **Friday-like assistance:** keep useful task context, help coordinate multi-step work, surface reminders or relevant information when enabled, and act as a dependable hands-free interface for the PC. Proactive actions should be configurable and transparent.
- **Privacy and reliability:** prefer local, open models and local speech processing where practical; do not require a paid AI API key for core app and voice actions; keep mic state visible; ask before consequential actions; and stop microphone and background work when Chaos exits.

“Full sentient Friday” is the aspirational phrase for the experience, not a factual claim that Chaos can be conscious. Current software and machine-learning systems do not establish sentience, and this project cannot promise it. The buildable engineering target is a capable, personalized, context-aware assistant that can plan and use tools while remaining observable and under the user's control.

There are practical limits to the “all-in-one” goal. Gemini, ChatGPT, Claude, and Grok are separate proprietary services and models; an open-source GitHub project cannot simply combine their weights, licenses, or full capabilities. A no-key, local-first Chaos can integrate open models and tools and aim for a broad comparable feature set, but its quality, speed, and multimodal abilities will depend on the models available, PC hardware, and the model licenses. Optional connections to hosted assistants could be considered separately, but would need each provider's supported access and may require credentials or have usage limits. The current prototype is only an early foundation and does not yet provide the conversational breadth described above.

## 9. Requirements and requested features

- Manual run from Python; closing the window fully stops Chaos.
- Wake phrases: “Hey Chaos,” “Okay Chaos,” and “Let’s Cause Chaos.” No full-command transcription before a wake phrase; idle audio remains local and is not intentionally saved or uploaded.
- Local, responsive speech recognition, with a clear recovery path after a missed or misheard phrase.
- Flexible app-name matching (including small pronunciation/spelling mistakes), app discovery, and a way to teach local aliases.
- Open Notepad, Chrome, Claude as the installed desktop app, other installed apps, and named folders.
- Find folders such as Downloads and allow a user to resolve duplicate names.
- Google search in Chrome for spoken questions or explicit searches; optionally choose a Chrome profile by name.
- Spotify song lookup from speech. The current action opens Spotify search; direct account playback control is not implemented.
- Use local/pretrained models without requiring a paid/external AI API key. Local model availability is a setup/runtime requirement, not guaranteed merely by having a model name in config.
- Provide setup, progress, known issues, and future-scope documentation.

## 10. Current errors and problems

Observed in the supplied screenshots or current verification:

1. **Windows shows the microphone as active while Chaos waits for the wake phrase.** This is consistent with the current `sounddevice.InputStream`, which stays open to feed the software wake detector. Full transcription is not the same as wake detection, but Windows correctly reports that the microphone is in use.
2. **Ollama is not currently verified as usable.** It was unreachable in the screenshots. A later `ollama list` attempt failed while starting the server because access to Ollama log files was denied. Natural-language questions and requests that need the local model then show an error. Direct app launching does not require Ollama.
3. **Speech recognition can mishear a phrase or names.** The screenshots contain a likely mis-transcription. A local small model is not error-free, and a wrong transcript can make intent selection fail.
4. **Folder requests did not accept common word order, and a reply of “1” did not select the first duplicate.** Code changes now cover those flows; the parser and selection helpers pass unit tests. A real GUI/microphone selection has not been manually exercised in this report.
5. **A user-reported wake attempt previously became stuck or failed to submit.** Recovery paths reset after timeout, empty input, and transcription errors, but only real device testing can confirm the listener recovers in the user's environment.
6. **Claude launch needs validation on the user's Windows installation.** The Start-menu screenshot confirms the app is installed. Current code searches Windows app entries and shortcuts, including pinned Start-menu shortcuts, but this report did not launch the app on the user's desktop.

## 11. Recurring or unresolved errors

- **Always-on wake detection versus no mic-in-use indicator:** these conflict with the present Python design. If Chaos listens for “Hey Chaos,” some capture mechanism must monitor audio. Closing the mic means it cannot hear the wake phrase. Windows documents a lower-power hardware keyword-spotter path, but it depends on hardware, drivers, and Windows voice-activation integration. The current Python `sounddevice` capture does not use that hardware wake path. Microsoft describes the hardware keyword spotter and voice-activation audio stack [here](https://learn.microsoft.com/windows-hardware/drivers/audio/voice-activation-mva). Windows may show the assistant mic indicator after activation; it does not mean the active-wake UX necessarily keeps the app-level capture stream closed [in Microsoft's Windows 10 voice activation description](https://learn.microsoft.com/en-us/previous-versions/windows/it-pro/windows-10/configuration/cortana-at-work/cortana-at-work-overview).
- **Wake-word false negatives and ASR substitutions:** local models trade speed, memory, and accuracy. Aliases and app matching cannot recover the intended phrase if transcription loses it entirely.
- **Ollama connection/model errors:** no local LLM behavior is available unless Ollama is running, reachable, and has the configured model pulled. The CLI exists, but its server/list operation hit Windows access-denied log errors during this report. This surfaced repeatedly in the screenshot. Direct deterministic commands continue to work independently.
- **Native app discovery and launch differences across Windows setups:** Start-menu entries, packaged app IDs, shortcut targets, and per-user installs vary. The Claude tile establishes installation but not that the current resolver chooses the correct launch target on this computer.
- **No broad computer-control/learning model:** learned aliases are a small user-correction map, not online model training. Chaos cannot autonomously learn arbitrary app workflows or control every UI.

## 12. Future scope

1. Test the updated wake, folder, app, and close behavior on the actual Windows 10 PC with the user's microphone.
2. Measure the wake listener's CPU use and false-trigger rate while idle. If the microphone indicator must stay off before wake, investigate whether the laptop's audio hardware/driver and Windows build expose supported OS-managed voice activation to a desktop app. If not, decide between the present wake-word behavior and a push-to-talk mode with the mic closed while idle.
3. Confirm Ollama is installed, running, and has `qwen3.5:2b`; provide an understandable startup/status message when the local AI service is unavailable.
4. Improve robustness with transcript confidence/clarification, repeat-command recovery, local app/folder learning, and more varied speech samples from the user.
5. Verify installed app discovery (especially Claude), Chrome profile selection, Google search, and Spotify behavior end-to-end.
6. Add safe, narrow integrations for more actions only after defining and testing each action; do not give a local model unrestricted shell execution.
7. Rebuild and verify an installable package with a normal Windows uninstall entry only if the user returns to wanting a packaged app. The current workflow is running the Python source directly.
