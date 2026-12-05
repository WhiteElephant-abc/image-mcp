# Image Fetch MCP Server

单文件 MCP 服务器，通过 `uv run --script` 运行，接收图片 URL 并下载，把图片作为 `image` 内容块返回给模型。用于解决 Figma MCP 等只返回图片链接、模型看不到图的问题，无需再用 Bash 拉取而触发权限审批。

## 工具

| Tool | 说明 |
|------|------|
| `fetch_image` | 下载 http/https 图片 URL，返回格式/大小摘要和 `image` 内容块 |

## 安装

依赖 [uv](https://docs.astral.sh/uv/)。`server.py` 内嵌 PEP 723 依赖声明，首次运行时 uv 自动安装。

```bash
install -m 755 server.py ~/.local/bin/image-mcp
```

## systemd（用户级）

```bash
install -m 644 image-mcp.service ~/.config/systemd/user/image-mcp.service
systemctl --user daemon-reload
systemctl --user enable --now image-mcp
```

服务文件中的启动命令：

```
%h/.local/bin/image-mcp
```

## 更新

```bash
git pull
install -m 755 server.py ~/.local/bin/image-mcp
systemctl --user restart image-mcp
```

## 接入

MCP 端点：

```
http://127.0.0.1:8137/mcp
```

Claude Code：

```bash
# 全局生效，所有项目可用
claude mcp add --scope user --transport http image-mcp http://127.0.0.1:8137/mcp

# 仅当前项目生效
claude mcp add --transport http image-mcp http://127.0.0.1:8137/mcp
```

## 说明

- 仅支持 PNG、JPEG、GIF、WebP；单张上限 5 MB（Anthropic API 单图上限），超限直接返回错误。
- 仅接受 http/https URL；请求不携带认证头，适用于 Figma 等带签名的直链。
- 按文件魔数识别格式，Content-Type 缺失或不准确时仍可识别。
- 代理通过环境变量 `HTTPS_PROXY` / `HTTP_PROXY` 设置；systemd 部署时需在 drop-in 中提供：
  ```ini
  [Service]
  Environment=HTTPS_PROXY=http://127.0.0.1:7890
  ```
- 默认监听 `127.0.0.1:8137`，可用 `--host` / `--port` 覆盖。MCP Streamable HTTP 没有内置鉴权，不要直接暴露到公网。
- GET `/mcp` 返回 400 属正常，需要先建立 MCP 会话。
- 5xx 与传输错误自动退避重试，最多 3 次；30x 自动跟随。
