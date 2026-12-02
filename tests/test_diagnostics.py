import tempfile
import unittest
import uuid
from pathlib import Path

from kiosk.delivery.protocol import DeliveryError
from kiosk.diagnostics import DiagnosticStore, KEEP_SECONDS, batch


class DiagnosticStoreTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'diagnostics.sqlite'
        self.now = 1800000000
        self.store = DiagnosticStore(self.path, clock=lambda: self.now, rows=4, source_rows=2)
        self.group = 'group-one'
        self.source = 'device:screen-one'
        self.session = uuid.uuid4().hex

    def event(self, sequence, level='info'):
        return dict(id=uuid.uuid4().hex, occurred_at=self.now - 120, session_id=self.session,
                    seq=sequence, level=level, component='android_lifecycle',
                    code='uncaught_exception' if level == 'critical' else 'process_start', version='12')

    def test_restart_expiry_and_critical_retention(self):
        crash = self.event(1, 'critical')
        steps = [crash, self.event(2), self.event(3)]
        for event in steps:
            self.store.accept(self.group, self.source, batch({'events': [event]}, 'device'))
        reopened = DiagnosticStore(self.path, clock=lambda: self.now)
        data = reopened.snapshot(self.group, {'session': self.session})
        self.assertEqual([item['seq'] for item in data['events']], [3, 1])
        self.assertEqual(data['incidents'][0]['count'], 1)
        self.assertEqual(reopened.snapshot('group-two', {})['events'], [])
        self.now += KEEP_SECONDS + 1
        self.assertEqual(reopened.snapshot(self.group, {})['events'], [])

    def test_id_conflict_rolls_back_whole_batch(self):
        first = self.event(1)
        self.store.accept(self.group, self.source, [first])
        with self.assertRaisesRegex(DeliveryError, 'diagnostics_id_conflict'):
            self.store.accept(self.group, self.source, [self.event(2), dict(first, seq=3)])
        self.assertEqual([item['seq'] for item in self.store.snapshot(self.group, {})['events']], [1])

    def test_outbox_acknowledgement_is_scoped(self):
        event = dict(self.event(1), component='server_maintenance', code='started')
        self.store.accept(self.group, 'maintenance', batch({'events': [event]}, 'maintenance'))
        self.assertEqual(self.store.pending(self.group), [event])
        self.store.acknowledge('group-two', [event['id']])
        self.assertEqual(self.store.pending(self.group), [event])
        self.store.acknowledge(self.group, [event['id']])
        self.assertEqual(self.store.pending(self.group), [])
