# 生产 FTP 枚举与下载前门

## 已验证

- VPN 在线、智能路由由用户确认。
- IPDPS 门户 1 字节 HTTP 请求从 `en0` 发送并返回 206。
- 4 个 FTP 控制端点均从 `en0` 建连，匿名访问返回 530。
- 用户已在 Chrome 登录；下载中心能看到 4 个 FTP 主机，目录能看到 A/B 两个目标数据包。

## 尚未验证

- FTP 认证方式或是否另设下载凭据；
- 登录后远端目录和全量历史跨度；
- 被动数据连接是否也走 `en0`；
- `SIZE`、`MDTM`、`REST`、发布方 checksum；
- 生产 A/B 文件数量、总大小、最早/最晚日期；
- 下载中心的“1周”与官方开放目录“每周两次”差异如何体现在实际发布日期。

## 只读枚举输出要求

下一任务必须生成不含任何凭据的远端清单，至少包括：

```text
server
data_no
remote_directory
filename
size_bytes
modified_time
publisher_checksum_type
publisher_checksum
release_date
baseline_or_delta
```

只有确认存在覆盖目标历史的 baseline/backfile 后，才能冻结生产 source contract。只有增量目录时，任务应返回 `BLOCKED_FOR_HISTORICAL_BASELINE`，不能用增量拼接冒充全历史。

## 凭据交接

不从 Chrome 读取 Cookie、local storage、密码或页面隐藏值。若 FTP 需要用户凭据，用户应通过 macOS Keychain 的 `codex-secret set` 交互输入；终端和项目只登记 alias，不登记真实值。真正执行 `codex-secret exec` 前，必须再次由用户批准 alias 和精确的可信子命令，并保证命令不使用 `-v`、trace、环境打印或可能回显凭据的配置输出。

## 实际数据连接门

对最终选定的一个小型生产文件或 1 字节范围/REST 预检，必须同时记录：

- FTP control local/remote IP；
- passive data local/remote IP；
- 两个远端 IP 的 `route -n get` 均显示 `interface: en0`；
- 传输字节数符合预期；
- 没有 `198.18.0.0/15` 或 `utun*`；
- 预检日志不含 URL 用户信息、密码、Cookie 或令牌。

控制通道通过而数据通道未经验证时，状态只能是 `PASS_FOR_ROUTE_AND_AUTH_HANDOFF`，不能启动生产下载。
