import json
import os
import websocket

WS_URL = os.getenv("DERIV_WS_URL", "wss://api.derivws.com/trading/v1/options/ws/public")
OVERRIDE_SYMBOL = os.getenv("DERIV_SYMBOL", "").strip()

class DerivMarketData:
    def _request(self, payload, expected_type, timeout=25):
        ws = websocket.create_connection(WS_URL, timeout=timeout)
        try:
            ws.send(json.dumps(payload))
            while True:
                data = json.loads(ws.recv())
                if data.get("error"):
                    msg = data["error"].get("message", "Erreur API Deriv")
                    raise RuntimeError(msg)
                if data.get("msg_type") == expected_type:
                    return data
        finally:
            ws.close()

    def find_gold_symbol(self):
        if OVERRIDE_SYMBOL:
            return OVERRIDE_SYMBOL
        data = self._request({"active_symbols": "full"}, "active_symbols")
        symbols = data.get("active_symbols", [])
        matches = []
        for item in symbols:
            name = str(item.get("display_name", "")).lower()
            symbol = str(item.get("symbol", "")).lower()
            if "xau" in symbol or "gold" in name:
                matches.append(item)
        if not matches:
            raise RuntimeError("Deriv ne renvoie aucun symbole Gold/XAU actif.")
        matches.sort(key=lambda x: (
            0 if "xauusd" in str(x.get("symbol", "")).lower() else 1,
            0 if "gold" in str(x.get("display_name", "")).lower() else 1
        ))
        chosen = matches[0]
        print("Symboles Gold possibles :", [
            {"symbol": x.get("symbol"), "display_name": x.get("display_name")}
            for x in matches[:10]
        ])
        return chosen["symbol"]

    def candles(self, symbol, granularity, count=250):
        data = self._request({
            "ticks_history": symbol,
            "count": count,
            "end": "latest",
            "style": "candles",
            "granularity": granularity
        }, "history")
        candles = data.get("candles") or []
        if not candles:
            raise RuntimeError(f"Aucune bougie reçue pour {symbol} ({granularity}s).")
        return candles
