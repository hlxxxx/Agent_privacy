#!/bin/zsh
cd "${0:A:h}" || exit 1
url='http://127.0.0.1:8765/'

ready() {
  curl --noproxy '*' -fsS --max-time 1 "$url" 2>/dev/null |
    grep -Fq '<title>隐检 · 图文隐私工作台</title>'
}

if ready; then
  exec open "$url"
fi

if [[ ! -x .venv/bin/python || ! -f frontend/dist/index.html ]]; then
  print -u2 '请先按 README.md 中的「新电脑首次安装」完成安装。'
  exit 1
fi

print "正在启动隐检。使用期间请保留此窗口，按 Control+C 可停止服务。"
(
  for attempt in {1..60}; do
    if ready; then
      open "$url"
      exit
    fi
    sleep 0.5
  done
  print -u2 "页面未能自动打开。服务就绪后可访问 $url"
) &
exec .venv/bin/python run.py --port 8765
