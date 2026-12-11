"""Local, isolated checks for Chaos skill routing and app-name corrections."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import chaos


class SkillRegistryTests(unittest.TestCase):
    def test_every_registered_skill_has_a_description_and_executor(self):
        self.assertTrue(chaos.SKILL_REGISTRY)
        for name, skill in chaos.SKILL_REGISTRY.items():
            with self.subTest(skill=name):
                self.assertTrue(skill["description"])
                self.assertTrue(callable(skill["executor"]))

    def test_folder_request_accepts_folder_after_name_with_optional_drive(self):
        config = {"apps": {}, "projects": {}}
        with patch.object(chaos, "find_folder", return_value="Mock folder opened.") as find_folder:
            self.assertEqual(
                chaos._handle_deterministic("open Downloads folder", config),
                "Mock folder opened.",
            )
            find_folder.assert_called_once_with("Downloads", None, config)
            find_folder.reset_mock()
            self.assertEqual(
                chaos._handle_deterministic("open download folder in C drive", config),
                "Mock folder opened.",
            )
            find_folder.assert_called_once_with("download", "C", config)

    def test_numbered_folder_choices_can_be_extracted_and_selected(self):
        message = (
            "I found more than one folder. Choose a number:\n"
            "  1. C:\\Users\\Administrator\\Downloads\n"
            "  2. C:\\Users\\Public\\Downloads"
        )
        choices = chaos.extract_folder_choices(message)
        self.assertEqual(len(choices), 2)
        self.assertEqual(choices[0], "C:\\Users\\Administrator\\Downloads")
        self.assertEqual(chaos.folder_choice_index("1", len(choices)), 0)
        self.assertEqual(chaos.folder_choice_index("the second one", len(choices)), 1)
        self.assertIsNone(chaos.folder_choice_index("3", len(choices)))

    def test_downloads_prefers_the_signed_in_users_known_folder(self):
        with tempfile.TemporaryDirectory() as directory:
            downloads = Path(directory) / "Downloads"
            downloads.mkdir()
            with (
                patch.object(chaos.Path, "home", return_value=Path(directory)),
                patch.object(chaos.os, "startfile") as startfile,
            ):
                result = chaos.find_folder("download", None, {
                    "folder_search_roots": [directory],
                })

        self.assertIn("Opening Downloads", result)
        startfile.assert_called_once_with(str(downloads))

    def test_spelling_error_prefers_installed_app_before_custom_website(self):
        config = {"apps": {"Claude": "https://claude.ai/"}, "projects": {}}
        with (
            patch.object(chaos, "learned_alias_target", return_value=None),
            patch.object(chaos, "find_start_menu_app", side_effect=[None, "Claude app id"]),
            patch.object(chaos, "installed_app_names", return_value=[]),
            patch.object(chaos, "launch", return_value="Mock app opened.") as launch,
        ):
            result = chaos.open_target("Cluade", config)

        self.assertEqual(result, "Mock app opened.")
        launch.assert_called_once_with("shell:AppsFolder\\Claude app id")

    def test_configured_website_remains_fallback_when_native_app_is_absent(self):
        config = {"apps": {"Claude": "https://claude.ai/"}, "projects": {}}
        with (
            patch.object(chaos, "find_start_menu_app", return_value=None),
            patch.object(chaos, "launch", return_value="Mock website opened.") as launch,
        ):
            result = chaos.open_target("Claude", config)

        self.assertEqual(result, "Mock website opened.")
        launch.assert_called_once_with("https://claude.ai/")

    def test_native_only_app_is_opened_when_installed(self):
        config = {"apps": {}, "native_apps": ["Claude"], "projects": {}}
        with (
            patch.object(chaos, "find_start_menu_app", return_value="Claude.App_123!App"),
            patch.object(chaos, "launch", return_value="Mock native app opened.") as launch,
        ):
            result = chaos.open_target("Claude", config)

        self.assertEqual(result, "Mock native app opened.")
        launch.assert_called_once_with("shell:AppsFolder\\Claude.App_123!App")

    def test_native_only_app_does_not_silently_open_website_when_missing(self):
        config = {"apps": {}, "native_apps": ["Claude"], "projects": {}}
        with (
            patch.object(chaos, "find_start_menu_app", return_value=None),
            patch.object(chaos, "resolve_windows_command", return_value=None),
            patch.object(chaos, "launch") as launch,
        ):
            result = chaos.open_target("Claude", config)

        self.assertIn("did not open its website", result)
        launch.assert_not_called()

    def test_start_menu_app_id_is_opened_through_apps_folder(self):
        with (
            patch.object(chaos, "find_start_menu_shortcut", return_value=None),
            patch.object(chaos, "find_start_menu_app", return_value="Claude.App_123!App"),
            patch.object(chaos.os, "startfile") as startfile,
        ):
            result = chaos.launch("Claude")

        self.assertIn("Opening Claude", result)
        startfile.assert_called_once_with("shell:AppsFolder\\Claude.App_123!App")

    def test_pinned_start_menu_shortcut_is_discovered(self):
        with tempfile.TemporaryDirectory() as directory:
            appdata = Path(directory) / "Roaming"
            program_data = Path(directory) / "ProgramData"
            pinned = (
                appdata / "Microsoft" / "Internet Explorer" / "Quick Launch"
                / "User Pinned" / "StartMenu"
            )
            pinned.mkdir(parents=True)
            shortcut = pinned / "Claude.lnk"
            shortcut.touch()
            with (
                patch.dict("os.environ", {"APPDATA": str(appdata), "ProgramData": str(program_data)}),
                patch.object(chaos, "_START_APPS", []),
                patch.object(chaos, "_START_MENU_SHORTCUTS", None),
            ):
                self.assertEqual(chaos.find_start_menu_app("Claude"), str(shortcut))
                self.assertIn("Claude", chaos.installed_app_names())

    def test_system_notepad_is_found_even_if_start_menu_omits_it(self):
        config = {"apps": {}, "projects": {}}
        with tempfile.TemporaryDirectory() as directory:
            system32 = Path(directory) / "System32"
            system32.mkdir()
            notepad = system32 / "notepad.exe"
            notepad.touch()
            with (
                patch.dict("os.environ", {"WINDIR": directory}),
                patch.object(chaos, "find_start_menu_app", return_value=None),
                patch.object(chaos, "installed_app_names", return_value=[]),
                patch.object(chaos.shutil, "which", return_value=None),
                patch.object(chaos, "launch", return_value="Mock Notepad opened.") as launch,
            ):
                result = chaos.open_target("Notepad", config)

        self.assertEqual(result, "Mock Notepad opened.")
        self.assertEqual(launch.call_count, 1)
        self.assertEqual(launch.call_args.args[0].casefold(), str(notepad).casefold())

    def test_app_name_is_extracted_before_asr_repeated_filler(self):
        with (
            patch.object(chaos, "find_start_menu_app", side_effect=[None, "Notepad.App!App"]),
            patch.object(chaos, "launch", return_value="Mock Notepad opened.") as launch,
        ):
            result = chaos.open_target(
                "Notepad there is Notepad or Notepad",
                {"apps": {}, "projects": {}},
            )

        self.assertEqual(result, "Mock Notepad opened.")
        launch.assert_called_once_with("shell:AppsFolder\\Notepad.App!App")

    def test_simple_misspelled_app_request_bypasses_ollama(self):
        config = {
            "apps": {"Claude": "https://claude.ai/"},
            "projects": {},
            "assistant": {"enabled": True},
        }
        with (
            patch.object(chaos, "learned_alias_target", return_value=None),
            patch.object(chaos, "find_start_menu_app", return_value=None),
            patch.object(chaos, "installed_app_names", return_value=[]),
            patch.object(chaos, "launch", return_value="Mock app opened."),
            patch.object(chaos, "ask_local_assistant") as ollama,
        ):
            result = chaos.handle("open Cluade", config)

        self.assertEqual(result, "Mock app opened.")
        ollama.assert_not_called()

    def test_polite_open_request_is_still_routed_directly(self):
        config = {"apps": {}, "native_apps": [], "projects": {}, "assistant": {"enabled": True}}
        with (
            patch.object(chaos, "open_target", return_value="Mock app opened.") as open_target,
            patch.object(chaos, "ask_local_assistant") as ollama,
        ):
            result = chaos.handle("Could you open Notepad", config)

        self.assertEqual(result, "Mock app opened.")
        open_target.assert_called_once_with("Notepad", config)
        ollama.assert_not_called()

    def test_unmatched_direct_open_does_not_wait_for_local_llm(self):
        config = {"apps": {}, "native_apps": [], "projects": {}, "assistant": {"enabled": True}}
        with (
            patch.object(chaos, "find_start_menu_app", return_value=None),
            patch.object(chaos, "resolve_windows_command", return_value=None),
            patch.object(chaos, "installed_app_names", return_value=[]),
            patch.object(chaos, "learned_alias_target", return_value=None),
            patch.object(chaos, "ask_local_assistant") as ollama,
        ):
            result = chaos.handle("open An App That Is Not Installed", config)

        self.assertIn("I don’t know", result)
        ollama.assert_not_called()

    def test_explicit_domain_open_stays_a_fast_website_action(self):
        config = {"apps": {}, "native_apps": [], "projects": {}, "assistant": {"enabled": True}}
        with (
            patch.object(chaos, "launch", return_value="Mock website opened.") as launch,
            patch.object(chaos, "ask_local_assistant") as ollama,
        ):
            result = chaos.handle("open claude.ai", config)

        self.assertEqual(result, "Mock website opened.")
        launch.assert_called_once_with("https://claude.ai")
        ollama.assert_not_called()

    def test_ambiguous_spelling_requests_clarification_instead_of_opening(self):
        config = {
            "apps": {
                "Notepad Plus": "notepad-plus.exe",
                "Notepad Pro": "notepad-pro.exe",
            },
            "projects": {},
        }
        with (
            patch.object(chaos, "learned_alias_target", return_value=None),
            patch.object(chaos, "find_start_menu_app", return_value=None),
            patch.object(chaos, "installed_app_names", return_value=[]),
            patch.object(chaos, "resolve_windows_command", return_value=None),
            patch.object(chaos, "launch") as launch,
        ):
            result = chaos.open_target("Notepad", config)

        self.assertIn("several apps", result)
        launch.assert_not_called()

    def test_follow_up_correction_teaches_the_previous_spoken_app_name(self):
        config = {
            "apps": {"Google Chrome": "chrome.exe"},
            "projects": {},
            "assistant": {"enabled": True},
        }
        with tempfile.TemporaryDirectory() as directory:
            aliases_file = Path(directory) / "learned_aliases.json"
            with (
                patch.object(chaos, "LEARNED_ALIASES", aliases_file),
                patch.object(chaos, "installed_app_names", return_value=["Google Chrome"]),
                patch.object(chaos, "find_start_menu_app", return_value=None),
                patch.object(chaos, "resolve_windows_command", return_value=None),
                patch.object(chaos, "launch", return_value="Opening Google Chrome."),
                patch.object(chaos, "_LAST_APP_REQUEST", ""),
            ):
                def assistant_reply(command, _config, previous_app_request=""):
                    if command == "open Chroome":
                        return {
                            "intent": "open_app",
                            "target": "Google Chrome",
                            "value": "",
                            "profile": "",
                            "reply": "",
                        }
                    self.assertEqual(command, "No, I meant Google Chrome")
                    self.assertEqual(previous_app_request, "Chroome")
                    return {
                        "intent": "learn_alias",
                        "target": previous_app_request,
                        "value": "Google Chrome",
                        "profile": "",
                        "reply": "",
                    }

                with patch.object(chaos, "ask_local_assistant", side_effect=assistant_reply):
                    self.assertEqual(chaos.handle("open Chroome", config), "Opening Google Chrome.")
                    result = chaos.handle("No, I meant Google Chrome", config)

            self.assertIn("remember", result.casefold())
            self.assertEqual(
                json.loads(aliases_file.read_text(encoding="utf-8")),
                {"Chroome": "Google Chrome"},
            )


class VoiceInputTests(unittest.TestCase):
    def test_config_uses_the_installed_local_speech_model(self):
        speech = chaos.load_config()["speech_recognition"]
        model_path = chaos.ROOT / speech["model"]

        self.assertEqual(speech["backend"], "faster-whisper")
        self.assertTrue(model_path.is_dir())
        self.assertTrue(speech["keep_model_loaded"])

    def test_wake_detector_recognizes_each_supported_phrase(self):
        for text in (
            "hey chaos",
            "okay chaos",
            "let's cause chaos",
        ):
            with self.subTest(text=text):
                self.assertTrue(chaos.wake_phrase_detected(text))

    def test_wake_detector_accepts_common_chaos_pronunciation_errors(self):
        for text in ("hey gayos", "okay gayos", "hey gas", "okay gas"):
            with self.subTest(text=text):
                self.assertTrue(chaos.wake_phrase_detected(text))

    def test_mispronounced_wake_phrase_is_removed_before_command_routing(self):
        self.assertEqual(chaos.strip_wake_phrase("Hey Gayos, open Notepad"), "open Notepad")

    def test_wake_detector_does_not_trigger_on_unrelated_speech(self):
        self.assertFalse(chaos.wake_phrase_detected("open Chrome and search Chaos"))

if __name__ == "__main__":
    unittest.main()
