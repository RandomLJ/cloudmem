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

Run `python tests/wheel_smoke.py --previous` for the upgrade and downgrade check. This uses the pinned 0.6.0 wheel in dist or downloads it from the GitHub release and verifies its hash. Update the fixture and assertions as the compatibility baseline advances.

After building the wheel, use x64 Python 3.10–3.12 with Pillow on Windows to run `python packaging/windows.py`. The build pins the [embeddable Python runtime](https://www.python.org/downloads/release/python-31411/) by SHA-256. For macOS, install uv and run `python packaging/macos.py`. The desktop CI job produces unsigned test artifacts only. Test installation, upgrades, startup and uninstall on a clean OS before distributing a signed desktop release.

## Managing changes and releases

- Keep each change focused. Include regression tests and record user-visible changes under **Unreleased** in [CHANGELOG.md](CHANGELOG.md). Document any change to storage, permissions or compatibility.
- Use `cloudmem/_version.py` as the version source. Development builds use `X.Y.Z.devN`. Both plugin manifests render that as `X.Y.Z-dev.N`. Keep README download links on the latest published tag.
- Keep optional integrations in extras. Compare wheel size with the previous release and explain any significant increase. The offline wheel check installs without dependencies and runs `pip check`.
- For a release, set the final version, date the changelog entry and record verified coverage in [docs/validation.md](docs/validation.md). Build from a clean checkout and run the checks above. Tag the tested commit as `vX.Y.Z` after CI passes. Never move an existing release tag.
- Publish the matching wheel, source archive and SHA-256 checksums together. Verify installation from the public download before updating the README links and starting the next development version.
