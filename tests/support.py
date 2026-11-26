"""Scenario builders that exercise the same transaction path as the CLI."""
from commitmatch.service import HANDLERS
from commitmatch.store import connect, initialize, submit


class Case:
    def __init__(self, db):
        self.db = db
        initialize(db)
        self.sequence = 0

    def call(self, action, **request):
        self.sequence += 1
        return submit(self.db, HANDLERS, 'test:' + str(self.sequence), action,
                      {'portfolio': 'compute', **request})

    def register(self, **changes):
        roles = dict(first_slot=0, catalog_owner='cat', purchaser='buy', exchange_approver='approve',
                     meter_owner='meter', policy_owner='policy', allocator='alloc')
        return self.call('register-portfolio', **(roles | changes))

    def shape(self, size, factor, **changes):
        return self.call('define-shape', **(dict(actor='cat', family='vm', size=size, factor=factor) | changes))

    def offer(self, offer, size, region, **changes):
        data = dict(actor='cat', offer=offer, family='vm', size=size, region=region, matching='normalized', max_term=20)
        return self.call('publish-offer', **(data | changes))

    def buy(self, **changes):
        data = dict(actor='buy', purchase='contract', lot='root', offer='west-large', count=2,
                    start=0, end=3, scope=None, order='provider-reference')
        return self.call('purchase', **(data | changes))

    def enroll(self, tenant, **changes):
        data = dict(actor='meter', tenant=tenant, reporter='report:' + tenant)
        return self.call('enroll-meter', **(data | changes))

    def corridor(self, **changes):
        data = dict(actor='cat', corridor='transfer', family='vm', source_region='west', target_region='east',
                    start=0, end=3, limit=8)
        return self.call('open-corridor', **(data | changes))

    def propose(self, **changes):
        data = dict(actor='buy', exchange='move', source='root', target_offer='east-small', source_count=1,
                    target_count=4, effective=1, corridor='transfer', evidence='exchange-request')
        return self.call('propose-exchange', **(data | changes))

    def approve(self, **changes):
        data = dict(actor='approve', exchange='move', child='child', authorization='reviewer-signoff')
        return self.call('approve-exchange', **(data | changes))

    def policy(self, **changes):
        data = dict(actor='policy', expected_revision=0, effective=0, mode='ranked', priorities=['alpha', 'beta'],
                    floors={}, evidence='signed-policy')
        return self.call('issue-policy', **(data | changes))

    def record(self, usage, tenant, **changes):
        data = dict(actor='report:' + tenant, usage=usage, expected_revision=0, slot=0, tenant=tenant,
                    offer='west-small', count=1, evidence='counter')
        return self.call('record-usage', **(data | changes))

    def allocate(self, slot=0, **changes):
        return self.call('allocate', **(dict(actor='alloc', slot=slot, expected_policy=1) | changes))

    def prepare(self, start=0):
        self.register(first_slot=start)
        self.shape('small', 1)
        self.shape('large', 4)
        for region in ('west', 'east'):
            for size in ('small', 'large'):
                self.offer(region + '-' + size, size, region)
        self.offer('west-small-exact', 'small', 'west', matching='exact')
        self.offer('west-large-exact', 'large', 'west', matching='exact')
        for tenant in ('alpha', 'beta', 'gamma'):
            self.enroll(tenant)

    def scalar(self, query):
        return self.db.execute(query).fetchone()[0]


class InMemory:
    def setUp(self):
        self.db = self.enterContext(connect(':memory:'))
        self.case = Case(self.db)


def covered(outcome):
    return {row['usage']: row['covered'] for row in outcome['coverage']}


def why(outcome):
    return {row['usage']: row['reason'] for row in outcome['coverage']}
