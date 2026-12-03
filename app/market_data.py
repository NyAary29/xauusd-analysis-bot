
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
                print(
                    f"Connexion Deriv : tentative "
                    f"{attempt}/{retries}"
                )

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
                    f"Erreur tentative {attempt}/{retries} : {exc}"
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
            print(
                "Symbole Gold configuré manuellement :",
                OVERRIDE_SYMBOL
            )
            return OVERRIDE_SYMBOL

        data = self._request(
            {
                "active_symbols": "full",
                "req_id": 1
            },
            "active_symbols"
        )

        symbols = data.get("active_symbols", [])
        matches = []

        for item in symbols:

            symbol = str(
                item.get("underlying_symbol")
                or item.get("symbol")
                or ""
            )

            name = str(
                item.get("underlying_symbol_name")
                or item.get("display_name")
                or ""
            )

            if (
                "xau" in symbol.lower()
                or "gold" in name.lower()
            ):
                matches.append({
                    "symbol": symbol,
                    "name": name
                })

        print("Nombre de symboles reçus :", len(symbols))
        print("Symboles Gold détectés :", matches)

        if not matches:

            print("Exemples de symboles reçus par Deriv :")

            for item in symbols[:20]:
                print(item)

            raise RuntimeError(
                "Aucun symbole Gold/XAU trouvé chez Deriv. "
                "Consulte les exemples dans les logs GitHub."
            )

        matches.sort(
            key=lambda x: (
                0 if "xauusd" in x["symbol"].lower() else 1,
                0 if "gold" in x["name"].lower() else 1
            )
        )

        chosen = matches[0]

        print("Symbole Gold sélectionné :", chosen)

        return chosen["symbol"]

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

        print(
            f"{len(candles)} bougies reçues "
            f"pour {symbol}, timeframe {granularity}s."
        )

        return candles
