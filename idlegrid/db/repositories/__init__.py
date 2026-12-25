"""Every SQL statement the Dispatcher uses, one module per table (PRD 10.2.5).

Each function takes an open connection first, and the caller owns the transaction:

    with engine.begin() as conn:
        nodes.set_status(conn, ...)

Lock order, always: jobs, then nodes, then everything else. Keeping to it is what prevents deadlocks.
"""
