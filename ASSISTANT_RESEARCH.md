# Open-source assistant review for Chaos

Reviewed 6 December 2026. This is a focused shortlist of projects with useful, verifiable ideas for a Windows voice assistant, not an exhaustive list of every GitHub repository named Jarvis, Friday, or Ultron. A repository can demonstrate an approach without being a safe or practical dependency to copy wholesale.

## Verdict

There is no single project in this shortlist that is a clear drop-in replacement for Chaos. OpenVoiceOS is the strongest established example of a modular skills-and-intents architecture, while the Windows-first projects are closer to Chaos's target but are smaller, newer, or have hardware and maturity caveats. Keep Chaos's current Windows-specific code and borrow the modular action model, correction feedback, local speech pipeline, and permission boundaries.

## Shortlist

| Project | Useful elements | Fit for Chaos | Limits / decision |
|---|---|---|---|
| [OpenVoiceOS](https://github.com/OpenVoiceOS/OpenVoiceOS) | Modular intents, installable skills, replaceable voice services, desktop/media/internet skills; can be configured for offline use. | Best architecture reference for growing beyond a handful of built-in commands. | A broad assistant platform with a Linux/device-oriented ecosystem. Adopting the whole stack would be a large rewrite of this Windows app. Borrow its skills/action separation, not its runtime. |
| [Friday](https://github.com/iMJash05/friday) | Local Qwen-based planning, voice pipeline, add-ons, and a capability gate around actions that touch files, the computer, or network. | Strongest reference for safe local tool routing. | A separate assistant and model/runtime setup. Keep Chaos's explicit action allowlist rather than importing Friday wholesale. |
| [BuddyQ](https://github.com/jaknak13-source/BuddyQ) | Windows-first local voice assistant; Faster-Whisper, local LLM endpoint, tools for web search, notes, weather, and screen/vision. | Closest feature match for an all-local PC assistant with a growing tool set. | Small/new project; its README is a project claim, not an independent quality evaluation. Borrow the provider/tool boundaries only after reviewing code and licenses for any copied implementation. |
| [Ari VoiceCommand](https://github.com/DO0OG/Ari-VoiceCommand) | Windows voice control, local Whisper/Ollama/CosyVoice, memory search, plugins, and agent workflows. | Useful examples for separating memory, integrations, and voice handling. | Broad dependency stack and larger integration surface; don't import blindly into this small Python app. |
| [Sentry](https://github.com/alekslime/Sentry) | Local Windows assistant that listens, uses screen context, and talks back. | Potential future reference for asking about or acting on the visible screen. | Its own README identifies major voice interaction capabilities as still in progress; screen control is not needed for the initial app/search/music use cases. |
| [Silky](https://github.com/chaoticrs/silky) | Wake word, local models, real tools, local ASR, and turn-taking components. | Good reference for a full offline audio loop. | Its README's performance example uses a laptop with 16 GB RAM and an RTX 3050 and says voice tests are limited. That is a poor hardware assumption for this PC (8 GB RAM, 4 logical CPU threads). |
| [GriffinX](https://github.com/Felix-au/GriffinX-Your-Local-AI-Assistant) | Faster-Whisper + local Qwen + Piper; feedback cache, macros, and Windows automation. | Best example in this list of correcting/remembering successful command mappings. | Push-to-talk and a roughly 2.5 GB Qwen 3 4B model are a mismatch for this PC's always-available wake workflow and memory budget. Borrow explicit user corrections, not that model requirement. |
| [Leon](https://github.com/leon-ai/leon) | Tools, context, memory, and agentic execution; active 2.0 developer preview. | Useful longer-term reference for memory and reusable skills. | The project describes its desktop app as a forthcoming alpha, so it is not a ready-made Windows desktop assistant to install. |
| [Open Interpreter](https://github.com/OpenInterpreter/open-interpreter) | Natural-language computer-use and local-model options. | Useful as a reference for rich computer control. | General computer/code execution is broader than Chaos needs and needs careful sandboxing/confirmation. Do not give a voice model unrestricted shell or arbitrary code execution. |

## Features to carry into Chaos

1. **Separate wake detection from command transcription.** The wake detector uses Vosk's small English model with a constrained grammar for Chaos's three phrases; it runs locally and recognized each phrase once in the supplied recording. Commands use Faster-Whisper `tiny.en` locally. On the 15.47-second sample, transcription took 2.6 seconds cold and 0.84 seconds warm; it recognized Claude and Chrome but swapped their order, and misheard “let's cause” as “let's call” and “what's” as “watch.” The model is stored in the project, so no speech API key or audio upload is needed. Larger Whisper models may improve accuracy but consume more storage, RAM, and CPU. No speech model guarantees perfect recognition.
2. **Action/skill registry.** Keep language understanding separate from the code that performs actions. Each skill should declare a name, required fields, and a narrow executor. Add skills for app launch, folders, Google search, Chrome profile selection, and music as separate actions. This is the main design idea taken from OpenVoiceOS and the Windows tool-oriented projects.
3. **Feedback-based correction memory.** Chaos already lets the user teach an app alias and stores it locally in `%APPDATA%\Chaos\learned_aliases.json`. Extend this only with explicit corrections or confirmed successful actions. That is useful personalization, not model retraining or general machine learning.
4. **Capability boundaries.** Keep generated intent inside a validated set of actions and validate each target before execution. Friday's capability-gate idea is relevant. Do not let an LLM turn a voice request directly into arbitrary PowerShell or Python.
5. **Graceful local limits.** Keep model inference on-device by default, and clearly say when an action needs internet or app-specific authorization. A local model has no per-request API quota, but it is limited by CPU, memory, model speed, and the model's license.
6. **Explicit lifecycle.** Chaos is a manually launched desktop process: closing the window must stop its microphone listener. This was already fixed in the app; do not add auto-start or a hidden tray listener back unless explicitly requested.

## Already present in this checkout

- Local Faster-Whisper command transcription and local Ollama intent handling; no speech API key is needed.
- Local Vosk wake detection, with manual launch and close-to-stop microphone lifecycle.
- Dynamic Windows Start menu app discovery plus PATH/System32 app resolution (including Notepad), folder search, Chrome profile lookup, Google search, website opening, and Spotify song search.
- Wake phrase retries and native-only app targets; an unresolved Claude Desktop launcher no longer silently redirects `open Claude` to the website.
- Locally saved app-name corrections taught by the user.

The current Spotify action opens the Spotify search result; it does not guarantee starting playback. Direct playback depends on Spotify's own integration/authorization. Natural-language intent parsing is local and model-based, but available actions remain deliberately limited.

## What “unlimited pre-trained models from GitHub” gets wrong

GitHub distributes source code, model weights, or both; it does not provide infinite compute. Local models avoid a vendor's per-request quota, but they still consume this laptop's CPU, RAM, storage, and battery. Some weights also have usage conditions. The assistant model is not continuously learning from the user's voice: the current alias file stores explicit corrections and does not update neural model weights.

## Upgrade status and next step

The first upgrade is in `chaos.py`: the allowed action names, model-facing descriptions, and narrow executors are declared together in `SKILL_REGISTRY`. The schema given to the local model is generated from that registry, so adding a capability no longer means editing a second hardcoded intent list and a long dispatch chain. The wake detector was switched to Vosk after it recognized all three wake phrases from the supplied sample while the prior Sherpa keyword model detected none. Command transcription is local Faster-Whisper; the local `tiny.en` weights are now cached in this workspace. This is an in-process skill registry, not a third-party plugin loader.

The correction flow now carries the immediately previous spoken app phrase into the local model. A clear follow-up such as “No, I meant Google Chrome” can save that phrase as a local alias, after checking that the corrected app is installed or configured. The flow has isolated automated coverage; actual microphone accuracy still needs a live check on this PC. Keep search and playback as distinct capabilities, and add integrations behind narrow executors. Do not replace the speech backend or add a second large model until measured checks on this laptop show a clear improvement.
