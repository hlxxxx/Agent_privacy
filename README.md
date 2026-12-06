# 隐检 · 图文隐私处理工作台

隐检在发布前检查配文、聊天截图、旅行照片和活动物料。每个风险项由使用者决定遮挡、替换、保留或标为误报。应用把确认后的素材重新渲染并复检，提供 PNG、UTF-8 正文和多文件 ZIP 下载。

本版对应 `product_design_v2.md` 的 P0 范围。旧设计中的平台规则排障、跨图推断、票据增强及远程模型配置属于 P1。

## 本机启动

已完成首次安装的 Mac 可以在访达里双击 `启动隐检.command`。它会打开首页，服务已启动时会直接复用。使用期间请保留启动服务的终端窗口。

也可以在项目目录中运行以下命令。

```sh
uv run --offline --no-sync python run.py
```

浏览器打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)。端口可以用 `--port 8766` 指定。按 Ctrl+C 关闭服务。服务只监听回环地址，单实例同时提供网页和 API。

### 新电脑首次安装

需要 uv、Node.js 22 或 24、npm 和桌面 Chrome。以下命令可在 macOS 终端或 Windows PowerShell 中运行。首次安装需要网络，完成后可以断网启动和扫描。

```sh
uv sync --frozen --python 3.12
npm --prefix frontend ci
npm --prefix frontend run build
uv run --offline --no-sync python run.py
```

Python 依赖、前端依赖和 OCR 权重分别由 `uv.lock`、`frontend/package-lock.json` 和随 Python wheel 分发的模型文件固定。首次使用时校验三个 PP-OCR 权重及人脸级联文件的 SHA-256。离线试用不需要安装 Ollama。修改前端后重新运行构建命令，修改后端后重启服务。

## 第一次试用

1. 在首页点 **体验示例**，会直接扫描一张合成微信群聊截图和含测试手机号的配文。使用自己的素材时，拖入图片或切到「正文」粘贴文字，点 **开始扫描**。
2. 复核页自动定位当前风险。图片可选 **遮挡此处**，正文可选 **隐藏这段文字**。确认后会定位下一项，展开「全部风险项」可回看和修改决定。
3. 完成所有待处理项后，点 **确认并导出**。高风险保留项、误报项和检测缺口需要逐项勾选。结果页可分别下载图片、复制正文或下载整包。
4. 点 **立即清理** 可删除本次任务在服务中的素材和副本。已下载到浏览器下载目录的文件由使用者管理。

支持仅正文、仅图片和图文混合。正文限 4000 字，单次最多 3 张单帧 JPG、PNG 或 WebP，单张限 10 MB、2400 万像素。微信手机端浅色版单聊和群聊有专门的布局候选检测，其他版式会提示人工核对。图像文字按字符框定位，无法可靠对齐时使用整行候选框。二维码工具仅定位图案。人脸定位的结果需要人工判断，侧脸、遮挡、小脸和暗光尤其容易漏检。

## 本地模型

默认尝试 **127.0.0.1:11434** 的 Ollama 服务。需要使用可选模型时，请在试用前自行安装本地权重并启动相应服务。OpenAI-compatible 本地服务可通过环境变量 `YINJIAN_MODEL_API=compatible` 选择，默认端口 1234，`YINJIAN_MODEL_PORT` 可覆盖端口。端点地址在代码内固定为回环 IP。

模型只收到场景与命中类别枚举，返回建议关注的类别。图片、正文、保留备注及识别原文均留在确定性检测流程内。服务超时或不可用时，基础模式继续提供图片、正文检测、手动复核与导出。

## 数据、复核与清理

- 默认运行目录为项目下的 `.runtime/`。可用 `YINJIAN_DATA` 指向应用专用目录。启动时会清空该目录的 `tasks/` 子目录。
- 任务文件使用随机句柄。原始上传副本设为只读，方向归一化后的 RGB 图用于画布与导出。正文草稿、OCR 块、复核决定与撤销栈保存在服务进程内。同一会话刷新可恢复已保存的决定。
- 过期时间从任务接收起固定为一小时。重试、修改和重扫均沿用原到期时间。请求入口检查到期时间，后台清理器每半秒检查一次。服务重启先清理上次运行的任务。
- 导出凭证绑定素材摘要、复核版本、决定快照和逐项确认，有效期最多两分钟。预览和导出使用服务端给出的相同 4 像素外扩边界。整批校验覆盖像素、遮挡邻域文字、图像元数据和最终正文，任一素材失败都会关闭全部下载。
- `.runtime/audit.sqlite` 使用 WAL，保留七天事件代码、耗时和模型模式。应用日志、审计表和试用反馈均排除原图、原文与完整敏感值。反馈建议由填写者决定内容，生成和复制均在浏览器内完成。
- 所有页面资源来自本机。服务校验 Host、同源请求、会话 Cookie 和写操作标记。Python 网络审计钩子限制连接目的地，模型客户端禁用代理和重定向，ONNX Runtime 遥测在加载模型前关闭。

## 开发与验证

| 模块 | 入口 |
| --- | --- |
| 任务 API、输入校验、下载 | `backend/api.py` |
| 扫描状态机、复核版本和确认门禁 | `backend/engine.py`、`backend/domain.py` |
| 可终止的工具进程、离线检测与可选模型 | `backend/worker.py`、`backend/detectors.py`、`backend/provider.py` |
| 渲染、成品复检、持久化和清理 | `backend/exporting.py`、`backend/store.py` |
| React 页面、Konva 画布、复核交互 | `frontend/src/main.tsx`、`frontend/src/Canvas.tsx`、`frontend/src/Review.tsx` |
| 合成评测集与实测记录 | `evaluation/run.py`、`evaluation/验收记录.md` |

构建前端后可独立运行后端验收。浏览器测试与性能测试要求本机 8765 端口有已启动的应用，并已安装 Chrome。

```sh
uv run --offline --no-sync pytest -q
npm --prefix frontend exec -- playwright test --config frontend/playwright.config.mjs
node frontend/performance.mjs
uv run --offline --no-sync python -m evaluation.run evaluation/generated
```

最后一条命令会在指定目录生成图像、标注及逐样本检测报告。浏览器回归会检查主流程期间页面发起的 HTTP 请求目的地。也可在断开外部网络后走一遍示例，使用 Chrome 开发者工具的 Network 面板核对来源。
