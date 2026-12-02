import os
import re
APP_NAME = "DEVIL MAY CRY • INDEPENDENT SIGNAL LAB"
TIMEFRAMES = {"5s":5,"10s":10,"15s":15,"30s":30,"1m":60,"2m":120,"3m":180,"5m":300,"10m":600,"15m":900,"30m":1800,"1h":3600,"4h":14400,"1d":86400}
FOREX = "EURUSD GBPUSD USDJPY USDCHF AUDUSD USDCAD NZDUSD EURGBP EURJPY GBPJPY AUDCAD AUDCHF AUDJPY AUDNZD CADCHF CADJPY CHFJPY EURAUD EURCAD EURCHF EURNZD GBPAUD GBPCAD GBPCHF GBPNZD NZDCAD NZDCHF".split()
OTC_EXTRA = "USDINR USDBRL USDIDR USDMXN USDCLP USDPKR USDCOP USDARS USDVND USDTHB USDCNH".split()
ASSETS = {
 "Forex": FOREX,
 "Forex OTC": [x+"_otc" for x in FOREX+OTC_EXTRA],
 "Commodities": "XAUUSD XAGUSD USOIL UKOIL NATGAS".split(),
 "Commodities OTC": [x+"_otc" for x in "XAUUSD XAGUSD USOIL UKOIL NATGAS".split()],
 "Crypto": "BTCUSD ETHUSD LTCUSD XRPUSD BCHUSD DOGEUSD ADAUSD SOLUSD DOTUSD LINKUSD AVAXUSD BNB".split(),
 "Crypto OTC": [x+"_otc" for x in "BTCUSD ETHUSD LTCUSD XRPUSD BCHUSD DOGEUSD ADAUSD SOLUSD DOTUSD LINKUSD AVAXUSD BNB".split()],
 "Stocks": "AAPL MSFT AMZN TSLA GOOGL META NFLX NVDA".split(),
 "Stocks OTC": [x+"_otc" for x in "AAPL MSFT AMZN TSLA GOOGL META NFLX NVDA".split()],
 "Indices": "US30 US100 SP500 GER30 UK100 JPN225".split(),
 "Indices OTC": [x+"_otc" for x in "US30 US100 SP500 GER30 UK100 JPN225".split()]
}
WS_URL=os.getenv("PO_WS_URL","wss://api-us-south.po.market/socket.io/?EIO=4&transport=websocket")
AUTH_JSON=os.getenv("PO_AUTH_JSON","")
_asset_candidate=os.getenv("PO_ASSET","EURUSD_otc").strip()
# Reject malformed values (including accidental auth-payload pastes) as market symbols.
DEFAULT_ASSET=_asset_candidate if re.fullmatch(r"[A-Za-z0-9_.-]{2,32}", _asset_candidate) else "EURUSD_otc"
DEFAULT_TIMEFRAME=os.getenv("PO_TIMEFRAME","10s")
