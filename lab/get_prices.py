"""Download the daily prices in shares.txt. It can be stopped and started again.

python get_prices.py PATH_TO_FYERS_LOGIN_FILE
"""
import sys
from datetime import date
from pathlib import Path

from lab.prices import Fyers, download, read_auth

HERE = Path(__file__).resolve().parent
START = date(2016, 1, 1)

client = Fyers(read_auth(Path(sys.argv[1])))
end = date.today()
folder = HERE / "data" / "prices"
folder.mkdir(parents=True, exist_ok=True)
if not (index := folder / "_NIFTY50.parquet").exists():
    client.daily("NIFTY50", START, end, symbol="NSE:NIFTY50-INDEX").to_parquet(index, index=False)
failed = download(client, (HERE / "shares.txt").read_text().split(), folder, START, end)
print(len(list(folder.glob("*.parquet"))) - 1, "shares saved;", len(failed), "failed")
print(*failed.values(), sep="\n")
