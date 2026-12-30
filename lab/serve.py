"""Start the page: python serve.py, then open http://127.0.0.1:7400"""
import sys

import uvicorn

from lab import engine, real
from lab.app import HOST, Lab, create_app
from lab.assistant import Assistant, chosen
from lab.collected import CollectedError

if __name__ == "__main__":
    try:
        collected = real.collected()
        plugins = real.plugins(collected)
    except CollectedError as e:
        sys.exit(f"The lab did not start, because its data cannot be read: {e}")
    prices = real.prices()
    store = real.DATA / "qlib"
    engine.write_store(prices, store)
    engine.start(store)
    lab = Lab(prices, real.nifty(), plugins, real.RESULTS, collected.feeds)
    uvicorn.run(create_app(lab, Assistant(lab.choices(), chosen())), host=HOST, port=7400, log_level="warning")
