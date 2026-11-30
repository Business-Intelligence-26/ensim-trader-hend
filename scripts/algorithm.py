import json, math, time
from pathlib import Path
import requests

# Fill these in with the URLs the organizer gave you when they registered you:
MARKET_URL = "https://raw.githubusercontent.com/exofri/ensim-trade-center/refs/heads/main/docs/data/market.json"
HOLDINGS_URL = "https://raw.githubusercontent.com/exofri/ensim-trade-center/refs/heads/main/traders/hendzormati/holdings.json"
#https://raw.githubusercontent.com/exofri/ensim-trade-center/refs/heads/main/traders/hendzormati/holdings.json

ORDER_MULTIPLIER = 2
MARKET_MAX_SIGNAL = 1.0
MIN_STOCK_RESERVE = 700
MIN_MONEY_RESERVE = 50 # never let a buy signal spend below this much money

def fetch_json(url):
    resp = requests.get(url, proxies={"http": None, "https": None}, timeout=(10, 20))
    resp.raise_for_status()
    return resp.json()

def analyze_prices(prices):
    recent = prices[-24:]
    if len(recent) < 24:
        return 0.0, 0.0
    if any(not math.isfinite(price) or price <= 0 for price in recent):
        raise ValueError("Invalid recent prices")

    average = sum(recent[-12:]) / 12
    gap = average - recent[-1]
    noise = sum(abs(current / previous - 1) for previous, current in zip(recent, recent[1:])) / 23
    threshold = max(0.005, min(0.03, noise))
    relative_gap = gap / average
    signal = 0.0 if abs(relative_gap) < threshold else max(-MARKET_MAX_SIGNAL, min(MARKET_MAX_SIGNAL, ORDER_MULTIPLIER * relative_gap))
    return signal, gap


def compute_signal(prices):
    return analyze_prices(prices)[0]


def main():
    market = fetch_json(MARKET_URL)
    products = market["products"]
    history = market["history"]

    if not history:
        raise ValueError("Market feed has no prices")
    journal = Path("docs/decision_history.json")
    records = json.loads(journal.read_text(encoding="utf-8")) if journal.exists() else []
    tick = history[-1]["t"]
    if type(tick) is not int:
        raise ValueError("Market tick must be an integer")
    last_tick = max(
        (record["market_tick"] for record in records if type(record.get("market_tick")) is int),
        default=-1,
    )
    if tick <= last_tick:
        print(f"Tick {tick} already covered (last recorded tick {last_tick}). No update.")
        return

    holdings = fetch_json(HOLDINGS_URL)
    cash = holdings["money"]
    inventory = holdings["products"]
    if not math.isfinite(cash) or cash < 0 or any(
        not math.isfinite(inventory[p]) or inventory[p] < 0 for p in products
    ):
        raise ValueError("Invalid holdings")
    analyses = {p: analyze_prices([row[p] for row in history]) for p in products}
    decision = dict.fromkeys(products, 0.0)
    budget = max(0, cash - MIN_MONEY_RESERVE)
    prices = {p: history[-1][p] for p in products}
    if any(not math.isfinite(price) or price <= 0 for price in prices.values()):
        raise ValueError("Invalid latest price")

    def buy_potential(product):
        signal, gap = analyses[product]
        if signal <= 0:
            return 0.0
        tenths = min(math.floor(signal * 1000), math.floor(budget * 10 / prices[product]))
        return tenths * gap / 10

    for p in sorted(products, key=buy_potential, reverse=True):
        price = prices[p]
        signal, _ = analyses[p]
        requested = math.floor(abs(signal) * 1000)
        if signal > 0:
            tenths = min(requested, math.floor(budget * 10 / price))
            budget = max(0, budget - tenths * price / 10)
            decision[p] = tenths / 1000
        elif signal < 0:
            decision[p] = -min(requested, math.floor(max(0, inventory[p] - MIN_STOCK_RESERVE) * 10)) / 1000

    decision["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    records.append({
        "published_at": decision["updated_at"],
        "market_tick": tick,
        "signals": {p: decision[p] for p in products},
    })
    with open("decision.json", "w") as f:
        json.dump(decision, f, indent=2)
    journal.write_text(json.dumps(records, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote decision.json: {decision}")

if __name__ == "__main__":
    main()
