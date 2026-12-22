# Contributing

Use Python 3.10+ and Node.js 22 or later. Start in a fresh virtual environment in the checkout.

```sh
python -m pip install -e ".[desktop,dsh]"
python -m unittest discover -s tests -v
node --test tests/dsh-plugin.test.mjs
python examples/demo.py
```

For the browser and HTTP acceptance checks use disposable data and run

```sh
python -m pip install playwright wsgidav cheroot
python -m playwright install chromium
python tests/browser_smoke.py
python tests/webdav_smoke.py
```

With installed Chrome use `python tests/browser_smoke.py --chrome` instead. Add `--capture` to deliberately regenerate the README screenshot from demo data. Build distributions with `python -m pip install build` then `python -m build`. Run `python tests/wheel_smoke.py` to install the matching wheel in a temporary environment and exercise its CLI from outside the checkout.

Provide a failing example, expected behavior, OS, Python version, client version and storage provider. Use synthetic records and remove personal paths and logs. Never commit a real home or generated config. Keep the core usable with the standard library. New adapters should follow [the storage contract](docs/providers.md).
