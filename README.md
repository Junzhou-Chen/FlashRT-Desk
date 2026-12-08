# FlashRT Desk

在一台电脑上选择模型和设备、启动推理服务、试一次输入，再从同一个界面查看日志或释放设备。模型在选定的机器上加载，工作台负责管理它的生命周期。

![FlashRT Desk 部署总览](docs/workbench.png)

## 第一次运行

准备 Python 3.10 或以上版本。在仓库根目录运行以下命令。macOS 也可以双击 **打开 FlashRT Desk.command**。

```sh
python3 -m flashrt_desk
```

浏览器会打开 `http://127.0.0.1:7810`。在空工作区点击 **试用 Desk Guide → 启动部署 → 运行测试**，即可在本机完成一次部署。这个示例用标准库检索四条内置指南，适合先验证界面和进程连接。点击 **停止服务** 会释放工作进程，记录保留在部署历史中。

macOS 原生窗口已通过实际部署和推理测试。要使用独立桌面窗口，可以在工作台的 Python 环境中安装可选依赖，再启动原生窗口。也可以通过 `python3 -m pip install .` 安装命令行入口。

```sh
python3 -m pip install '.[desktop]'
python3 -m flashrt_desk --desktop
```

## 在自己的设备上部署模型

1. 在 **设备管理 → 添加设备** 中选择本机环境或远程 SSH。填写目标设备上能运行模型的 Python 解释器。点击 **检测环境** 检查解释器、操作系统和 PyTorch 能看到的计算设备。
2. 打开 **模型库** 选择一个模型。在 **新建部署** 中选择设备、计算后端，以及 Hugging Face 模型标识或设备上的权重目录。权重已备好时可勾选 **仅使用本地权重或已缓存的文件**。
3. 启动部署后在详情中查看权重加载日志和最终选择的后端。进入 **运行中** 后即可输入文本或上传图片测试。失败的部署会保留错误记录，点击 **重新部署** 可以修正配置后再试。
4. 模型权重和 Python 包都放在执行推理的设备上。工作台与本机服务通过回环 HTTP 通信，远程请求和响应走 SSH 标准流。模型测试用的输入和输出只在请求中传递，SQLite 保存设备信息、部署配置、状态和日志。

### Python 环境

工作台的浏览器模式仅需 Python 标准库。运行实际模型时，请先在**目标解释器**中安装适合设备驱动的 PyTorch，再准备模型依赖。已将仓库放在目标设备上时，可按任务选用以下命令。已有可用环境可以直接注册。

```sh
python -m pip install '.[text]'        # 文本对话
python -m pip install '.[vision]'      # 视觉问答、图像分类
python -m pip install '.[generation]'  # SDXL Turbo 文生图
```

自动模式从 PyTorch 探测到的加速器中选择 CUDA、ROCm 或 MPS，最后回退到 CPU。显式指定后端时，设备不可用会报错。CPU 使用单精度，聊天、视觉问答和文生图在加速器上默认使用半精度，图像分类沿用模型加载精度。当前每个部署管理一个模型进程，同一部署一次处理一个请求。GPU 默认使用目标解释器的第一个可见设备。

### 远程 SSH 和跳板机

工作台复用本机 OpenSSH 的主机别名、密钥、SSH agent 和 known_hosts。添加前，请在终端完成首次主机指纹核对，并确保以下命令能在无交互模式下退出成功。示例别名可替换为自己的服务器。

```sh
ssh -o BatchMode=yes lab-gpu true
```

需要跳板机时，在本机的 `~/.ssh/config` 为目标主机配置 `ProxyJump`，在工作台填写最终主机的别名。目标机器需要 Python 3.10+ 和所选模型的依赖。首次从模型库下载权重时，使用目标账号已有的网络连接、缓存及模型访问权限。工作台仅在本机监听，关闭控制进程会停止其管理的服务；重新打开仍可查看历史和重新部署。

## 模型与后端

| 预设 | 输入 → 输出 | 模型接口 |
| --- | --- | --- |
| Qwen3-0.6B | 文本 → 回答 | 带聊天模板的 Transformers CausalLM |
| SmolVLM-500M-Instruct | 图片和问题 → 回答 | SmolVLM 兼容处理器和视觉生成接口 |
| SDXL Turbo | 文本 → 512 × 512 图片 | Diffusers 文生图，Turbo 参数 |
| ViT Base / 16 | 图片 → 前五个类别及分数 | Transformers 图像分类 |
| Desk Guide | 问题 → 匹配的部署指南 | Python 本地检索 |

**已验证的组合**包括 Apple Silicon 上的 ViT 图像分类（MPS）、Linux RTX 5090 上通过 SSH 加载本地 Qwen3-0.6B 权重并返回文本（CUDA），以及纯 CPU 上的 Desk Guide。AMD ROCm 保留了探测和执行路径，仍待真机验证。SmolVLM 和 SDXL Turbo 的完整权重推理也待单独验收。当前的推理适配器直接使用 Transformers 或 Diffusers。FlashRT 加速内核、vLLM、SGLang、机器人动作模型和视频生成可以作为后续适配器接入。

## 如何扩展

- **同类新模型**：在模型库中点击 **导入模型**，填写模型名称、推理接口和权重来源。只要聊天模板、输入处理、输出结构和权重格式与已有接口兼容，就能复用加载、日志、测试和停止流程。SDXL Turbo 预设固定为两步、零引导强度，普通 SDXL 需要自己的采样参数。
- **已有后端上的新设备**：注册设备和 Python 环境即可。依赖版本、驱动与显存容量由该设备决定。SSH 主机与本机共用同一个模型 worker。
- **新的推理接口**：在 `flashrt_desk/runner.py` 声明依赖并实现加载和单次推理，在 `catalog.json` 添加预设。若引入视频、结构化动作等新的输入输出类型，还需要在服务端校验和前端测试面板中增加对应类型。可以从独立的新适配器调用优化引擎，并复用现有设备、日志与部署记录。
- **新的计算后端**：先补齐 worker 的探测、设备映射和精度选择，再在服务端与部署选择器中登记后端名称。新后端需要至少一次加载、推理和释放的真机验证。某个后端不支持的算子或权重格式仍需对应运行时处理。

### 代码入口

| 文件 | 作用 |
| --- | --- |
| `flashrt_desk/static/` | 部署总览、模型库、设备管理、部署详情和推理表单 |
| `flashrt_desk/server.py` | 本地 HTTP API、请求校验和静态文件 |
| `flashrt_desk/service.py` | SQLite、状态转换、本机/SSH 工作进程、日志与请求转发 |
| `flashrt_desk/runner.py` | 设备探测、模型加载、推理和 JSON 行协议 |
| `flashrt_desk/catalog.json` | 可选择的模型预设 |

`GET /api/state` 返回设备、模型及部署。注册设备和模型分别使用 `POST /api/devices` 和 `POST /api/models`。环境检测使用 `POST /api/devices/{id}/probe`。部署使用 `POST /api/deployments`，随后轮询 `GET /api/deployments/{id}` 获取状态和日志。运行后使用 `POST /api/deployments/{id}/infer` 推理，使用 `POST /api/deployments/{id}/stop` 停止。POST 请求需带上 `Content-Type: application/json` 和 `X-Desk-Client: 1`。推理时间表示工作台往返用时，包括编解码和传输。

### 验证和数据位置

```sh
python3 -m unittest discover -s tests -v
python3 -m flashrt_desk --no-browser --port 7811 --data /path/to/workspace
```

默认数据目录为 `~/.flashrt-desk/`。单元和集成测试使用独立的临时目录，覆盖重复部署、进程启动失败、取消启动、历史恢复、模型注册和本地 HTTP 接口。前端回归检查可使用 Node.js 和 Playwright：

```sh
npm install --no-save --package-lock=false playwright
npx playwright install chromium
node tests/browser-smoke.cjs
```

也可以通过 `CHROME_PATH` 指定已安装的 Chrome 可执行文件，通过 `PYTHON` 指定工作台解释器。该检查在临时工作区实际点选部署、推理、重试和模型导入，并检查窄屏布局。页面截图来自真实运行的工作台。首页的计算模块插图使用 ImageGen 绘制，见[资源说明](docs/assets.md)。
