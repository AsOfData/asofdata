"""Train Qlib's models without and with our data, and save the comparison for the page. Takes several minutes."""
import json
import sys
from datetime import datetime

import pandas as pd

from lab import engine, real
from lab.models import compare
from lab.plugins import build
from lab.results import summary

# Each label looks two days ahead, so tuning stops a few days before the scored period.
PERIODS = {"train": ("2017-01-02", "2022-12-30"), "valid": ("2023-01-02", "2023-12-26"), "test": ("2024-01-01", "2026-12-24")}

if __name__ == "__main__":
    models = sys.argv[1:] or ["Linear", "LightGBM"]
    collected = real.collected()
    prices = real.prices()
    store = real.DATA / "qlib-models"
    engine.write_store(prices, store)
    engine.start(store)
    shares = list(prices.index.unique("instrument"))
    fields, names = engine.price_signals()
    parts = [engine.features(fields, names, shares[n:n + 40]) for n in range(0, len(shares), 40)]
    signals = pd.concat(parts).sort_index()
    del parts
    signals = signals[signals.index.get_level_values("datetime") >= PERIODS["train"][0]]
    label = engine.features([engine.LABEL], ["label"], shares)["label"].reindex(signals.index)
    vahan = real.vahan(collected)
    ours = build(prices, [vahan]).reindex(signals.index).astype("float32")
    group = sorted(ours.dropna(how="all").index.unique("instrument"))
    print(len(shares), "shares,", len(signals), "rows,", len(group), "with our data", flush=True)
    found = compare(signals, ours, label, prices["close"], PERIODS, models, hold=20, swap=2, cost=0.002, group=group)
    nifty = real.nifty().pct_change().loc[slice(*PERIODS["test"])]
    found |= {"nifty": summary(nifty), "ran": f"{datetime.now():%Y-%m-%d %H:%M}", "ours": f"{vahan.name} {vahan.version}"}
    real.RESULTS.mkdir(exist_ok=True)
    (real.RESULTS / "models.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
    print(json.dumps(found, indent=1))
