# Contributing to Antigravity-Updater

Contributions are very welcome! This project aims to stay **zero-dependency (Python 3.9+ standard library only)** and work cleanly across Linux distributions and desktop environments.

## Design Principles
1. **No third-party runtime dependencies:** Keep everything inside `src/antigravity_updater/` stdlib-only so users never need `pip` or root privileges.
2. **Respect XDG Base Directory Specification:** Never hardcode paths outside `Paths.from_env()`.
3. **Never require `sudo`:** Everything installs in user space so immutable distros (Silverblue, Bazzite, SteamOS) work out of the box.
4. **Defensive filesystem operations:** Always validate archive members before extracting and keep updates atomic.

## Running Tests Locally

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
bash -n install.sh
```

## Opening a Pull Request
- Add or update unit tests in `tests/` for any new functionality or bug fix.
- Verify `python3 -m unittest discover -s tests -v` passes with zero failures.
- Keep commits focused and descriptive.
