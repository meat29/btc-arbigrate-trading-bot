from __future__ import annotations

import asyncio
from datetime import date
from threading import Thread
from typing import List
import sys
from pathlib import Path
import os

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, Response
from sqlalchemy import and_, extract, inspect, text

load_dotenv()

# Allow running this file directly: `python bitcoin_arbitrage/app.py`
# (Without this, Python won't have the repo root on sys.path.)
if __name__ == '__main__' and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    # Ensure imports like `from bitcoin_arbitrage.app import db` reuse this module
    # instead of creating a second Flask/SQLAlchemy instance.
    import bitcoin_arbitrage  # noqa: F401
    sys.modules['bitcoin_arbitrage.app'] = sys.modules[__name__]

# When launched as a module (`python -m bitcoin_arbitrage.app`), Python executes this
# file as `__main__`. Alias it so intra-app imports use the same module instance.
if __name__ == '__main__' and __package__ == 'bitcoin_arbitrage':
    sys.modules['bitcoin_arbitrage.app'] = sys.modules[__name__]

from bitcoin_arbitrage import config
from bitcoin_arbitrage.extensions import db

app = Flask(__name__)
app.config.from_object(config)
db.init_app(app)

def _ensure_schema() -> None:
    """create_all will not add columns to an existing SQLite file."""
    import bitcoin_arbitrage.models  # noqa: F401
    db.create_all()
    inspector = inspect(db.engine)
    if 'spread' not in inspector.get_table_names():
        return
    existing = {column['name'] for column in inspector.get_columns('spread')}
    additions = {
        'net_spread': 'FLOAT',
        'expected_pnl': 'FLOAT',
        'executable_qty': 'FLOAT',
        'buy_vwap': 'FLOAT',
        'sell_vwap': 'FLOAT',
    }
    for name, ddl in additions.items():
        if name not in existing:
            db.session.execute(text(f'ALTER TABLE spread ADD COLUMN {name} {ddl}'))
    db.session.commit()


# Ensure DB tables exist on first run (sqlite file).
with app.app_context():
    _ensure_schema()


# Tear down SQLAlchemy
@app.teardown_request
def shutdown_session(exception=None):
    db.session.remove()


@app.route('/')
def realtime():
    from bitcoin_arbitrage.models import Spread
    # `from_self()` was removed in newer SQLAlchemy; keep this compatible.
    last_spreads: List[Spread] = (
        Spread.query
        .order_by(Spread.id.desc())
        .limit(4)
        .all()
    )
    last_spreads.sort(key=lambda s: (s.expected_pnl if s.expected_pnl is not None else s.spread or 0), reverse=True)
    return render_template('index.html', spreads=last_spreads)


def _spreads_list_view(queryset) -> Response:
    from bitcoin_arbitrage.models import Spread
    all = queryset.order_by(Spread.id.desc()).all()
    highest = queryset.order_by(Spread.spread.desc()).first()
    lowest = queryset.order_by(Spread.spread.asc()).first()
    return render_template('spreads_list.html', spreads=all, highest=highest, lowest=lowest)


@app.route('/today')
def today():
    from bitcoin_arbitrage.models import Spread
    now = date.today()
    todays_spreads_query = Spread.query.filter(
        and_(
            now.year == extract('year', Spread.recorded_date),
            now.month == extract('month', Spread.recorded_date),
            now.day == extract('day', Spread.recorded_date)
        )
    )
    return _spreads_list_view(todays_spreads_query)


@app.route('/all-spreads')
def all_spreads():
    from bitcoin_arbitrage.models import Spread
    spreads_query = Spread.query
    return _spreads_list_view(spreads_query)


@app.route('/trades')
def trades():
    from bitcoin_arbitrage.models import Trade
    rows = Trade.query.order_by(Trade.id.desc()).limit(200).all()
    return render_template('trades.html', trades=rows)


@app.route('/api/status')
def api_status():
    from bitcoin_arbitrage.monitor.execution import trading_mode
    from bitcoin_arbitrage.monitor.inventory import get_inventory
    from bitcoin_arbitrage.monitor.risk import get_risk
    from bitcoin_arbitrage.models import Trade
    last_trade = Trade.query.order_by(Trade.id.desc()).first()
    return jsonify({
        'mode': trading_mode(),
        'risk': get_risk().summary(),
        'inventory': get_inventory().snapshot(),
        'realized_pnl': get_inventory().realized_pnl,
        'last_trade': None if last_trade is None else {
            'id': last_trade.id,
            'mode': last_trade.mode,
            'status': last_trade.status,
            'net_pnl': last_trade.net_pnl,
            'amount': last_trade.amount,
            'pair': last_trade.currency_pair,
        },
    })


# Error
@app.errorhandler(403)
def forbidden_error(error):
    return render_template('page_403.html'), 403


@app.errorhandler(404)
def not_found_error(error):
    return render_template('page_404.html'), 404


@app.errorhandler(500)
def internal_error(error):
    # Keep Flask's debugger behavior in debug mode.
    if app.debug:
        raise error
    return render_template('page_500.html'), 500


# Logs
if not app.debug:
    # file_handler = FileHandler('error.log')
    # format = '%(asctime)s %(levelname)s: %(message)s [in %(pathname)s:%(lineno)d]'
    # file_handler.setFormatter(Formatter(format))
    # app.logger.setLevel(logging.INFO)
    # file_handler.setLevel(logging.INFO)
    # app.logger.addHandler(file_handler)
    # app.logger.info('errors')
    from bitcoin_arbitrage.monitor.log import setup_logger
    app.logger = setup_logger('App')


def start_monitor_thread(loop):
    from bitcoin_arbitrage.monitor.monitor import Monitor
    print('start monitor thread')
    app.logger.info('start monitor thread')
    monitor = Monitor()
    with app.app_context():
        try:
            loop.run_until_complete(monitor.update())
        except Exception:
            import traceback
            print('Exception im monitor. Stacktrace:')
            app.logger.error('Exception im monitor. Stacktrace:')
            print(traceback.format_exc())
            app.logger.error(traceback.format_exc())


if __name__ == '__main__':
    monitor_loop = asyncio.new_event_loop()
    t = Thread(target=start_monitor_thread, args=(monitor_loop,), daemon=True)
    t.start()

    port = int(os.environ.get('FLASK_PORT', 5000))
    # reloader=True may result in start_monitor_thread called multiple times
    app.run(host='0.0.0.0', port=port, debug=app.config.get('DEBUG'), use_reloader=False)
