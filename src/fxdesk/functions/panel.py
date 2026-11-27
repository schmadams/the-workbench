"""The market panel for the advanced model (docs/advanced_model_spec.md, phase A): related IG markets, read for data only.

All daily-funded bets, confirmed by search on demo 27 Nov 2026. Listed in backfill priority order: the markets most
related to the US 500 first, so if the backfill is interrupted the most useful history is already in.
Treasury notes are left out: on IG they are quarterly futures whose history jumps at each roll, so rates come from
FRED instead (free_series.py).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class PanelMarket:
    name: str
    epic: str
    asset_class: str  # index, fx, commodity


PANEL: tuple[PanelMarket, ...] = (
    PanelMarket("US Tech 100", "IX.D.NASDAQ.CASH.IP", "index"),
    PanelMarket("US Russell 2000", "IX.D.RUSSELL.DAILY.IP", "index"),
    PanelMarket("Wall Street", "IX.D.DOW.DAILY.IP", "index"),
    PanelMarket("Germany 40", "IX.D.DAX.DAILY.IP", "index"),
    PanelMarket("FTSE 100", "IX.D.FTSE.DAILY.IP", "index"),
    PanelMarket("Japan 225", "IX.D.NIKKEI.DAILY.IP", "index"),
    PanelMarket("Spot Gold", "CS.D.USCGC.TODAY.IP", "commodity"),
    PanelMarket("Oil - US Crude", "CC.D.CL.USS.IP", "commodity"),
    PanelMarket("USD/JPY", "CS.D.USDJPY.TODAY.IP", "fx"),
    PanelMarket("EUR/USD", "CS.D.EURUSD.TODAY.IP", "fx"),
    PanelMarket("EU Stocks 50", "IX.D.STXE.CASH.IP", "index"),
    PanelMarket("France 40", "IX.D.CAC.DAILY.IP", "index"),
    PanelMarket("Hong Kong HS50", "IX.D.HANGSENG.DAILY.IP", "index"),
    PanelMarket("Australia 200", "IX.D.ASX.MONTH1.IP", "index"),
    PanelMarket("GBP/USD", "CS.D.GBPUSD.TODAY.IP", "fx"),
    PanelMarket("AUD/USD", "CS.D.AUDUSD.TODAY.IP", "fx"),
    PanelMarket("USD/CAD", "CS.D.USDCAD.TODAY.IP", "fx"),
    PanelMarket("USD/CHF", "CS.D.USDCHF.TODAY.IP", "fx"),
    PanelMarket("NZD/USD", "CS.D.NZDUSD.TODAY.IP", "fx"),
    PanelMarket("EUR/GBP", "CS.D.EURGBP.TODAY.IP", "fx"),
)
