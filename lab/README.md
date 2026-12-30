# AsOfData lab

A page on your own PC for testing ideas on our data and Indian share prices, with [Microsoft Qlib](https://github.com/microsoft/qlib). Ask in plain English, or fill in the form.

- **ChatGPT or Claude** turns the question into the settings of a test. It never works out a result.
- **Qlib** runs the test, and trains the models.
- Only this PC can open the page, because it has no login.

## Set up

You need Python 3.11, [uv](https://docs.astral.sh/uv/getting-started/installation/), and this repo. In the `lab` folder (Windows PowerShell):

```powershell
uv venv --python 3.11
uv pip install --require-hashes -r requirements.txt
```

**Data.** It is not in git, and must never be: the prices are from our Fyers login. The quickest way is the two files in our private Hugging Face dataset `AsofData/asofdata-lab`. Signed in to an account that may read it, download `lab-data-1.zip` and `lab-data-2.zip` from its **Files** tab, then in the `lab` folder:

```powershell
Expand-Archive PATH_TO\lab-data-1.zip -DestinationPath .
Expand-Archive PATH_TO\lab-data-2.zip -DestinationPath . -Force
```

It holds the prices, the older Vahan months and the results of the last training. (Its `data/archive` folder is no longer used.) To make the parts yourself instead:

| What | Where | How to get it |
|---|---|---|
| Daily prices | `data/prices` | Copy the folder from a teammate, or run `get_prices.py PATH_TO_FYERS_LOGIN_FILE` (about 100 minutes; it can be stopped and started again) |
| Vahan, 2015 to 2024 | `data/vahan` | Copy the folder, or run `fetch_vahan.py` once |

**The collected data** (Vahan for this year and last, oil and gas, and every other feed) is read from our private Hugging Face dataset each time the page starts, so this PC needs no archive folder. The lab can only read it, with a token of its own:

1. On Hugging Face, open **Settings**, **Access Tokens**, and create a **fine-grained** token. Under the repository permissions, choose only the dataset `AsofData/asofdata-raw` and tick only read access to its contents.
2. In the `lab` folder, run this. It asks for the token without showing it, and keeps it in the PC's own password store:

```powershell
.venv\Scripts\python.exe -m keyring set asofdata-lab hugging-face
```

Never put the token in a file or a chat. If the dataset cannot be read, the lab says why and does not start. It never shows older data as new.

**The assistant** works with ChatGPT or Claude. It uses ChatGPT if `OPENAI_API_KEY` is set, and Claude otherwise. The page says which one gets the question. Either needs an account with paid API credit, which is separate from a ChatGPT or claude.ai subscription. Never put a key in a file here. Without one, the form still works.

- **ChatGPT:** make a key at https://platform.openai.com. In the PowerShell window where you run the page, type this before `serve.py`. It asks for the key without showing it, and forgets it when the window closes:

  ```powershell
  $key = Read-Host "Paste your key" -AsSecureString
  $env:OPENAI_API_KEY = [Net.NetworkCredential]::new('', $key).Password
  ```

- **Claude:** sign in with `ant auth login`, or set `ANTHROPIC_API_KEY` the same way (ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart).

## Run

```powershell
.venv\Scripts\python.exe serve.py        # then open http://127.0.0.1:7400
.venv\Scripts\python.exe run_models.py   # trains the models; restart is not needed, reload the page
.venv\Scripts\python.exe -m pytest tests    # tests: made-up data, no network, no key
```

Close the page's program before training, if the PC has less than 16 GB of memory.

## Add a signal

Everything that gives a column for each day and share is a `Plugin` (`lab/plugins.py`). Write one, add it to the list in `lab/real.py`, and it is on the page and known to the assistant. Check it with `uses_no_future`, which finds a signal that looks ahead.

## Keep in mind

- Every number is used only from after it was known. Vahan months before December 2026 are the exception: nobody saved what was known then, so those are today's revised numbers.
- The oil and gas signal covers four refiners, from December 2022, so hold two at most. That is too few to prove much.
- Only shares that still trade are here, and prices leave out dividends.
- Trying many ideas finds some that look good by luck. The page counts how many you tried.
- Nothing here is advice to buy or sell.
