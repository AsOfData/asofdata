"""Start the page: python serve.py, then open http://127.0.0.1:7400"""
import uvicorn

from lab import engine, real
from lab.app import HOST, Lab, create_app
from lab.assistant import Assistant, chosen

if __name__ == "__main__":
    prices = real.prices()
    store = real.DATA / "qlib"
    engine.write_store(prices, store)
    engine.start(store)
    lab = Lab(prices, real.nifty(), real.plugins(), real.RESULTS)
    uvicorn.run(create_app(lab, Assistant(lab.choices(), chosen())), host=HOST, port=7400, log_level="warning")
