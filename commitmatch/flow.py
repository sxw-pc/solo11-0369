"""Integer capacitated bipartite matching with residual re-routing."""
from collections import deque


class Matching:
    """Augment a demand without lowering the total already covered for any demand."""

    def __init__(self, demand_limits, lot_limits, eligible):
        self.demand_limits = demand_limits
        self.eligible = eligible
        self.received = dict.fromkeys(demand_limits, 0)
        self.remaining = dict(lot_limits)
        self.assigned = {lot: {} for lot in lot_limits}

    def _path_to_capacity(self, usage):
        origin = ('usage', usage)
        previous = {origin: None}
        queue = deque([origin])
        while queue:
            kind, item = current = queue.popleft()
            if kind == 'lot':
                if self.remaining[item]:
                    return item, previous
                adjacent = [('usage', other) for other in sorted(self.assigned[item])]
            else:
                adjacent = [('lot', lot) for lot in self.eligible[item]]
            for node in adjacent:
                if node not in previous:
                    previous[node] = current
                    queue.append(node)
        return None

    def _moves(self, last, previous, limit):
        amount = min(self.remaining[last], limit)
        changes = []
        lot = last
        while True:
            _, usage = previous['lot', lot]
            changes.append((lot, usage, 1))
            parent = previous['usage', usage]
            if parent is None:
                break
            _, lot = parent
            amount = min(amount, self.assigned[lot][usage])
            changes.append((lot, usage, -1))
        return amount, changes

    def cover(self, usage, maximum=None):
        limit = self.demand_limits[usage] - self.received[usage]
        if maximum is not None:
            limit = min(limit, maximum)
        gained = 0
        while limit:
            target = self._path_to_capacity(usage)
            if target is None:
                break
            last, previous = target
            amount, changes = self._moves(last, previous, limit)
            for lot, demand, direction in changes:
                next_amount = self.assigned[lot].get(demand, 0) + direction * amount
                if next_amount:
                    self.assigned[lot][demand] = next_amount
                else:
                    del self.assigned[lot][demand]
            self.remaining[last] -= amount
            self.received[usage] += amount
            gained += amount
            limit -= amount
        return gained

    def assignments(self):
        return sorted((usage, lot, count) for lot, portions in self.assigned.items()
                      for usage, count in portions.items())
