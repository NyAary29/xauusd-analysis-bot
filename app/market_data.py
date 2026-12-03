
import json
import os
import time
import itertools
import websocket


WS_URL = os.getenv(
    "DERIV_WS_URL",
    "wss://api.derivws.com/trading/v1/options/ws/public"
)

OVERRIDE_SYMBOL = os.getenv("DERIV_SYMBOL", "").strip()


class DerivMarketData:

    def __init__(self):
        self.request_ids = itertools.count(100)

    def _request(
        self,
        payload,
        expected_types,
        timeout=45,
        retries=3
    ):
        if isinstance(expected_types, str):
            expected_types = {expected_types}
        else:
            expected_types = set(expected_types)

        last_error = None

        for attempt in range(1, retries + 1):

            ws = None
            req_id = next(self.request_ids)

            request = dict(payload)
            request["req_id"] = req_id

            try:
                print(
                    f"[Deriv] Requête {expected_types}, "
                    f"tentative {attempt}/{retries}"
                )

                ws = websocket.create_connection(
                    WS_URL,
                    timeout=timeout,
                    enable_multithread=True
                )

                ws.send(json.dumps(request))

                deadline = time.monotonic() + timeout

                while True:

                    remaining = deadline - time.monotonic()

                    if remaining <= 0:
                        raise TimeoutError(
                            "Délai de réponse Deriv dépassé."
                        )

                    ws.settimeout(remaining)

                    raw = ws.recv()

                    if not raw:
                        continue

                    data = json.loads(raw)

                    if not isinstance(data, dict):
                        continue

                    if data.get("error"):
                        error = data["error"]
                        raise RuntimeError(
                            error.get("message", str(error))
                        )

                    response_id = data.get("req_id")
                    response_type = data.get("msg_type")

                    print(
                        f"[Deriv] Réponse : {response_type}, "
                        f"req_id={response_id}"
                    )

                    if (
                        response_id is not None
                        and response_id != req_id
                    ):
                        continue

                    if response_type in expected_types:
                        return data

                    # La réponse historique Deriv peut être de type
                    # candles et contenir directement le tableau OHLC.
                    if (
                        "candles" in expected_types
                        and isinstance(data.get("candles"), list)
                    ):
                        return data

                    if response_id == req_id:
                        raise RuntimeError(
                            f"Type de réponse inattendu : "
                            f"{response_type}. "
                            f"Attendu : {expected_types}"
                        )

            except Exception as exc:

                last_error = exc

                print(
                    f"[Deriv] Erreur {attempt}/{retries} : "
                    f"{type(exc).__name__}: {exc}"
                )

                if attempt < retries:
                    wait = attempt * 3
                    print(
                        f"[Deriv] Nouvelle tentative dans {wait}s."
                    )
                    time.sleep(wait)

            finally:

                if ws is not None:
                    try:
                        ws.close()
                    except Exception:
                        pass

        raise RuntimeError(
            f"Échec de la requête Deriv après {retries} tentatives. "
            f"Dernière erreur : {last_error}"
        )

    def find_gold_symbol(self):

        if OVERRIDE_SYMBOL:
            print(
                "[Deriv] Symbole configuré manuellement :",
                OVERRIDE_SYMBOL
            )
            return OVERRIDE_SYMBOL

        data = self._request(
            {"active_symbols": "full"},
            "active_symbols"
        )

        symbols = data.get("active_symbols", [])

        print(
            f"[Deriv] Nombre de marchés reçus : {len(symbols)}"
        )

        if not symbols:
            raise RuntimeError(
                "Deriv n'a retourné aucun marché."
            )

        matches = []

        for item in symbols:

            symbol = str(
                item.get("symbol")
                or item.get("underlying_symbol")
                or item.get("symbol_name")
                or ""
            ).strip()

            name = str(
                item.get("display_name")
                or item.get("underlying_symbol_name")
                or item.get("name")
                or ""
            ).strip()

            normalized_symbol = (
                symbol.lower().replace("/", "").replace("_", "")
            )

            normalized_name = (
                name.lower().replace(" ", "")
            )

            # Correspondance exacte : Gold/USD ou XAUUSD.
            # Ne pas sélectionner Gold Basket.
            exact_match = (
                normalized_symbol in ("frxxauusd", "xauusd")
                or normalized_name in ("gold/usd", "goldusd")
            )

            if exact_match:
                matches.append({
                    "symbol": symbol,
                    "name": name,
                    "priority": 0
                })

        print("[Deriv] Marchés Gold/XAU détectés :", matches)

        if not matches:

            print("[Deriv] Diagnostic des marchés reçus :")

            for item in symbols:
                print(json.dumps(item, ensure_ascii=False))

            raise RuntimeError(
                "XAUUSD introuvable dans les marchés Deriv. "
                "Consulte les objets affichés dans les logs."
            )

        matches.sort(key=lambda item: item["priority"])

        selected = matches[0]

        print(
            "[Deriv] Symbole XAUUSD sélectionné : "
            f"{selected['symbol']} ({selected['name']})"
        )

        return selected["symbol"]

    def candles(self, symbol, granularity, count=250):

        allowed_granularities = {
            60, 120, 180, 300, 600, 900,
            1800, 3600, 7200, 14400, 28800, 86400
        }

        if granularity not in allowed_granularities:
            raise ValueError(
                f"Timeframe non supporté : {granularity}"
            )

        if not 1 <= count <= 5000:
            raise ValueError(
                "Le nombre de bougies doit être entre 1 et 5000."
            )

        print(
            f"[Deriv] Récupération de {count} bougies "
            f"pour {symbol}, timeframe={granularity}s"
        )

        data = self._request(
            {
                "ticks_history": symbol,
                "count": count,
                "end": "latest",
                "style": "candles",
                "granularity": granularity
            },
            "candles",
            timeout=45,
            retries=3
        )

        candles = data.get("candles", [])

        if not candles:
            raise RuntimeError(
                f"Aucune bougie reçue pour {symbol}."
            )

        required_fields = {
            "open", "high", "low", "close", "epoch"
        }

        valid_candles = []

        for candle in candles:

            if not isinstance(candle, dict):
                continue

            if not required_fields.issubset(candle.keys()):
                continue

            try:
                open_price = float(candle["open"])
                high_price = float(candle["high"])
                low_price = float(candle["low"])
                close_price = float(candle["close"])
                epoch = int(candle["epoch"])

                if min(
                    open_price,
                    high_price,
                    low_price,
                    close_price
                ) <= 0:
                    continue

                if high_price < max(
                    open_price,
                    close_price,
                    low_price
                ):
                    continue

                if low_price > min(
                    open_price,
                    close_price,
                    high_price
                ):
                    continue

                if epoch <= 0:
                    continue

                valid_candles.append({
                    "open": open_price,
                    "high": high_price,
                    "low": low_price,
                    "close": close_price,
                    "epoch": epoch
                })

            except (TypeError, ValueError):
                continue

        if not valid_candles:
            raise RuntimeError(
                f"Aucune bougie OHLC valide pour {symbol}."
            )

        valid_candles.sort(
            key=lambda candle: candle["epoch"]
        )

        print(
            f"[Deriv] SUCCÈS : {len(valid_candles)} "
            f"bougies valides pour {symbol}."
        )

        return valid_candles
