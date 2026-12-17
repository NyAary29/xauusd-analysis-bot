
import json
import os
import time
import itertools
import websocket


WS_URL = os.getenv(
    "DERIV_WS_URL",
    "wss://api.derivws.com/trading/v1/options/ws/public"
)



def parse_overrides():
    """Symboles imposés : DERIV_SYMBOLS="XAUUSD=frxXAUUSD,EURUSD=frxEURUSD".

    L'ancienne variable DERIV_SYMBOL reste prise en compte pour XAUUSD."""
    overrides = {}
    legacy = os.getenv("DERIV_SYMBOL", "").strip()
    if legacy:
        overrides["XAUUSD"] = legacy
    for part in os.getenv("DERIV_SYMBOLS", "").split(","):
        if "=" in part:
            key, value = part.split("=", 1)
            if key.strip() and value.strip():
                overrides[key.strip().upper()] = value.strip()
    return overrides


class DerivUnavailable(RuntimeError):
    """Deriv n'a pas répondu correctement après toutes les tentatives."""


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

        raise DerivUnavailable(
            f"Échec de la requête Deriv après {retries} tentatives. "
            f"Dernière erreur : {last_error}"
        )

    def resolve_markets(self, markets):
        """Retrouve l'instrument Deriv de chaque marché configuré.

        Retourne {clé: {symbol, name, pip_size, open}} ; une clé absente de
        Deriv est signalée dans le résultat par une entrée `error`."""
        overrides = parse_overrides()

        data = self._request(
            {"active_symbols": "full"},
            "active_symbols"
        )
        symbols = data.get("active_symbols", [])
        print(f"[Deriv] Nombre de marchés reçus : {len(symbols)}")
        if not symbols:
            raise RuntimeError("Deriv n'a retourné aucun marché.")

        by_symbol = {}
        for item in symbols:
            symbol = str(
                item.get("symbol")
                or item.get("underlying_symbol")
                or ""
            ).strip()
            name = str(
                item.get("display_name")
                or item.get("underlying_symbol_name")
                or ""
            ).strip()
            if symbol:
                by_symbol[symbol] = {
                    "symbol": symbol,
                    "name": name,
                    "pip_size": item.get("pip_size") or item.get("pip"),
                    "open": bool(item.get("exchange_is_open", 1)),
                    "suspended": bool(item.get("is_trading_suspended", 0)),
                }

        resolved = {}
        for key, cfg in markets.items():
            found = None
            wanted = overrides.get(key)
            if wanted:
                found = by_symbol.get(wanted) or {
                    "symbol": wanted, "name": wanted,
                    "pip_size": None, "open": True, "suspended": False,
                }
                print(f"[Deriv] {key} : symbole imposé {wanted}")
            else:
                for candidate in cfg["symbols"]:
                    if candidate in by_symbol:
                        found = by_symbol[candidate]
                        break
                if found is None:
                    names = {n.replace(" ", "") for n in cfg["names"]}
                    for item in by_symbol.values():
                        if item["name"].lower().replace(" ", "") in names:
                            found = item
                            break

            if found is None:
                resolved[key] = {"error": f"{key} introuvable dans les marchés Deriv."}
                print(f"[Deriv] {key} introuvable.")
            else:
                resolved[key] = found
                state = "ouvert" if found["open"] else "fermé"
                print(f"[Deriv] {key} -> {found['symbol']} ({found['name']}, marché {state})")

        return resolved

    def candles(self, symbol, granularity, count=1000):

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
