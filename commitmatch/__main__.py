"""Read-only inspection, command submission, and an offline scenario."""
import argparse
import json
from pathlib import Path
import sqlite3
import sys

from .allocation import preview
from .audit import audit
from .demo import demo
from .explain import explain
from .lineage import lineage
from .service import HANDLERS
from .store import connect, initialize, snapshot, submit
from .validation import Rejected


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--db', required=True, help='isolated SQLite file')
    actions = cli.add_subparsers(dest='operation', required=True)
    actions.add_parser('init')
    actions.add_parser('demo')
    actions.add_parser('audit')
    inspect = actions.add_parser('snapshot')
    inspect.add_argument('--table')
    read = actions.add_parser('preview')
    read.add_argument('portfolio')
    read.add_argument('slot', type=int)
    trace = actions.add_parser('lineage')
    trace.add_argument('portfolio')
    trace.add_argument('purchase')
    trace.add_argument('slot', type=int)
    detail = actions.add_parser('explain')
    detail.add_argument('portfolio')
    detail.add_argument('usage')
    command = actions.add_parser('command')
    command.add_argument('request_id')
    command.add_argument('action', choices=sorted(HANDLERS))
    source = command.add_mutually_exclusive_group(required=True)
    source.add_argument('--json')
    source.add_argument('--file', type=Path)
    return cli


def run(args):
    if args.operation in ('audit', 'snapshot', 'preview', 'lineage', 'explain'):
        with connect(args.db, readonly=True) as db:
            if args.operation == 'audit':
                outcome = audit(db, HANDLERS)
                return outcome, 0 if outcome['verified'] else 1
            if args.operation == 'preview':
                return preview(db, args.portfolio, args.slot), 0
            if args.operation == 'lineage':
                return lineage(db, args.portfolio, args.purchase, args.slot), 0
            if args.operation == 'explain':
                return explain(db, args.portfolio, args.usage), 0
            return snapshot(db, args.table), 0
    with connect(args.db) as db:
        initialize(db)
        if args.operation == 'init':
            return {'status': 'initialized'}, 0
        if args.operation == 'demo':
            return demo(db), 0
        text = args.json if args.json is not None else args.file.read_text(encoding='utf-8-sig')
        outcome = submit(db, HANDLERS, args.request_id, args.action, json.loads(text))
        return outcome, 2 if outcome['status'] == 'rejected' else 0


def main(argv=None):
    try:
        payload, code = run(parser().parse_args(argv))
    except Rejected as failure:
        payload, code = failure.result, 2
    except (OSError, ValueError, sqlite3.Error) as failure:
        payload, code = {'status': 'error', 'detail': str(failure)}, 2
    print(json.dumps(payload, ensure_ascii=True, sort_keys=True, indent=2))
    return code


if __name__ == '__main__':
    sys.exit(main())







