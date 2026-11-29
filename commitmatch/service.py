"""Map original commands to the business handlers for use by CLI and audit."""
from . import allocation, batches, catalog, commitments, exchange, policies, portfolio, purchases, usage

HANDLERS = {
    'register-portfolio': portfolio.register,
    'define-shape': catalog.shape,
    'publish-offer': catalog.publish,
    'purchase': purchases.purchase,
    'open-corridor': exchange.corridor,
    'propose-exchange': exchange.propose,
    'approve-exchange': exchange.approve,
    'approve-exchange-batch': batches.approve_batch,
    'cancel-exchange': exchange.cancel,
    'enroll-meter': usage.enroll,
    'record-usage': usage.record,
    'void-usage': usage.void,
    'issue-policy': policies.issue,
    'issue-coverage': commitments.issue,
    'allocate': allocation.allocate,
    'allocate-guarded': allocation.allocate_guarded,
}

