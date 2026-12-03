
import json
import os
import time
import websocket

WS_URL = os.getenv(
    "DERIV_WS_URL",
    "wss://api.derivws.com/trading/v1/options/ws/public"
)
OVERRIDE_SYMBOL = os.getenv("DERIV_SYMBOL", "").strip()


class DerivMarketData:

    def _request(self, payload, expected_type, timeout=30, retries=3):
        last_error = None

        for attempt in range(1, retries + 1):
            ws = None

            try:
                ws = websocket.create_connection(
                    WS_URL,
                    timeout=timeout
                )

                ws.send(json.dumps(payload))

                deadline = time.monotonic() + timeout

                while time.monotonic() < deadline:
                    remaining = deadline - time.monotonic()
                    ws.settimeout(max(1, remaining))

                    raw = ws.recv()

                    if not raw:
                        continue

                    data = json.loads(raw)

                    if data.get("error"):
                        message = data["error"].get(
                            "message",
                            "Erreur API Deriv"
                        )
                        raise RuntimeError(message)

                    if data.get("msg_type") == expected_type:
                        return data

                raise TimeoutError(
                    f"Aucune réponse '{expected_type}' "
                    f"après {timeout} secondes."
                )

            except Exception as exc:
                last_error = exc
                print(
                    f"Tentative {attempt}/{retries} échouée : {exc}"
                )

                if attempt < retries:
                    time.sleep(attempt * 3)

            finally:
                if ws:
                    try:
                        ws.close()
                    except Exception:
                        pass

        raise RuntimeError(
            f"Impossible de récupérer {expected_type} "
            f"après {retries} tentatives. "
            f"Dernière erreur : {last_error}"
        )

    def find_gold_symbol(self):
        if OVERRIDE_SYMBOL:
            print("Symbole Gold configuré :", OVERRIDE_SYMBOL)
            return OVERRIDE_SYMBOL

        data = self._request(
            {"active_symbols": "brief", "req_id": 1},
            "active_symbols"
        )

        symbols = data.get("active_symbols", [])
        matches = []

        for item in symbols:
            name = str(item.get("display_name", "")).lower()
            symbol = str(item.get("symbol", "")).lower()

            if "xau" in symbol or "gold" in name:
                matches.append(item)

        if not matches:
            raise RuntimeError(
                "Aucun symbole Gold/XAU trouvé chez Deriv."
            )

        matches.sort(
            key=lambda x: (
                0 if "xauusd" in str(x.get("symbol", "")).lower() else 1,
                0 if "gold" in str(x.get("display_name", "")).lower() else 1
            )
        )

        print(
            "Symboles Gold disponibles :",
            [
                {
                    "symbol": x.get("symbol"),
                    "display_name": x.get("display_name")
                }
                for x in matches[:10]
            ]
        )

        return matches[0]["symbol"]

    def candles(self, symbol, granularity, count=250):
        data = self._request(
            {
                "ticks_history": symbol,
                "count": count,
                "end": "latest",
                "style": "candles",
                "granularity": granularity,
                "req_id": 2
            },
            "history"
        )

        candles = data.get("candles") or []

        if not candles:
            raise RuntimeError(
                f"Aucune bougie reçue pour {symbol} "
                f"({granularity}s)."
            )

        return candles
