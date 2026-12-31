import base64
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import distributor_shipment_intake as intake

NOTICE = (f'From: Zach <{intake.SENDER}>\n\nThis order shipped today and can be Invoiced:\n'
          'https://portal.koval-distillery.com/#/warehouse/incoming-orders/view/42\n')


class ShipmentTest(unittest.TestCase):
    def test_trigger(self):
        self.assertEqual(intake.shipment_orders(NOTICE.encode()), ['42'])
        for text in [NOTICE.replace('shipped', 'ready to ship'),
                     NOTICE.replace(intake.SENDER, 'other@example.com'),
                     NOTICE.replace('This order', '---------- Forwarded message ---------\nThis order')]:
            self.assertEqual(intake.shipment_orders(text.encode()), [])

    def test_duplicate_notice(self):
        packets = {}
        def fake_php(script, data, *args):
            if 'known' in data:
                ids = ['a', 'b']
                return {'ids': ids, 'messages': {key: base64.b64encode(NOTICE.encode()) for key in ids
                                                 if key not in data['known']}}
            if 'packet' in data:
                packet = data['packet']
                self.assertNotIn(packet['dedupe_key'], packets)
                packets[packet['dedupe_key']] = packet
                return {'ok': True}
            return {'existing': data['key'] in packets, 'order': {
                'category': 'Distributor', 'self_dist': 0, 'QB_number': 0}}

        with tempfile.TemporaryDirectory() as folder, patch.object(intake, 'php', fake_php):
            now = datetime.now(timezone.utc)
            intake.poll(Path(folder), now, apply=True)
            self.assertEqual(intake.poll(Path(folder), now, apply=True)['checked'], 0)
            self.assertEqual(list(packets), ['p32-shipment-42'])
            self.assertIn('Read-only', packets['p32-shipment-42']['approval_gates'])
