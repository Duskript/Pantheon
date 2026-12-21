"""TheoForge Stripe / Twenty bridge, using the account-scoped Composio proxy.

## Commands
`schema` adds missing nullable fields. `sync` is read-only in Stripe. `draft` builds
one milestone from a Twenty opportunity. `open` locks a checked draft and returns
its invoice number without sending mail. No automatic charging or sending routes.

## Money
Invoice amounts are USD cents, CRM currency amounts are micros. Rebuild from the
current Stripe invoices every time. Gross invoice payments are not net payouts;
refunds and credit notes require review. Track optional support on a separate deal.
"""
import argparse
import fcntl
import itertools
import json
import re
import subprocess
from pathlib import Path
from urllib.parse import urlencode
from uuid import UUID
from twenty_client import Twenty

ACCOUNT = 'acct_1Tjr8eFKCWJ1F9HH'
CONNECTION = 'ca_VgiDgsdA29gJ'
BIN = str(Path.home() / '.local/bin/composio')
STATE = Path.home() / '.local/state/theoforge-stripe'
FIELDS = [('company','stripeCustomerId','Stripe customer ID','TEXT'),
          ('opportunity','stripeInvoiceId','Latest Stripe invoice ID','TEXT'),
          ('opportunity','stripeInvoiceStatus','Latest invoice status','TEXT'),
          ('opportunity','stripeInvoices','Stripe invoice history','TEXT'),
          ('opportunity','stripePaid','Invoice payments (gross)','CURRENCY'),
          ('opportunity','stripeDue','Open invoices due','CURRENCY'),
          ('opportunity','stripeProjectBalance','Project total less payments','CURRENCY')]


def require(ok, why):
    if not ok:
        raise ValueError(why)


def action(path, form):
    if path == 'customers':
        return 'CREATE_CUSTOMER', form
    if path == 'invoices':
        require(form.get('auto_advance') is False and form.get('collection_method')=='send_invoice', 'manual only')
        return 'CREATE_INVOICE', form
    if path == 'invoiceitems':
        require(form.get('invoice'), 'must attach to draft')
        return 'CREATE_INVOICE_ITEM', form
    if re.fullmatch(r'invoices/in_[A-Za-z0-9]+/finalize',path) and form=={'auto_advance':False}:
        return 'FINALIZE_INVOICE', dict(form, invoice_id=path.split('/')[1])
    raise ValueError('disallowed operation')


def stripe(path, form=None, key=None):
    cmd = [BIN,'proxy','https://api.stripe.com/v1/'+path,'--toolkit','stripe','--account',CONNECTION]
    payload = None
    if form is not None:
        slug, data = action(path, form)
        require(key and re.fullmatch('[a-z0-9_-]+',key),'missing operation key')
        cmd = [BIN,'execute','STRIPE_'+slug,'--account',CONNECTION,'-d','-']
        payload = json.dumps(data)
        # CLI actions lack a Stripe idempotency header. Never blindly replay a write.
        with (STATE/(key+'.intent')).open('x') as log:
            log.write(slug)
    proc = subprocess.run(cmd,input=payload,capture_output=True,text=True,timeout=60)
    try:
        v = json.loads(proc.stdout)
    except ValueError:
        raise RuntimeError('Composio failed; check Stripe before retrying') from None
    if v.get('error'):
        err = v['error']
        raise RuntimeError(str(err.get('message','Stripe error') if isinstance(err,dict) else err)[:260])
    if form is not None:
        require(v.get('successful') and v.get('data'), 'check Stripe before retrying')
        v = v['data']
    require(proc.returncode == 0 and v.get('object'), 'unexpected response')
    return v


def listing(resource, **params):
    params['limit'] = 100
    while True:
        page = stripe(resource+'?'+urlencode(params))
        yield from page['data']
        if not page['has_more']:
            break
        params['starting_after'] = page['data'][-1]['id']


def invoice_form(customer,oid,stage,reference,memo,days):
    return {'customer':customer,'currency':'usd','description':memo,'auto_advance':False,
            'collection_method':'send_invoice','days_until_due':days,
            'payment_settings':{'payment_method_types':['card','us_bank_account']},
            'pending_invoice_items_behavior':'exclude',
            'metadata':{'twenty_opportunity':oid,'milestone':stage,'proposal':reference}}


def money(cents):
    return {'amountMicros':cents*10000,'currencyCode':'USD'}


def paid_cents(invoice):
    """Cash actually paid on one invoice, in cents.

    `amount_paid` is the normal source, but Stripe leaves it at 0 on invoices
    marked paid out of band (check/transfer): status becomes `paid` and an
    invoice_payment row carries the money instead. Reconcile from those rows
    only for that case so ordinary card/ACH invoices keep costing zero calls.
    """
    if invoice['status'] == 'void':
        return 0
    if invoice['amount_paid']:
        return invoice['amount_paid']
    if invoice['status'] != 'paid':
        return 0
    rows = stripe('invoice_payments?invoice=' + invoice['id'] + '&limit=20')['data']
    return sum(r.get('amount_paid') or 0 for r in rows if r.get('status') == 'paid')


def summary(rows,oid,customer,contract):
    due = paid = 0
    stages = set()
    lines = []
    invoices = {v['id']:v for v in rows}
    require(invoices, 'no invoices')
    latest = next(iter(invoices.values()))
    for v in invoices.values():
        m = v['metadata']
        require(v['livemode'] and v['currency']=='usd' and v['customer']==customer and
                m.get('twenty_opportunity')==oid and m.get('milestone'), 'invoice binding mismatch')
        stage = m['milestone']
        status = v['status']
        if status != 'void':
            require(stage not in stages, 'duplicate milestone')
            stages.add(stage)
        if status == 'open':
            due += v['amount_remaining']
        if status in ('open','paid','uncollectible'):
            paid += paid_cents(v)
        lines.append(f"{stage}: {v.get('number') or v['id']} | {status} | ${v['total']/100:,.2f} | https://dashboard.stripe.com/invoices/{v['id']}")
    return {'stripeInvoiceId':latest['id'],'stripeInvoiceStatus':latest['status'],
            'stripeInvoices':'\n'.join(lines),'stripePaid':money(paid),'stripeDue':money(due),
            'stripeProjectBalance':money(contract-paid)}


def schema(c):
    def metadata():
        return {o['nameSingular']:o for o in c.request('GET','/rest/metadata/objects')['data']}
    initial = metadata()
    for obj,name,label,kind in FIELDS:
        if not any(f['name']==name for f in initial[obj]['fields']):
            data = dict(objectMetadataId=initial[obj]['id'],name=name,type=kind,label=label,isNullable=True)
            if kind=='CURRENCY':
                data['settings']={'format':'full','decimals':2}
            c.request('POST','/rest/metadata/fields',body=data,retries=0)
    actual = metadata()
    for obj,name,_,kind in FIELDS:
        f = next(f for f in actual[obj]['fields'] if f['name']==name)
        require(f['type']==kind, 'field type mismatch')
        print(name,f['id'])


def get(c,kind,pk):
    table = {'company':'companies','person':'people','opportunity':'opportunities'}[kind]
    return c.request('GET',f'/rest/{table}/{UUID(pk)}')['data'][kind]


def store(c,kind,record,changes):
    delta = {k:v for k,v in changes.items() if record.get(k)!=v}
    if delta:
        c.update('companies' if kind=='company' else 'opportunities',record['id'],delta)
    result = get(c,kind,record['id'])
    require(all(result.get(k)==v for k,v in changes.items()),'CRM readback mismatch')
    return bool(delta)


def total(deal):
    amount = deal['amount']
    require(amount['currencyCode']=='USD' and int(amount['amountMicros'])%10000==0,'not USD cents')
    return int(amount['amountMicros'])//10000


def sync(c):
    groups = {}
    for v in listing('invoices'):
        oid = v['metadata'].get('twenty_opportunity')
        if oid and v['metadata'].get('milestone'):
            groups.setdefault(oid,[]).append(v)
    errors = []
    for oid,rows in groups.items():
        try:
            deal = get(c,'opportunity',oid)
            company = get(c,'company',deal['companyId'])
            changes = summary(rows,oid,company['stripeCustomerId'],total(deal))
            changed = store(c,'opportunity',deal,changes)
            print(oid, changes['stripeInvoiceStatus'],changes['stripeInvoiceId'], 'updated' if changed else 'verified')
            paid = changes['stripePaid']['amountMicros']
            previous = (deal.get('stripePaid') or {}).get('amountMicros') or 0
            if paid>int(previous):
                text = f"Stripe: {deal['name']} invoice payments increased by ${(paid-int(previous))/1000000:,.2f}."
                subprocess.run([str(Path.home()/'.local/bin/hermes'),'send','-t','photon',text],timeout=45,check=True)
        except Exception as e:
            errors.append((oid,str(e)[:140]))
    print('linked deals:',len(groups))
    if errors:
        raise RuntimeError(errors)


def milestone(c,a):
    oid = str(UUID(a.deal))
    deal = get(c,'opportunity',oid)
    co = get(c,'company',deal['companyId'])
    person = get(c,'person',deal['pointOfContactId'])
    require(person['companyId']==co['id'] and person['emails']['primaryEmail']==a.email and
            co['name']==a.company and total(deal)==a.total and 0<a.cents<=a.total and
            re.fullmatch('[a-z0-9_-]{1,60}',a.stage), 'review the deal and contact')
    key = 'twenty-'+oid+'-'+a.stage
    candidates = list(listing('customers',email=a.email))
    require(len(candidates)<=1,'ambiguous email')
    if not candidates:
        require(a.action=='draft' and not co.get('stripeCustomerId'),'missing customer')
        result = stripe('customers',{'name':co['name'],'email':a.email,'description':'Twenty company '+co['id']},'twenty-company-'+co['id'])
        candidates = [result]
    customer = candidates[0]['id']
    require(re.fullmatch('cus_[A-Za-z0-9]+',customer),'customer ID')
    cust = stripe('customers/'+customer)
    require(cust['livemode'] and cust['email']==a.email and cust['name']==co['name'] and
            cust.get('description')=='Twenty company '+co['id'] and co.get('stripeCustomerId') in (None,'',customer),
            'customer requires manual matching')
    store(c,'company',co,{'stripeCustomerId':customer})
    related = [v for v in listing('invoices',customer=customer) if v['metadata'].get('twenty_opportunity')==oid]
    existing = [v for v in related if v['metadata'].get('milestone')==a.stage]
    require(len(existing)<=1 and sum(v['total'] for v in related if v not in existing and v['status']!='void')+a.cents<=a.total,'duplicate or over project total')
    if existing:
        inv = existing[0]
    else:
        require(a.action=='draft','no draft for this milestone')
        inv = stripe('invoices',invoice_form(customer,oid,a.stage,a.reference,a.memo,a.days),key+'-invoice')
    iid = inv['id']
    require(re.fullmatch('in_[A-Za-z0-9]+',iid),'invoice ID')
    path = 'invoices/'+iid
    v = stripe(path)
    require(v['livemode'] and v['customer']==customer and not v['auto_advance'] and
            v['metadata'].get('twenty_opportunity')==oid and v['metadata'].get('milestone')==a.stage and
            v['metadata'].get('proposal')==a.reference and v['description']==a.memo and
            v['collection_method']=='send_invoice' and v['currency']=='usd','invoice mismatch')
    if not v['lines']['data'] and a.action=='draft' and v['status']=='draft':
        stripe('invoiceitems',{'customer':customer,'invoice':iid,'currency':'usd','amount':a.cents,
                               'description':a.item,'discountable':False},key+'-line')
        v = stripe(path)
    require(v['total']==v['amount_due']==a.cents and not v['lines']['has_more'] and
            len(v['lines']['data'])==1 and v['lines']['data'][0]['description']==a.item and
            v['customer_email']==a.email and v['status'] in ('draft','open') and
            set(v['payment_settings']['payment_method_types'])=={'card','us_bank_account'},'review lines, customer, status and totals')
    if a.action=='open':
        require(iid==a.confirm,'wrong invoice to finalize')
        if v['status']=='draft':
            stripe(path+'/finalize',{'auto_advance':False},key+'-open')
            v = stripe(path)
        require(v['status']=='open' and not v['auto_advance'] and v['amount_due']==a.cents and
                v['amount_paid']==0 and v['invoice_pdf'] and v['hosted_invoice_url'],'review finalized invoice')
    print(iid,v.get('number'),v['status'],v['amount_due'],v['customer_email'],'auto_advance',v['auto_advance'])
    sync(c)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action',required=True)
    for action in ('schema','sync','draft','open'):
        p = sub.add_parser(action)
        if action in ('draft','open'):
            for x in ('deal','company','email','reference','stage','item','memo','total','cents','days'):
                p.add_argument('--'+x,required=True,type=int if x in ('total','cents','days') else str)
            if action=='open':
                p.add_argument('--confirm',required=True)
    a = parser.parse_args()
    STATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (STATE/'lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        c = Twenty()
        if a.action=='schema':
            return schema(c)
        require(stripe('account')['id']==ACCOUNT and stripe('balance')['livemode'],'wrong merchant or mode')
        if a.action=='sync':
            return sync(c)
        return milestone(c,a)


if __name__=='__main__':
    main()