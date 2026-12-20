import tempfile
import unittest
from pathlib import Path
from app.core import Item
from app.ledger import DeliveryLedger


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'delivered.sqlite3'
        self.ledger = DeliveryLedger(self.path)
        self.item = Item(1, 'lesson.pdf', 3, '2026-12-11', 'document:123')

    def tearDown(self):
        self.ledger.close()
        self.temp.cleanup()

    def test_new_item_is_pending(self):
        self.assertFalse(self.ledger.contains(10, -100, self.item))

    def test_receipt_survives_restart(self):
        self.ledger.mark_delivered(10, -100, [self.item])
        self.ledger.close()
        self.ledger = DeliveryLedger(self.path)
        self.assertTrue(self.ledger.contains(10, -100, self.item))

    def test_receipts_are_idempotent(self):
        for _ in range(3):
            self.ledger.mark_delivered(10, -100, [self.item])
        self.assertEqual(self.ledger.count(10), 1)

    def test_other_accounts_or_sources_are_not_skipped(self):
        self.ledger.mark_delivered(10, -100, [self.item])
        self.assertFalse(self.ledger.contains(20, -100, self.item))
        self.assertFalse(self.ledger.contains(10, -200, self.item))

    def test_replaced_media_is_pending(self):
        self.ledger.mark_delivered(10, -100, [self.item])
        changed = Item(1, 'lesson.pdf', 3, '2026-12-11', 'document:456')
        self.assertFalse(self.ledger.contains(10, -100, changed))

    def test_reposted_media_is_distinct_source_message(self):
        self.ledger.mark_delivered(10, -100, [self.item])
        reposted = Item(2, 'lesson.pdf', 3, '2026-12-11', 'document:123')
        self.assertFalse(self.ledger.contains(10, -100, reposted))

    def test_legacy_items_without_media_id_are_supported(self):
        old = Item(1, 'lesson.pdf', 3, '2026-12-11')
        self.ledger.mark_delivered(10, -100, [old])
        self.assertTrue(self.ledger.contains(10, -100, old))

    def test_source_counts(self):
        self.ledger.mark_delivered(10, -100, [self.item])
        self.ledger.mark_delivered(10, -200, [self.item])
        self.assertEqual(self.ledger.count(10), 2)
        self.assertEqual(self.ledger.count(10, -100), 1)

if __name__ == '__main__':
    unittest.main()
