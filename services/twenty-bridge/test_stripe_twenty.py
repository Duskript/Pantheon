"""Stripe milestone contract. 

## Scope
Run `python3 -m unittest test_stripe_twenty` offline. No payment or CRM API is invoked.

## Accounting invariants
Only paid cents reduce principal. A duplicate record is not a second payment.
Reject the wrong merchant mode, currency, company, or opportunity before posting.
"""
import unittest
from importlib.util import find_spec


class BillingTests(unittest.TestCase):
    def setUp(self):
        self.assertIsNotNone(find_spec('stripe_twenty'), 'Stripe bridge not installed')
        import stripe_twenty
        self.b = stripe_twenty
        self.invoice = dict(id='in_example', currency='usd', status='open', amount_paid=0,
                            amount_remaining=50000, total=50000, customer='cus_example',
                            livemode=True, metadata={'milestone':'assessment','twenty_opportunity':'deal'})

    def summary(self, *rows):
        return self.b.summary(rows, 'deal', 'cus_example', 532400)

    def test_not_paid_on_creation(self):
        data = self.summary(self.invoice)
        self.assertEqual(data['stripeDue']['amountMicros'], 500000000)
        self.assertEqual(data['stripeProjectBalance']['amountMicros'], 5324000000)

    def test_paid_once_even_on_replay(self):
        pay = dict(self.invoice, status='paid', amount_paid=50000, amount_remaining=0)
        data = self.summary(pay, pay)
        self.assertEqual(data['stripeProjectBalance']['amountMicros'], 4824000000)
        self.assertEqual(data['stripePaid']['amountMicros'], 500000000)
        self.assertEqual(data['stripeDue']['amountMicros'], 0)

    def test_draft_or_void_not_due(self):
        for status in ['draft', 'void']:
            self.assertEqual(self.summary(dict(self.invoice,status=status))['stripeDue']['amountMicros'], 0)

    def test_reject_unrelated(self):
        for update in [dict(livemode=False), dict(customer='cus_other'),dict(currency='eur'),dict(metadata={})]:
            with self.assertRaises(ValueError):
                self.summary(dict(self.invoice, **update))

    def test_never_autosend(self):
        form = self.b.invoice_form('cus_example', 'deal', 'assessment','CTR', 'description', 0)
        self.assertIs(form['auto_advance'], False)
        self.assertEqual(form['payment_settings']['payment_method_types'], ['card','us_bank_account'])
        self.assertEqual(form['collection_method'], 'send_invoice')
        self.assertEqual(form['pending_invoice_items_behavior'], 'exclude')
        self.assertEqual(form['metadata']['twenty_opportunity'], 'deal')

    def test_scoped_actions(self):
        with self.assertRaises(ValueError):
            self.b.action('invoices/in_abc/send', {})
        self.assertEqual(self.b.action('invoices/in_abc/finalize', {'auto_advance':False}),
                         ('FINALIZE_INVOICE', {'auto_advance':False, 'invoice_id':'in_abc'}))
        with self.assertRaises(ValueError):
            self.b.action('invoices/in_abc/finalize', {'auto_advance':True})

    def test_other_milestones(self):
        pay = dict(self.invoice, status='paid', amount_paid=50000, amount_remaining=0)
        second = dict(self.invoice,id='in_b',total=269400, amount_remaining=269400,
                      metadata={'twenty_opportunity':'deal','milestone':'order'})
        data = self.summary(second, pay)
        self.assertEqual(data['stripeDue']['amountMicros'],2694000000)
        self.assertEqual(data['stripeProjectBalance']['amountMicros'],4824000000)
        self.assertIn('assessment',data['stripeInvoices'])

    def test_duplicate_milestone_blocks(self):
        with self.assertRaises(ValueError):
            self.summary(self.invoice,dict(self.invoice,id='in_another'))


if __name__ == '__main__':
    unittest.main()