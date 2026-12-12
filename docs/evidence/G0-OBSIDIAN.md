# G0 续验：Obsidian 安装与 Claude Code 认证边界

日期：2026-11-29，Asia/Shanghai。用户已明确允许安装 Obsidian；用户说明没有 Claude 账号，并询问仅安装 Claude Code 是否可以。未将该问句视为 Claude Code 安装授权。

## Obsidian 安装结果：Pass（仅安装）

- 官方下载页：<https://obsidian.md/download>，指向 obsidianmd/obsidian-releases 的 1.15.1 Windows 安装包。
- 下载：339,406,872 bytes，约 84.098 秒；SHA-256 `218c7d30acc065355ce94719dd996d5e2a2347cde3811ea5dc29380583f02b58`。
- 安装包 Authenticode 有效，签名主体 Dynalist Inc；安装后 Obsidian.exe 签名也有效。
- 安装命令：官方安装包 `/S /D=D:\CodeX\knowledge-capability-engine\runtime\g0\obsidian\app`；安装进程退出码 0。
- 实际可执行文件：`runtime/g0/obsidian/app/Obsidian.exe`，FileVersion 1.15.1、ProductVersion 1.15.1.0。
- 证据：[下载及签名](Obsidian-download.json)、[安装后版本与签名](Obsidian-installed.json)。

使用项目测试目录，没有改动任何既有 Vault 或模型配置；标准安装器可能创建常规卸载登记/快捷方式，不把路径隔离描述成 OS 沙箱。尚未启动应用、注册测试 Vault 或执行 UI 编辑；V02/A02 真实编辑闭环仍未通过。

恢复记录：GitHub releases API 返回 403 rate limit，改用官网明确指向的官方发行物 URL 下载；网页工具不支持获取该二进制。首次 PowerShell 模块自动加载失败，显式导入 Windows 自带 Microsoft.PowerShell.Security 后完成签名校验。没有绕过签名或安全提示。

## Claude Code：可安装不等于可运行模型

[官方认证文档](https://code.claude.com/docs/en/authentication)说明可使用 Claude 账号、Anthropic Console/API Key 或受支持云平台认证。不一定需要 Claude 网页订阅账号，但真实模型交互需要有效访问凭证和相应计费/组织权限。单独安装只适合版本、help、配置等有限检查，不能认证跨 Harness 模型读写或 A12 Token/质量效果。

本轮未安装 Claude Code，也没有申请账户、购买订阅或配置第三方网关。随后用户明确要求将 Claude Code 模型交互留到系统开发完成后，在另一台电脑完善测试；按 ADR-019 将其模型验收后置，本机不安装。其余 G0 通过后可以开发，Claude 认证缺口不单独阻塞；最终兼容声明仍需补齐真实证据，安全与质量标准不降低。

下一步：在独立应用配置中启动 Obsidian，打开合成 Vault，真实编辑正文/YAML/关系，由 BM 重索引并读回，再接 Git 双目录。需要模型侧测试时，先明确现有可用认证路径，不以模拟调用代替真实验收。

此文件补充 [初轮 G0 报告](G0-REPORT.md)，保留其原始证据及 AWR 文件哈希绑定，不把历史报告中的“未发现安装”改写成已测试。
