"""Shifts and expiry change which same-size usage can be covered."""
from .service import HANDLERS
from .store import submit


def demo(db):
    output = {}

    def step(label, action, **fields):
        outcome = submit(db, HANDLERS, 'demo:' + label, action, {'portfolio': 'compute', **fields})
        output[label] = outcome
        return outcome

    step('identity', 'register-portfolio', first_slot=4, catalog_owner='catalog', purchaser='buyer',
         exchange_approver='review', meter_owner='meters', policy_owner='policy', allocator='allocate')
    for size, factor in (('small', 1), ('large', 4)):
        step('shape:' + size, 'define-shape', actor='catalog', family='compute', size=size, factor=factor)
    for name, region, size in (('west-large', 'west', 'large'), ('east-small', 'east', 'small'), ('west-small', 'west', 'small')):
        step('offer:' + name, 'publish-offer', actor='catalog', offer=name, family='compute', size=size,
             region=region, matching='normalized', max_term=12)
    for tenant in ('api', 'jobs'):
        step('meter:' + tenant, 'enroll-meter', actor='meters', tenant=tenant, reporter='report:' + tenant)
    step('purchase', 'purchase', actor='buyer', purchase='order-a', lot='origin', offer='west-large', count=2,
         start=4, end=6, scope=None, order='receipt-a')
    step('policy', 'issue-policy', actor='policy', expected_revision=0, effective=4, mode='protected',
         priorities=['api', 'jobs'], floors={'jobs': 2}, evidence='approval-a')
    move = dict(actor='buyer', exchange='relocate', source='origin', target_offer='east-small', source_count=1,
                target_count=4, effective=5, corridor='lane', evidence='request-a')
    step('missing-corridor', 'propose-exchange', **(move | {'corridor': None}))
    step('corridor', 'open-corridor', actor='catalog', corridor='lane', family='compute', source_region='west',
         target_region='east', start=4, end=6, limit=4)
    step('propose', 'propose-exchange', **move)
    accept = dict(exchange='relocate', child='relocated', authorization='exchange-a')
    step('wrong-approver', 'approve-exchange', actor='buyer', **accept)
    step('propose-resize', 'propose-exchange', **(move | {
        'exchange': 'resize', 'target_offer': 'west-small', 'corridor': None, 'evidence': 'request-b',
    }))
    step('approve-both', 'approve-exchange-batch', actor='review', batch='portfolio-change',
         authorization='joint-approval', entries=[{'exchange': 'relocate', 'child': 'relocated'},
                                                  {'exchange': 'resize', 'child': 'resized'}])
    for slot in range(4, 7):
        for tenant in ('api', 'jobs'):
            step(f'usage:{slot}:{tenant}', 'record-usage', actor='report:' + tenant, usage=f'{slot}:{tenant}',
                 expected_revision=0, slot=slot, tenant=tenant, offer='east-small', count=4, evidence='counter')
        step(f'allocate:{slot}', 'allocate', actor='allocate', slot=slot, expected_policy=1)
    return output

