from sqlalchemy.sql import func
from bitcoin_arbitrage.extensions import db
from bitcoin_arbitrage.monitor.currency import CurrencyPair


class Spread(db.Model):
    __tablename__ = 'spread'

    id = db.Column(db.Integer, primary_key=True)
    recorded_date = db.Column(db.DateTime(timezone=True), server_default=func.now())

    spread = db.Column(db.Integer)
    net_spread = db.Column(db.Float)
    expected_pnl = db.Column(db.Float)
    executable_qty = db.Column(db.Float)
    buy_vwap = db.Column(db.Float)
    sell_vwap = db.Column(db.Float)

    exchange_buy_id = db.Column(db.Integer, db.ForeignKey('exchange.id'))
    exchange_sell_id = db.Column(db.Integer, db.ForeignKey('exchange.id'))

    exchange_buy = db.relationship('Exchange', foreign_keys=[exchange_buy_id])
    exchange_sell = db.relationship('Exchange', foreign_keys=[exchange_sell_id])


class Exchange(db.Model):
    __tablename__ = 'exchange'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(64), nullable=False)
    currency_pair = db.Column(db.Enum(CurrencyPair))
    last_ask_price = db.Column(db.Integer)
    last_bid_price = db.Column(db.Integer)


class Trade(db.Model):
    __tablename__ = 'trade'

    id = db.Column(db.Integer, primary_key=True)
    recorded_date = db.Column(db.DateTime(timezone=True), server_default=func.now())
    mode = db.Column(db.String(16), nullable=False, default='paper')
    status = db.Column(db.String(32), nullable=False, default='filled')
    spread = db.Column(db.Integer)
    net_pnl = db.Column(db.Float)
    amount = db.Column(db.Float)
    buy_vwap = db.Column(db.Float)
    sell_vwap = db.Column(db.Float)
    buy_exchange_name = db.Column(db.String(64))
    sell_exchange_name = db.Column(db.String(64))
    currency_pair = db.Column(db.String(32))
    notes = db.Column(db.String(512))
    buy_order_id = db.Column(db.String(128))
    sell_order_id = db.Column(db.String(128))
