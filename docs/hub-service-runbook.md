# BrainHub 中枢常驻方案（Windows 任务计划程序）

> 状态：落地版 v0（2026-12-08）
> 触发：大哥令「出常驻方案」——上一轮中枢以会话后台任务方式启动，会话结束即失效
> 目标：中枢脱离 WorkBuddy 会话，开机/登录自启，崩溃自动拉起，日志可审计

## 1. 架构

```
Windows 任务计划程序（BrainHub Hub）
  ├─ 触发器 A：用户登录时（AtLogOn，当前用户 danielyx\贤）
  └─ 触发器 B：每 1 分钟重复（无限期，3650 天上限）
        ↓ MultipleInstances=IgnoreNew（同实例不重入）
     pythonw.exe scripts/hub_service.py
        ├─ 固定 BRAINHUB_DB = ~/.brainhub/hub.db（不继承 shell 临时库）
        ├─ stdout/stderr → ~/.brainhub/logs/hub-service.log（2 MiB 轮转）
        ├─ 单实例检测：127.0.0.1:8765 已监听 → 静默 no-op（exit 0）
        └─ uvicorn hub.app:app --host 127.0.0.1 --port 8765 --workers 1
```

**自愈原理**：任务每分钟触发一次；进程活着时 IgnoreNew 跳过；进程崩溃退出后，下一次触发（≤60s）重新拉起。任务本身另配 `RestartCount=3`（非零退出码时任务计划自身重试）。

**为什么不用 Windows 服务（NSSM/WinSW）**：需引入第三方二进制，且本中枢只服务本机 loopback、随用户登录会话运行即可；任务计划为系统自带、零依赖、可审计。若日后需要「未登录也运行」，再升级为服务（见 §5）。

## 2. 安装 / 卸载

```powershell
# 安装（管理员非必需，当前用户权限即可）
powershell -NoProfile -ExecutionPolicy Bypass -File C:\Users\贤\WorkBuddy\agent-super-brain\scripts\install-hub-service.ps1

# 卸载
powershell -NoProfile -ExecutionPolicy Bypass -File C:\Users\贤\WorkBuddy\agent-super-brain\scripts\uninstall-hub-service.ps1
```

安装脚本为纯 ASCII（规避 PowerShell 5.1 对 BOM-less UTF-8 的 ANSI 误读）；路径用 `$env:USERPROFILE` 拼接（避开中文用户名硬编码），解释器用 `pythonw.exe`（无控制台窗口）。

## 3. 验收命令

```powershell
# 任务状态与上次结果
Get-ScheduledTask -TaskName 'BrainHub Hub' | Select TaskName, State
Get-ScheduledTaskInfo -TaskName 'BrainHub Hub' | Select LastRunTime, LastTaskResult, NextRunTime

# 端口监听
Get-NetTCPConnection -LocalPort 8765 -State Listen | Select LocalAddress, LocalPort, OwningProcess

# 端到端鉴权（用 mcp.json 中的 key）
python -c "import json,urllib.request; e=json.load(open(r'C:\Users\贤\.workbuddy\mcp.json',encoding='utf-8'))['mcpServers']['brainhub']['env']; r=urllib.request.Request(e['BRAINHUB_URL']+'/v0/messages',headers={'X-Agent-ID':e['BRAINHUB_AGENT_ID'],'X-Agent-Key':e['BRAINHUB_AGENT_KEY']}); print(urllib.request.urlopen(r,timeout=5).status)"

# 日志
Get-Content C:\Users\贤\.brainhub\logs\hub-service.log -Tail 20
```

判据：任务 State=Ready、LastTaskResult=0、8765 有监听、鉴权请求返回 200、日志有 `starting uvicorn` 且无 `startup failed`。

## 4. 运维要点

- **DB 持久**：固定 `~/.brainhub/hub.db`，key 只存 hash + prefix，明文仅在 owner grant 时一次性回显，不进 Git。
- **切换旧实例**：安装前须停掉会话后台起的 uvicorn（否则新任务每分钟 no-op，旧进程随会话终止后才有新实例接管，最长 60s 空窗）。
- **MCP 连接器**：中枢在线是工具调用的前提；`brainhub` 在连接器页出现仍需重载/重启 WorkBuddy 后点「信任」（UI 人工动作）。
- **日志轮转**：超过 2 MiB 转 `hub-service.log.1`，只保留一代。

## 5. 备选与边界

- 任务计划 `AtLogOn` 依赖用户登录会话：**注销后中枢停止**，登录即恢复。若需「未登录也运行」，改用 `NSSM`/`WinSW` 注册为 SYSTEM 服务（需引入外部二进制，本方案不采用）。
- 自愈延迟上限 60 秒；若需秒级，可把重复间隔降到 15 秒（代价是任务计划扫描频率上升）。
- 零成本、无外部依赖：不使用邮件/webhook/OS cron（跨平台差异大）。
