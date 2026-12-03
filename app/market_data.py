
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
        self._request_ids = itertools.count(100)

    def _request(self, payload, expected_type, timeout=45, retries=3):
        last_error = None

        for attempt in range(1, retries + 1):
            ws = None
            req_id = next(self._request_ids)
            request = dict(payload)
            request["req_id"] = req_id

            try:
                print(
                    f"[Deriv] Requête {expected_type}, "
                    f"tentative {attempt}/{retries}, req_id={req_id}"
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
                            f"Délai dépassé pour {expected_type}"
                        )

                    ws.settimeout(remaining)

                    raw = ws.recv()

                    if not raw:
                        continue

                    try:
                        data = json.loads(raw)
                    except json.JSONDecodeError:
                        print("[Deriv] Réponse non JSON reçue.")
                        continue

                    if not isinstance(data, dict):
                        continue

                    response_type = data.get("msg_type")
                    response_id = data.get("req_id")

                    # Afficher les réponses reçues pour diagnostic.
                    print(
                        f"[Deriv] Réponse : type={response_type}, "
                        f"req_id={response_id}"
                    )

                    if data.get("error"):
                        error = data["error"]
                        raise RuntimeError(
                            error.get("message", str(error))
                        )

                    # Ignorer les réponses appartenant à une autre requête.
                    if response_id is not None and response_id != req_id:
                        continue

                    if response_type == expected_type:
                        return data

                    # Une réponse correspondant à notre requête,
                    # mais avec un type inattendu.
                    if response_id == req_id:
                        raise RuntimeError(
                            f"Réponse inattendue : {response_type}. "
                            f"Type attendu : {expected_type}. "
                            f"Contenu : {json.dumps(data)[:1500]}"
                        )

                # Cette ligne ne devrait normalement pas être atteinte.

            except Exception as exc:
                last_error = exc

                print(
                    f"[Deriv] Échec {attempt}/{retries} : "
                    f"{type(exc).__name__}: {exc}"
                )

                if attempt < retries:
                    wait = attempt * 4
                    print(f"[Deriv] Nouvelle tentative dans {wait}s.")
                    time.sleep(wait)

            finally:
                if ws is not None:
                    try:
                        ws.close()
                    except Exception:
                        pass

        raise RuntimeError(
            f"Échec de la requête Deriv '{expected_type}' "
            f"après {retries} tentatives. "
            f"Dernière erreur : {type(last_error).__name__}: {last_error}"
        )

    def find_gold_symbol(self):

        if OVERRIDE_SYMBOL:
            print(
                "[Deriv] Utilisation du symbole configuré :",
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
                "Deriv a répondu, mais aucun symbole n'est disponible."
            )

        matches = []

        for item in symbols:
            symbol = str(
                item.get("symbol")
                or item.get("underlying_symbol")
                or ""
            )

            name = str(
                item.get("display_name")
                or item.get("underlying_symbol_name")
                or ""
            )

            # Correspondance exacte privilégiée pour XAU/USD.
            if (
                symbol.lower() == "frxxauusd"
                or symbol.lower() == "xauusd"
            ):
                priority = 0
            elif "xau" in symbol.lower():
                priority = 1
            elif "gold" in name.lower():
                priority = 2
            else:
                continue

            matches.append({
                "symbol": symbol,
                "name": name,
                "priority": priority
            })

        print(f"[Deriv] {len(symbols)} symboles reçus.")
        print("[Deriv] Correspondances Gold :", matches)

        if not matches:
            raise RuntimeError(
                "Aucun symbole Gold/XAU trouvé dans active_symbols."
            )

        matches.sort(key=lambda item: item["priority"])

        selected = matches[0]

        print(
            f"[Deriv] Symbole sélectionné : "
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
                f"Granularité non supportée par Deriv : {granularity}"
            )

        if not 1 <= count <= 5000:
            raise ValueError("Le nombre de bougies doit être entre 1 et 5000.")

        print(
            f"[Deriv] Récupération de {count} bougies "
            f"pour {symbol}, timeframe={granularity}s."
        )

        data = self._request(
            {
                "ticks_history": symbol,
                "count": count,
                "end": "latest",
                "style": "candles",
                "granularity": granularity
            },
            "history",
            timeout=45,
            retries=3
        )

        candles = data.get("candles")

        if not candles:
            raise RuntimeError(
                f"Deriv n'a retourné aucune bougie pour "
                f"{symbol} ({granularity}s)."
            )

        print(
            f"[Deriv] Succès : {len(candles)} bougies reçues "
            f"pour {symbol}."
        )

        return candles
