"""Package the independent plug reader alongside a clean LX04 PC build."""
from pathlib import Path
import subprocess
import sys
import ssl


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    host = here.parents[1] / "dist" / "LX04-PC-Bridge-Host"
    if not (host / "LX04-PC-Bridge-Host.exe").exists():
        raise SystemExit("Build the Windows host first.")
    out = here.parents[1] / "build" / "plug"
    out.mkdir(exist_ok=True, parents=True)
    # Some embedded Python distributions load a rejection list from ssl.py.
    # Preserve that file alongside the frozen standard library.
    policy = Path(ssl.__file__).with_name("codex-rejected-cas.pem")
    extra = ["--add-data", str(policy) + ";."] if policy.is_file() else []
    subprocess.run([sys.executable, "-m", "PyInstaller", "--windowed", "--onedir",
        "--name", "LX04-Plug", "--icon", str(here.parent / "assets/app-icon.ico"),
        "--collect-data", "certifi", "--collect-data", "tzdata",
        "--collect-binaries", "Crypto", "--exclude-module", "PySide6",
        *extra, "--distpath", str(host), str(here / "plug_main.py")], cwd=out, check=True)

