# Agent Computer 中文上手

[English](quickstart.md) · [简体中文](quickstart.zh-CN.md) · [项目介绍](../README.md)

Agent Computer 把你自托管的
Linux 桌面、Chromium、终端和文件接入任何支持 Streamable HTTP + OAuth 的 Agent 或 MCP 客户端（ChatGPT 只是其中一个示例）。你可以看着它操作，也能直接点击、输入，
再把完成的文件下载下来。文件与代码工具由 [Coding Tools MCP](https://github.com/xyTom/coding-tools-mcp) 提供。

模型、规划和任务推进由客户端负责。本项目提供电脑，没有内置模型循环或调度器；
客户端停止调用后，服务不会自行持续思考。这是面向单一可信用户的预览版。

## 第一版先用 GitHub Actions 限时体验

按 [GitHub Actions 开发/测试指南](actions-preview.zh-CN.md)（[English](actions-preview.md)），在你自己的 Fork 中启动一次临时会话。
Quick Tunnel 路线不需要本机 Docker 或 Cloudflare 账号；你的客户端仍需允许自定义 MCP 写入工具。
默认就绪后运行 60 分钟，结束或取消后，文件和浏览器状态都会删除。请提前下载结果，
并遵守 GitHub 账户配额与 Actions 条款。指南内含连接步骤，接好后可做下面的首次任务。

以下 Docker 步骤保留给希望在自有主机上长期运行、保存数据的用户。

## 开始前确认

- **运行环境：**已验证 Linux x86-64。为容器预留 3 GB 内存，宿主机另留余量，
  磁盘需要容纳浏览器镜像和你的文件。预构建镜像同时支持 ARM64（含 Apple 芯片）和 macOS/Windows 的 Docker Desktop。
- **本机工具：**Git、Python 3.11+、[Docker 与 Compose 插件](https://docs.docker.com/compose/install/)。
  先启动 Docker。下面命令使用 Bash 等 POSIX shell；Windows 需要等效终端和 Linux 容器环境。
- **示例：ChatGPT 账号。**电脑操作需要自定义 MCP 的写入权限。按 2026 年 10 月 5 日核对的
  [OpenAI 官方要求](https://help.openai.com/en/articles/12584461-developer-mode-and-mcp-apps-in-chatgpt)，
  完整写入支持 Business、Enterprise、Edu 的网页端，并受工作区权限限制；Pro 的自定义 MCP
  目前仅支持读取/获取。先确认账号权限，再为部署付费。
- **远程接入：**本教程使用你控制的 HTTPS 域名和服务器。本地观看页能打开，不代表托管的 Agent
  （如 ChatGPT）能访问你电脑上的 localhost。任何 MCP 客户端都需要支持 Streamable HTTP、OAuth 授权码、
  S256 PKCE 和动态客户端注册；客户端兼容性仍需逐个验证。

这条直接连接的路径不需要在服务端配置模型 API key，但你仍需合适的客户端账号，
自行承担托管费用。可选记忆和外部 MCP 服务默认关闭，首次任务不需要配置它们。

## 1. 启动电脑

> **最快方式：**[README](../README.md#install) 里的一行安装命令可以完成这一步（以及远程接入），
> 不需要 Git 和 Python：
> `curl -fsSL https://raw.githubusercontent.com/connbot/desktop-bridge/main/install.sh | sh`。
> Windows 在 PowerShell 中运行 `irm https://raw.githubusercontent.com/connbot/desktop-bridge/main/install.ps1 | iex`。
> 国内下载镜像慢时加 `-s -- --image ghcr.m.daocloud.io/connbot/desktop-bridge:latest`；
> 没有公网 IP 时见 [frp 内网穿透指南](frp-china.zh-CN.md)。下面是从源码运行的步骤，适合开发。

在运行 Docker 的机器上执行：

```sh
git clone https://github.com/connbot/desktop-bridge.git
cd desktop-bridge
python3 scripts/setup.py
python3 scripts/doctor.py
docker compose -f compose.yaml -f compose.dev.yaml up --build -d
```

（只运行 `docker compose up -d` 会直接使用预构建镜像，不在本机构建。）产品名是 Agent Computer；仓库目录、Python 包和命令名仍保留 `desktop-bridge`，
环境变量仍使用 `BRIDGE_*`。首次构建会下载浏览器、系统包和中文字体。

```sh
docker compose ps
python3 scripts/doctor.py --running
```

`doctor.py` 只检查环境，不安装软件、不修改配置、不连接你的 Agent。`--running` 额外检查
本机 8080 的就绪状态。刚构建完尚未就绪时，稍等再运行。失败时在本机查看
`docker compose logs --tail=100 desktop`；分享日志前先去除私人信息。

**成功标志：**在 Docker 宿主机的浏览器打开 **http://localhost:8080**。
用自己的编辑器打开 `.env`，把 `BRIDGE_OWNER_TOKEN` 的值填入观看页登录框。
不要发到聊天、Issue、源码或日志，也不要把它当作 MCP Bearer token。
安装脚本首次创建私有 `.env`，再次运行不会覆盖已有配置。

登录后先看到 Linux 桌面和 Chromium，直接点击、输入即可，不需要“接管／交还”。
只是观看不会暂停 AI。连接设置、文件与活动、可选偏好与任务在右侧栏，手机上在桌面下方。

你的输入会等当前 AI 操作结束，再插入到操作之间；按住按键或鼠标按钮期间，新 AI 操作会被阻止。
松开后，客户端重新截图或获取浏览器快照即可继续，不需要你手动恢复。普通点击、输入不会终止
运行中的命令，也不隔离后台程序；后台应用或 shell 进程仍可能改变桌面。

需要真正停止工作时点 **Pause AI**，阻止新 AI 操作并尝试停止受管理 shell 进程。
**Go private** 还会阻止 AI 观察和工具访问，直到你明确点 **Resume AI**。此时你仍能操作桌面。
输入秘密前先检查正在运行的应用；暂停或隐私模式都不能撤销已发生的外部动作，也不保证终止
脱离管理的后台进程。

## 2. 分清本地地址和远程地址

| 地址 | 使用位置 |
| --- | --- |
| `http://localhost:8080` | Docker 宿主机的浏览器，尚未切换 HTTPS 时 |
| `https://你的域名/mcp` | 完成 HTTPS 部署后的远程 MCP 客户端 |
| `http://127.0.0.1:8080/static/demo.html` | Agent Computer 容器里的 Chromium，用于本地示例 |

在 **Agent connection** 中，运行在宿主机上的客户端直接复制本地地址即可。
云端客户端选择 **In the cloud → Set up HTTPS**。安装脚本会在宿主机下载所选连接器，
无需另装客户端。**Download only** 只缓存镜像，不修改设置，也不启动服务。

`localhost` 指发出请求的那台机器。托管的 Agent（如 ChatGPT）不能直接访问你的本机回环地址。
按 [HTTPS 部署教程](deployment.md) 配置域名与反向代理，将 `.env` 中的
`BRIDGE_PUBLIC_URL` 改为实际 HTTPS origin，例如 `https://computer.example.com`，
不要加 `/mcp`。然后运行 `docker compose up -d` 使新配置生效。

只代理 8080 网关，并让 Docker 端口继续绑定 `127.0.0.1`。代理必须转发整个站点，
包括 OAuth 路由与 WebSocket。不要公开 VNC 的 5900/5901、CDP 的 9222，或挂载 Docker socket。
切换 HTTPS 后，观看页也应使用这个完全一致的 HTTPS 地址。

只想短暂试用，可用 [GitHub Actions 临时预览](actions-preview.zh-CN.md)（[English](actions-preview.md)）。它是按需测试环境，
结束后文件和浏览器状态都会消失。OpenAI 另有 [Secure MCP Tunnel](https://developers.openai.com/api/docs/guides/secure-mcp-tunnels)
私网方案，但本项目尚未验证该路线；它还有独立权限、凭证和 OAuth 可达性要求，不能直接替换本教程。

**成功标志：**公网 HTTPS 观看页证书正常，部署检查里的 OAuth 元数据使用正确域名。
这只说明网络与配置可用，接下来还要验证真实客户端调用。

## 3. 接入你的 Agent

任何支持 Streamable HTTP 和 OAuth（授权码、S256 PKCE、动态客户端注册）的 Agent 或 MCP 客户端都可以接入。下面以 ChatGPT 为例，因为这是本项目已验证的客户端。其他客户端（如 Claude、Cursor）请在它添加远程 MCP 服务器的位置填入同样的值，并查看其文档确认支持；这些客户端尚未在此测试。

### 示例：ChatGPT

按 [OpenAI 当前接入说明](https://help.openai.com/en/articles/12584461-developer-mode-and-mcp-apps-in-chatgpt)
在有权限的账号/工作区开启 developer mode 并创建自定义 app。界面名称可能随版本变化。

- 名称：`Agent Computer`
- MCP 地址：`https://你的域名/mcp`
- 传输：Streamable HTTP
- 认证：**OAuth**
- 若询问客户端注册方式：**Dynamic client registration / DCR**，无需静态 client secret

扫描工具时会跳转到**你的 Agent Computer 域名**。登录后核对客户端和回调地址，再批准访问。
回到你的客户端完成添加并启用，把桌面观看页放在旁边。
在 ChatGPT 中，请在普通聊天里选择这个 app；ChatGPT 独立的 agent mode 不调用自定义 app。
后续要再次操作时，可能需要重新选择或提及 app。客户端要求确认时，先检查再批准。

**成功标志：**发送“请使用 Agent Computer 查看会话状态并截一张图，不要登录任何网站”。
应看到实际工具调用，截图与观看页是同一个桌面。仅扫描到工具还不算完成验证。

访问 token 仍在一小时后过期。注册时声明 `authorization_code` 和 `refresh_token` 的客户端，
经所有者同意后会获得每次使用都轮换的 refresh token，可以自动续期，无需每小时手动授权。
授权自首次批准起最多持续 30 天；连续 7 天未使用刷新凭据也会失效，刷新不会延长 30 天绝对上限。
授权页会明确显示这些期限。仅注册授权码模式的客户端仍需在一小时后重新授权。

**升级已有连接：**请重新创建 app 连接（或使用会重新注册客户端的连接流程），再批准一次，
让客户端获取新 OAuth 元数据、注册刷新能力并获得首个 refresh token。
仅对旧的授权码模式 client ID 再次批准，不会启用刷新能力。旧版仅有访问 token 的连接不能直接升级或续期，
过期 token 也不能换长期授权。仅刷新工具列表不会签发 refresh token。

**要撤销访问权限，请点 Sign out & revoke 并确认。** 所有访问和刷新 token、待兑换授权码
及观看页会话都会立即失效。**重启不能代替撤销授权。**

默认情况下，Docker Compose 把客户端注册信息和授权保存在数据卷中。只要沿用同一个数据卷、
所有者 token 和公开地址，重启后客户端仍可使用未过期的授权。更换所有者 token 或公开地址后，
用 `docker compose up -d` 重建容器，原有注册信息和授权就会清除。
若设置了 `BRIDGE_OAUTH_STATE=memory`，重启也会清除这两项。
观看页登录最多有效 8 小时；每次重启都会结束观看页会话，并清除待兑换授权码。

画面自动重连不会延长授权期限或 GitHub Actions 临时运行时长（默认 60 分钟）。
Quick Tunnel 重启后可能换地址。

刷新 token 只能用一次：客户端须保存每次响应中的新 token，并串行执行刷新。
重复使用旧刷新 token（包括响应丢失后重试）会撤销该次授权下所有 token，必须重新连接；
这是检测凭据被盗后重放的安全措施。

离线回归已用官方 MCP Python OAuth 客户端覆盖发现、注册、PKCE，以及模拟两次一小时过期后的
自动刷新；没有验证真实 ChatGPT 账号的长期续期或线上运行。参考
[OpenAI 刷新凭据配置说明](https://help.openai.com/en/articles/12584461-developer-mode-and-mcp-apps-in-chatgpt)和
[MCP 刷新凭据规范](https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization#refresh-tokens)。

## 4. 完成第一个可检查的任务

在选择了 Agent Computer 的聊天中发送：

> 请使用 Agent Computer。先检查会话状态；若为 READY 就开始 AI 控制。若我明确暂停或进入隐私模式，
> 请让我点 Resume AI；普通输入结束后则重新观察，再继续，不要要求我交还控制。
> 在电脑的浏览器里打开 http://127.0.0.1:8080/static/demo.html，
> 在 Project note 填入“你好，Agent Computer”，点 Save note，再读取页面确认保存提示。
> 在工作区创建 hello-agent-computer.txt，内容是同一句话，并读取文件验证。
> 最后告诉我文件名。只使用这个本地示例页面，不登录外部账号。

逐项检查：

1. 共享 Chromium 显示 acceptance lab 和 `Saved: 你好，Agent Computer`。
2. 客户端确实读回了刚创建的文件。
3. 展开观看页 **Files & activity**，在 **Your files** 点 **Refresh**，下载 `hello-agent-computer.txt`，打开检查内容。

页面里的 **Save note** 只更新页面显示；后面的单独创建文件才产生可下载结果。
这一步能检查浏览器、文件工具和下载，不依赖外部网站。只有截图或一句“完成了”还不够。

### 下一步：做一个小工具，再修改它

这是需要启动本地服务器的可选练习。默认 `safe` 命令策略可能以 `PERMISSION_REQUIRED`
拒绝该命令。遇到这种情况，保留已生成的文件，停止被拒绝的步骤；不要让模型自动修改权限模式
或换写法绕过拒绝。所有者可另外审阅 [命令权限说明](deployment.md#command-permissions)。
上面的首次任务不需要 shell 服务器。

> 在工作区的 budget/index.html 创建单文件 HTML 预算计算器，包含交通、餐饮、门票三个
> 数字输入框，初值为 20、40、30，自动显示合计。在工作区用受管理命令启动
> `python3 -m http.server 8765 --bind 127.0.0.1 --directory budget`，
> 用电脑里的 Chromium 打开 http://127.0.0.1:8765，确认合计是 90；把门票改成 50，
> 确认合计是 110。读回保存的文件，告诉我下载路径。只用示例数据，不安装软件包。

再追加：“增加杂费一栏，初值 10。交通、餐饮、门票设为 20、40、50，检查合计是否为 120。”
结构化浏览器只接受 HTTP(S)，因此需要本地静态服务器，不能直接用 `file://`。
让服务器保持为受管理进程，不要后台脱离管理，也不用额外开放公网端口。普通点击、输入不会停止
这个进程；明确选择 **Pause AI** 或 **Go private** 则可能停止它，恢复后可让客户端重新启动。
这些是任务示例，模型的成功率没有保证；实际测试见 [验证记录](validation.md)。

## 常见问题

| 现象 | 下一步 |
| --- | --- |
| 找不到 Docker / daemon 不可用 | 安装并启动 Docker，重新运行 doctor。不要用放宽 socket 权限来掩盖问题。 |
| 构建或启动失败 | 检查内存、磁盘和本地容器日志；构建需要能访问依赖源。 |
| 观看页有了，但画面为空 | 画面会自动重连。若持续断开，检查就绪状态、托管会话是否结束、代理的 WebSocket 转发；授权过期则重新登录。 |
| OAuth 跳到 localhost / 错误域名 | 修正 `BRIDGE_PUBLIC_URL`，只写 HTTPS origin，运行 `docker compose up -d`。 |
| 改成 HTTPS 后本地登录/画面失败 | 改用配置中的 HTTPS 观看地址；cookie 和 WebSocket 都检查该 origin。 |
| 客户端没有创建入口/写入工具（ChatGPT 请见 OpenAI 指南） | 核对账号、工作区权限和客户端文档；服务可访问不代表账号有权限。 |
| `PERMISSION_REQUIRED` | 默认 `safe` 策略可能拒绝该命令。停止这一步，保留现有结果，让所有者审阅权限。不要自动切换 `trusted`/`dangerous`，也不要改写命令绕过拒绝。 |
| `UNAUTHORIZED` / `INVALID_GRANT` | 先确认服务仍在运行。授权到期、被撤销、丢失或刷新 token 被重复使用时需重连；旧版仅访问 token 的连接需重新注册客户端并批准一次才能获得刷新能力。不能把所有者密码作为 bearer token。 |
| `unregistered client` | 先核对公开地址和数据卷，再重新创建连接以注册客户端。 |
| `CONTROL_NOT_OWNED` | 如果你明确暂停或进入隐私模式，点 **Resume AI**。模型不能自行解除这些状态；单纯空闲不会暂停 AI，也不会停止受管理进程。 |
| `HUMAN_INPUT_ACTIVE` | 等待排队输入完成、松开按键/鼠标按钮；客户端重新观察后继续，不要重放旧操作，也不需要点交还。 |
| `STALE_OBSERVATION` | 重新截图/获取浏览器快照，再做下一步，包括你手动输入之后。 |
| `OUTCOME_UNKNOWN` | 先检查页面、文件或外部状态；不能换个 action ID 就盲目重放可能已完成的操作。 |
| `AMBIGUOUS_TARGET` | 刷新快照，使用唯一且完全匹配的 accessible role/name，或检查截图。 |
| 文件找不到 / 下载 413 | 确认文件在 `/data/workspace`。观看页单文件下载上限 20 MiB；更大文件用宿主机 Docker 工具取出。 |
| 偏好存储显示 disabled | 默认如此，不影响首次任务。确有需要时再配置 [context provider](context-providers.md)。 |

需要帮助时按 [问题反馈清单](../CONTRIBUTING.md#getting-help) 提供脱敏信息，不要公开 token 或私人文件。

## 关闭、恢复与安全边界

```sh
docker compose stop
docker compose start
```

命名卷保留工作区文件、浏览器配置和动作收据，默认也保留 OAuth 授权。运行中的进程会停止，
模型任务不会自行继续。下载重要结果，私下备份数据。不要把 `docker compose down -v`
当作排错命令，它会删除卷内数据。

这是单一可信用户的环境，不是多租户强隔离。浏览器、网关与任意 shell 共用容器，
Chromium 的内部 sandbox 未启用。**Go private** 阻止模型观察与工具访问，但不能撤销
已提交的外部动作，也不能保证终止脱离管理的后台进程。请先使用公开信息和测试数据，
连接私人账号前阅读 [安全说明](../SECURITY.md)。

### 可选：网页初始化向导

[网页向导评审版](initializer.md)提供中文分步设置：GitHub 必需，Cloudflare 账号和
域名可跳过。目前尚未部署为正式服务，离线模拟只创建虚构资源，不提供平台域名。
临时地址每次启动会变化；用户自己的固定域名也不会保留电脑文件，重启后可能仍需
重新创建 Agent 连接或再次授权。
