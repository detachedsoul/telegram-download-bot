import unittest
from scripts.check_no_secrets import PATTERNS, forbidden_path


class RepositorySafetyTests(unittest.TestCase):
    def test_credential_and_runtime_paths_are_blocked(self):
        for path in ('.env', '.env.local', 'account.session', 'bot.session-journal',
                     'data/wifi-links.json', 'custom/zip-checkpoints/token.json',
                     'downloads/batch/file.mp4', 'custom/Downloads/file.pdf',
                     'account.sqlite3', 'key.pem', '.venv/config'):
            with self.subTest(path=path):
                self.assertTrue(forbidden_path(path))

    def test_source_and_empty_templates_are_allowed(self):
        for path in ('.env.example', '.env.template', 'app/bot.py', 'README.md',
                     '.github/workflows/tests.yml'):
            self.assertFalse(forbidden_path(path))

    def test_token_pattern_detects_synthetic_value(self):
        # Construct values at runtime so the source itself contains no token-like secret.
        value = b'123456789' + b':' + b'A'*40
        self.assertTrue(dict(PATTERNS)['Telegram bot token'].search(value))

    def test_configured_hash_pattern_detects_synthetic_value(self):
        value = b'TELEGRAM_API_HASH=' + b'a'*32 + b'\n'
        self.assertTrue(dict(PATTERNS)['configured API hash'].search(value))

    def test_session_pattern_detects_synthetic_value(self):
        value = b'StringSession(' + b"'" + b'A'*200 + b"')"
        self.assertTrue(dict(PATTERNS)['embedded account StringSession'].search(value))

    def test_private_key_pattern_detects_synthetic_marker(self):
        value = b'-----BEGIN ' + b'PRIVATE KEY-----'
        self.assertTrue(dict(PATTERNS)['private key block'].search(value))


if __name__ == '__main__':
    unittest.main()
