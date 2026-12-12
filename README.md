# 梯子分流助手

在 Windows 上同时使用多个 AI Agent 时，可以把它们的快捷方式拖到不同的网络出口。工具会把选择写入本机代理客户端，并显示加载结果。

**[下载 Windows x64 单文件版](https://github.com/Victoria-learn/tizi-fenliu-zhushou/releases/latest/download/AppRouter-Windows-x64.exe)** · [查看更新说明](https://github.com/Victoria-learn/tizi-fenliu-zhushou/releases/latest)

![星系视图示例，拖动应用图标可在直连、走代理和仅 TUN 代理之间切换](./preview.png)

图中使用示例策略组。升级时退出旧版助手，替换程序即可，已有分流规则保存在本机。

## 为什么用它

例如，让 Claude Code 写代码、DeepSeek Harness 跑测试、WorkBuddy 同步国内文档。它们在同一个任务里协作，各自连接的服务却不同。如果为了其中一个 Agent 来回切换整机代理，其他 Agent 的下一次请求也可能换出口，工作中很难判断究竟是哪一环断了。

可以给 Claude Code 选一个能访问其服务的代理策略组，让 WorkBuddy 直连，DeepSeek Harness 和浏览器继续使用原有规则。这个组合只是示例，具体出口取决于你使用的服务和网络。

## 开始使用

1. 在 Windows x64 电脑上下载并运行 [应用分流台.exe](./应用分流台.exe)。单文件版已包含运行环境。
2. 启动自己的代理客户端，选择**规则模式**。在助手左上角核对客户端名称。便携版若未被识别，点击客户端旁的文件夹图标，指定数据目录。
3. 在右上角选好代理策略组，把一个或多个快捷方式（`.lnk`）或程序（`.exe`）拖到目标星系。也可以点击星系中心或「添加应用」选文件。

| 星系 | 新连接的出口 |
| --- | --- |
| 蓝色 · 直连 | 客户端接管后使用本机网络出口 |
| 金色 · 走代理 | 客户端接管后使用所选策略组 |
| 紫色 · 仅 TUN 代理 | 虚拟网卡接管的连接使用所选策略组，其他进入客户端的连接直连 |

仅 TUN 代理需要先在客户端打开虚拟网卡。只开系统代理时，应用需要使用该代理端口才能参与分流。多个 Agent 如果共用同一个联网进程，按进程设置的规则也会共用；对于通过终端启动的 CLI，优先拖入实际联网的可执行文件。

## 已适配的客户端

| Windows 客户端 | 使用要点 |
| --- | --- |
| Sparkle | 通过本机控制管道加载规则 |
| Clash Verge Rev | 读取当前订阅并写入其规则文件 |
| Clash Verge 1.3.8 | 选择 Clash.Meta 内核。商店应用更新安装位置后，可重新拖入快捷方式 |
| FlClash | 开启本机外部控制器可立即加载。控制器关闭时，工具会保存规则，重启 FlClash 后加载 |

已使用 Clash Verge Rev 2.5.10、Clash Verge 1.3.8 和 FlClash 0.9.5 发布包中的内核验证连接分流。程序在接收者的电脑上读取其策略组，每个人使用自己的订阅。

## 更改与恢复

把应用图标拖到另一个星系即可切换出口。点击图标可从菜单选择出口或「恢复原规则」。切到「列表」，按住 Ctrl 或 Shift 多选，就能批量修改或恢复。图标旁的数字表示该出口的应用总数，轨道上的「+N」可以打开这个出口的完整列表。

在星系间的空白处拖动可旋转视角。左上角的暂停键可让应用停在原位，准星键可重置视角。星系通过 OpenGL 3.3 实时渲染，显卡环境不支持时自动使用预渲染星系，仍可拖动应用分流。

规则对新连接生效。如果 Agent 正在复用长连接，可以让它重连，再在代理客户端的连接列表里查看进程和出口。

### Sparkle 的兼容直连

如果打开 TUN 后，某个应用已选「直连」却仍然发不出图片，可以点击应用图标，选择「兼容直连 · IPv4」。图标会显示 `v4`。这个选项让该应用通过 IPv4 直连，并快速拒绝公网 IPv6 连接，适合本机 IPv6 不通且应用可以回退到 IPv4 的情况。

普通直连仍经过 TUN 处理。如果本机已为该应用配置了需要绕过 TUN 的服务器地址，启用兼容直连时会一并加载，菜单会显示数量。**所有应用连接这些目标地址时都会绕过 TUN**。程序不预置微信服务器地址，也不会自动发现服务器变更。切回「直连」可停用这些例外，选「恢复原规则」会同时删除该应用保存的设置。

## 从源码构建

在 Windows 上安装 Python 3.12 x64，在项目目录用 PowerShell 7 执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
.\build.ps1 -Python .\.venv\Scripts\python.exe
```

构建结果为项目目录中的 `应用分流台.exe`。

<details>
<summary>查看初版界面</summary>

<img width="1492" height="1012" alt="image" src="https://github.com/user-attachments/assets/2302db30-4ca4-48dd-ba50-884e642f26fa" />

</details>
