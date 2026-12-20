import unittest
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timezone
from app.core import Item, build_plan, safe_name, validate_pattern, message_item


def item(n=1, name="lesson.pdf"):
    return Item(n, name, 123, "2026-12-11T10:00:00+00:00")

class NamingTests(unittest.TestCase):
    def test_pattern(self):
        result = build_plan([item()], "{chat}_{n:03d}_{stem}{ext}", "My Group", {})
        self.assertEqual(result, ["My Group_001_lesson.pdf"])

    def test_all_fields(self):
        self.assertEqual(build_plan([item()], "{date}-{id}-{n}{ext}", "G", {}), ["2026-12-11-1-1.pdf"])

    def test_override(self):
        self.assertEqual(build_plan([item()], "{stem}{ext}", "G", {"1": "Custom.pdf"}), ["Custom.pdf"])

    def test_case_insensitive_duplicates(self):
        names = build_plan([item(1, "a.pdf"), item(2, "A.pdf"), item(3, "a.pdf")], "{stem}{ext}", "G", {})
        self.assertEqual(names, ["a.pdf", "A (2).pdf", "a (3).pdf"])

    def test_collision_with_existing_suffix(self):
        names = build_plan([item(1, "a.pdf"), item(2, "a (2).pdf"), item(3, "a.pdf")], "{stem}{ext}", "G", {})
        self.assertEqual(names[-1], "a (3).pdf")

    def test_traversal_and_invalid_characters(self):
        result = safe_name('../../test\\file?:*.pdf')
        self.assertNotIn('/', result)
        self.assertNotIn('\\', result)
        self.assertNotIn(':', result)
        self.assertNotEqual(result, '..')

    def test_reserved_windows_names(self):
        self.assertEqual(safe_name("CON.txt"), "_CON.txt")
        self.assertEqual(safe_name("aux.PDF"), "_aux.PDF")

    def test_unicode_length_and_extension(self):
        value = safe_name("📚"*200 + ".pdf")
        self.assertLessEqual(len(value.encode()), 180)
        self.assertTrue(value.endswith(".pdf"))

    def test_no_extension(self):
        self.assertEqual(build_plan([item(1, "README")], "{stem}{ext}", "G", {}), ["README"])

    def test_bad_patterns(self):
        for pattern in ("{n.__class__}", "{stem[0]}", "{secret}", "{n:100000d}", "{n!r}", "{stem:50}", "{", "", "{n:03f}"):
            with self.subTest(pattern=pattern), self.assertRaises(ValueError):
                validate_pattern(pattern)

    def test_literal_braces(self):
        self.assertEqual(build_plan([item()], "{{lesson}}_{n:03d}{ext}", "G", {}), ["{lesson}_001.pdf"])

    def test_empty_sanitized_name(self):
        self.assertEqual(safe_name("... "), "file")

    def test_many_duplicates(self):
        names = build_plan([item(n) for n in range(200)], "{stem}{ext}", "G", {})
        self.assertEqual(len(set(n.casefold() for n in names)), 200)

    def test_message_filename_fallback(self):
        message = SimpleNamespace(file=SimpleNamespace(name=None, ext=".jpg", size=4), id=12, date=datetime.now(timezone.utc))
        self.assertEqual(message_item(message).original, "media_12.jpg")

    def test_non_file_message(self):
        self.assertIsNone(message_item(SimpleNamespace(file=None)))

if __name__ == '__main__':
    unittest.main()
