from pathlib import Path
import argparse
import uvicorn

if __name__ == "__main__":
    from backend import offline

    offline.install()
    cli = argparse.ArgumentParser(description="启动隐检本地工作台")
    cli.add_argument("--port", type=int, default=8765)
    args = cli.parse_args()
    if not (Path(__file__).parent / "frontend/dist/index.html").is_file():
        cli.error("请先在 frontend 目录运行 npm ci 和 npm run build")
    uvicorn.run("backend.api:app", host="127.0.0.1", port=args.port, access_log=False)
