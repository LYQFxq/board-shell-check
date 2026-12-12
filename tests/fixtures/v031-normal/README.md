# Historical report fixtures for offline verifier tests

These are byte-identical copies of the original 0.3.1 normal GUI export and its native baseline. Their software fields remain 0.3.1. They let the verifier mutation tests run in a clean source checkout without depending on the developer's historical evidence directories.

They are offline test data only. They do not prove 0.3.3 GUI, native-session, visual, recording or physical acceptance. Original reports were not edited. See tests/test_verify_gui_v03.py and scripts/verify_gui_v03.py for the version-specific checks.
