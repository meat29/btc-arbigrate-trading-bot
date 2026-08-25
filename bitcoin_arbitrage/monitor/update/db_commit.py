from typing import List

from bitcoin_arbitrage.extensions import db
from bitcoin_arbitrage.models import Spread as SpreadRow, Exchange as ExchangeRow
from bitcoin_arbitrage.monitor.exchange import Exchange
from bitcoin_arbitrage.monitor.spread_detection import Spread as DetectedSpread
from bitcoin_arbitrage.monitor.update import UpdateAction


class SpreadHistoryToDB(UpdateAction):
    def run(self, spreads: List[DetectedSpread], exchanges: List[Exchange], timestamp: float) -> None:
        db_spreads: List[SpreadRow] = []
        for spread in spreads:
            exchange_buy = ExchangeRow(
                name=spread.exchange_buy.name,
                currency_pair=spread.exchange_buy.currency_pair,
                last_ask_price=spread.exchange_buy.last_ask_price,
                last_bid_price=spread.exchange_buy.last_bid_price,
            )
            db.session.add(exchange_buy)

            exchange_sell = ExchangeRow(
                name=spread.exchange_sell.name,
                currency_pair=spread.exchange_sell.currency_pair,
                last_ask_price=spread.exchange_sell.last_ask_price,
                last_bid_price=spread.exchange_sell.last_bid_price,
            )
            db.session.add(exchange_sell)

            db_spreads.append(SpreadRow(
                spread=spread.spread,
                net_spread=spread.net_spread,
                expected_pnl=spread.expected_pnl,
                executable_qty=spread.executable_qty,
                buy_vwap=spread.buy_vwap,
                sell_vwap=spread.sell_vwap,
                exchange_buy=exchange_buy,
                exchange_sell=exchange_sell,
            ))

        db.session.add_all(db_spreads)
        db.session.commit()
