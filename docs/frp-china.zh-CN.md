# 中国大陆：用 frp 通过自己的 VPS 接入

[返回 README](../README.md#remote-access) · [中文上手](quickstart.zh-CN.md)

适用于：Agent Computer 装在**没有公网 IP** 的电脑或内网服务器上（家宽、公司内网、校园网），
希望 ChatGPT、Claude 等托管 Agent 通过一个**稳定的 HTTPS 域名**访问它。

Cloudflare Tunnel 和 Tailscale Funnel 在大陆网络下经常不稳定，而 frp 走你自己的 VPS，
链路和带宽都可控。

```text
托管 Agent ── HTTPS ──> agent.example.com (你的 VPS)
                           Caddy :443 ──> frps :8080 (仅容器内网)
                                             ▲
                                             │ frp 隧道（TLS，出站 7000 端口）
                                             │
你的电脑：frpc（Compose 的 frp profile）──> desktop:8080（只监听 127.0.0.1）
```

安全前提：
- 所有流量都要先经过 Agent Computer 网关自身的登录和 OAuth。
- 桌面端口只绑定 127.0.0.1，VNC 和 CDP 端口从不对外开放。
- **不要**在 frp 或 Caddy 上加 Basic Auth（`httpUser`/`httpPassword`），也不要加别的登录墙。Agent
  必须能直接访问 OAuth 发现地址和 `/mcp`，加了反而会导致连接失败。

## 0. 准备

- **一台香港或海外 VPS**，最低配置即可（1 核 / 512 MB），系统任选，装好 Docker。
  > 为什么不用大陆 VPS：大陆服务器用域名在 80/443 端口提供网站需要先完成 ICP 备案，
  > 否则会被拦截。香港和海外节点不需要备案，到海外 Agent 服务的延迟也更低。
- **一个域名**，比如 `agent.example.com`。添加一条 A 记录指向 VPS 的 IP。
- 生成一个长随机 token 给 frps 和 frpc 共用，**不要**用 Agent Computer 的 owner token：

  ```sh
  openssl rand -base64 32
  ```

## 1. VPS：运行 frps 和 Caddy

在 VPS 上新建目录 `~/frp-relay`，写入两个文件。

`frps.toml`：

```toml
bindPort = 7000
vhostHTTPPort = 8080              # 只在 Docker 内网使用，不对外开放
auth.method = "token"
auth.token = "替换为上面生成的随机 token"
transport.tls.force = true        # 只接受加密的 frpc 连接
```

`compose.yaml`（把 `agent.example.com` 换成你的域名）：

```yaml
services:
  frps:
    image: fatedier/frps:v0.72.0
    command: ["-c", "/etc/frp/frps.toml"]
    ports:
      - "7000:7000"
    volumes:
      - ./frps.toml:/etc/frp/frps.toml:ro
    restart: unless-stopped
  caddy:
    image: caddy:2.11.9
    # 自动申请和续期 HTTPS 证书，并保留原始 Host 头，frps 靠它路由
    command: ["caddy", "reverse-proxy", "--from", "agent.example.com", "--to", "frps:8080"]
    ports:
      - "80:80"
      - "443:443"
      - "443:443/udp"
    volumes:
      - caddy-data:/data
    restart: unless-stopped
volumes:
  caddy-data:
```

```sh
chmod 600 frps.toml
docker compose up -d
```

防火墙或安全组只放行 **80、443、7000** 三个端口。不要开放 frps 的 dashboard。

## 2. 本机：安装并选择 frp

macOS / Linux：

```sh
curl -fsSL https://raw.githubusercontent.com/connbot/desktop-bridge/main/install.sh | sh -s -- \
  --remote frp --public-url https://agent.example.com \
  --image ghcr.m.daocloud.io/connbot/desktop-bridge:latest
```

Windows（PowerShell）：

```powershell
& ([scriptblock]::Create((irm https://raw.githubusercontent.com/connbot/desktop-bridge/main/install.ps1))) -Remote frp -PublicUrl https://agent.example.com -Image ghcr.m.daocloud.io/connbot/desktop-bridge:latest
```

第一次运行时，安装脚本会在 `~/agent-computer/frpc.toml` 生成一个模板（仅当前用户可读），然后停下来。
打开这个文件，填入以下三项：

```toml
serverAddr = "你的 VPS IP"
serverPort = 7000
auth.method = "token"
auth.token = "和 frps 相同的随机 token"
transport.tls.enable = true

[[proxies]]
name = "agent-computer"
type = "http"
localIP = "desktop"               # Compose 内的服务名，不要改成 127.0.0.1
localPort = 8080
customDomains = ["agent.example.com"]
```

（Windows 用户如果没有这个模板，就在安装目录手动创建 `frpc.toml`，内容同上。）

保存后**再运行一次同样的安装命令**。它会：
1. 启动桌面和 frpc；
2. 在容器里从头到尾检查一遍：HTTPS → 地址匹配 → OAuth 发现 → `/mcp` → 客户端注册 → 授权页 → 桌面流；
3. 打印给 Agent 用的地址 `https://agent.example.com/mcp`。

之后可以随时重新检查：

```sh
cd ~/agent-computer && docker compose exec desktop python3 -m desktop_bridge.remote_check
```

在浏览器里打开 `https://agent.example.com`，用 owner token 登录。在 Agent 里添加
`https://agent.example.com/mcp`：传输方式选 Streamable HTTP，认证选 OAuth。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 检查显示 HTTPS 失败或域名无法解析 | 确认 A 记录已生效（`nslookup agent.example.com`），并确认 VPS 的 80/443 已放行，Caddy 才能申请证书。 |
| 502 / 504 | frpc 没连上，或 `localIP` 写错了。查看 `docker compose logs tunnel-frp`，应能看到 `start proxy success`。 |
| 地址不匹配（Address match） | `--public-url` 必须和 frpc 的 `customDomains`、浏览器里的地址完全一致，不要带 `/mcp`。 |
| 7000 端口被限速或封锁 | 把 frps 的 `bindPort` 改成其他常见端口（如 8443；VPS 的 compose.yaml 端口映射和 frpc 的 `serverPort` 要同步修改），或在两端都设置 `transport.protocol = "websocket"`。 |
| 镜像拉取慢 | 桌面镜像用 `--image ghcr.m.daocloud.io/connbot/desktop-bridge:latest`。frpc 来自 Docker Hub，可在 Docker 的 `registry-mirrors` 里配置镜像加速。 |
| 更换域名 | 用新的 `--public-url` 重新运行安装命令。所有 Agent 的授权会因此失效，需要重新添加。 |

## 其他选择

- **Cloudflare Tunnel**（`--remote cloudflare`）：不需要 VPS。项目默认使用 `http2` 协议，在大陆通常比 QUIC 稳定，但仍可能断流。
- **Tailscale Funnel**（`--remote tailscale`）：不需要域名，但流量经 Tailscale 中继，大陆延迟较高。
- **有公网 IP 的服务器**：如果已经备案或在海外，直接用 `--remote https --domain 你的域名`。
