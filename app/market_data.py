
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

    def _request(self, payload, expected_types, timeout=45, retries=3):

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
                    f"[Deriv] Connexion : tentative "
                    f"{attempt}/{retries}"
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

                    # Ignorer les réponses d'une autre requête.
                    if response_id is not None and response_id != req_id:
                        continue

                    # Accepter les types réellement renvoyés par Deriv.
                    if response_type in expected_types:
                        return data

                    # Certaines réponses historiques exposent directement
                    # les données sans msg_type "history".
                    if (
                        "candles" in expected_types
                        and isinstance(data.get("candles"), list)
                    ):
                        return data

                    if response_id == req_id:
                        raise RuntimeError(
                            f"Type de réponse inattendu : {response_type}. "
                            f"Types attendus : {expected_types}"
                        )

                raise TimeoutError("Aucune réponse valide reçue.")

            except Exception as exc:

                last_error = exc

                print(
                    f"[Deriv] Erreur {attempt}/{retries} : "
                    f"{type(exc).__name__}: {exc}"
                )

                if attempt < retries:
                    time.sleep(attempt * 3)

            finally:

                if ws is not None:
                    try:
                        ws.close()
                    except Exception:
                        pass

        raise RuntimeError(
            f"Requête Deriv impossible après {retries} tentatives. "
            f"Dernière erreur : {last_error}"
        )

    def find_gold_symbol(self):

        if OVERRIDE_SYMBOL:
            print(
                "[Deriv] Symbole configuré :",
                OVERRIDE_SYMBOL
            )
            return OVERRIDE_SYMBOL

        data = self._request(
            {"active_symbols": "full"},
            "active_symbols"
        )

        symbols = data.get("active_symbols", [])

        if not symbols:
            raise RuntimeError(
                "Aucun symbole reçu depuis Deriv."
            )

        matches = []

        for item in symbols:

            symbol = str(item.get("symbol", ""))
            name = str(item.get("display_name", ""))

            # Sélection stricte de l'or contre dollar.
            if symbol.lower() == "frxxauusd":
                matches.append({
                    "symbol": symbol,
                    "name": name,
                    "priority": 0
                })

            elif (
                symbol.lower() == "xauusd"
                or (
                    "xau" in symbol.lower()
                    and "usd" in symbol.lower()
                )
            ):
                matches.append({
                    "symbol": symbol,
                    "name": name,
                    "priority": 1
                })

        print(
            f"[Deriv] Nombre de marchés reçus : {len(symbols)}"
        )

        if not matches:
            raise RuntimeError(
                "Le symbole XAUUSD est introuvable chez Deriv."
            )

        matches.sort(key=lambda item: item["priority"])

        selected = matches[0]

        print(
            "[Deriv] Symbole XAUUSD sélectionné :",
            selected["symbol"],
            selected["name"]
        )

        return selected["symbol"]

    def candles(self, symbol, granularity, count=250):

        if not 1 <= count <= 5000:
            raise ValueError(
                "Le nombre de bougies doit être compris entre 1 et 5000."
            )

        if granularity not in {
            60, 120, 180, 300, 600, 900,
            1800, 3600, 7200, 14400, 28800, 86400
        }:
            raise ValueError(
                f"Timeframe non valide : {granularity}"
            )

        print(
            f"[Deriv] Demande de {count} bougies : "
            f"{symbol}, timeframe {granularity}s"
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

        # Vérification des données OHLC.
        required_fields = {"open", "high", "low", "close", "epoch"}

        valid_candles = []

        for candle in candles:

            if not required_fields.issubset(candle.keys()):
                continue

            try:
                o = float(candle["open"])
                h = float(candle["high"])
                l = float(candle["low"])
                c = float(candle["close"])
                epoch = int(candle["epoch"])

                if (
                    min(o, h, l, c) <= 0
                    or h < max(o, c, l)
                    or l > min(o, c, h)
                    or epoch <= 0
                ):
                    continue

                valid_candles.append({
                    "open": o,
                    "high": h,
                    "low": l,
                    "close": c,
                    "epoch": epoch
                })

            except (TypeError, ValueError):
                continue

        if not valid_candles:
            raise RuntimeError(
                f"Les bougies reçues pour {symbol} "
                "ne contiennent aucune donnée OHLC valide."
            )

        valid_candles.sort(key=lambda candle: candle["epoch"])

        print(
            f"[Deriv] SUCCÈS : {len(valid_candles)} "
            f"bougies OHLC valides pour {symbol}."
        )

        return valid_candles
