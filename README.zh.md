<p align="center">
  <a href="README.md">English</a> ·
  <a href="README.tr.md">Türkçe</a> ·
  <a href="README.es.md">Español</a> ·
  <a href="README.pt.md">Português</a> ·
  <a href="README.de.md">Deutsch</a> ·
  <a href="README.fr.md">Français</a> ·
  <a href="README.hu.md">Magyar</a> ·
  <a href="README.pl.md">Polski</a> ·
  <a href="README.ru.md">Русский</a> ·
  <a href="README.ar.md">العربية</a> ·
  <b>中文</b> ·
  <a href="README.ja.md">日本語</a>
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/icon/clipshift.png">
    <img src="assets/icon/clipshift-light.png" width="96" height="96" alt="ClipShift 标志">
  </picture>
</p>

<h1 align="center">ClipShift</h1>

<p align="center"><b>拖入一段视频，得到可直接发布的 Shorts。免费、在你自己的电脑上运行、无需订阅。</b></p>

<p align="center">
  <a href="https://github.com/alexmijack/clipshift/releases/latest"><img src="https://img.shields.io/badge/%E7%89%88%E6%9C%AC-1.2.125-0E1A33" alt="版本 1.2.125"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/%E8%AE%B8%E5%8F%AF%E8%AF%81-MIT-0E1A33" alt="MIT 许可证"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011-0E1A33" alt="Windows 10 和 11">
  <img src="https://img.shields.io/badge/%E8%AF%AD%E8%A8%80-12-D9B56A" alt="12 种语言">
</p>

<p align="center">
  <a href="https://github.com/alexmijack/clipshift/releases/download/v1.2.125/ClipShift-Setup-1.2.125.exe"><img src="https://img.shields.io/badge/%E4%B8%8B%E8%BD%BD%20Windows%20%E7%89%88-%E5%85%8D%E8%B4%B9-1F6FE5?style=for-the-badge&logo=windows&logoColor=white" alt="下载 Windows 版" height="44"></a>
</p>
<p align="center"><sub>Windows 10 / 11，64 位 · 约 390 MB · <a href="#安装">macOS 及其他安装方式</a> · <a href="https://github.com/alexmijack/clipshift/releases/latest">全部下载</a></sub></p>

<p align="center">
  <img src="docs/readme/demo.gif" width="860" alt="把视频拖入 ClipShift，片段随即出现，最好的已勾选，点“分享”即可发出">
</p>

## 使用方法

1. **拖入**一个视频文件，或粘贴 Kick、Twitch 或 YouTube 链接。
2. **片段出现。** ClipShift 找出最精彩的时刻，剪成带字幕的 9:16 片段，给脏话加上哔声并写好标题。最好的片段已经勾选。
3. **分享。** 取消勾选不想要的片段，然后点“分享”。YouTube 会自动上传；TikTok 和 Instagram 会打开已替你填好的上传页面。

## 功能

### 免费、本地运行
无需账号、无需订阅、没有水印、不限片段数量。语音识别、写标题的 AI 和视频剪辑都在你自己的电脑上运行。你的视频始终留在那里。

### 分享：YouTube 一键上传，TikTok 和 Instagram 自动填好
YouTube：一键发布。TikTok、Instagram、Facebook：视频、封面和文案都已备好，最后一步由你完成。如果连接你自己的免费 Zernio 账号，Instagram 和 TikTok 也会自动发布。Zernio 是另一家公司的服务，可用可不用：前两个账号免费，视频会经过它的服务器。

### Kick、Twitch 和 YouTube 链接
粘贴一场过往直播的链接。ClipShift 会核对真实时长、跳过广告，并从中断的地方继续下载。对于仅限订阅者的视频，它可以使用你浏览器中的登录状态。聊天回放能帮助找到弹幕刷屏的时刻。

### 英雄联盟对局数据
在你玩游戏时，ClipShift 会根据游戏在你电脑上的自身数据，悄悄记下每一次击杀、多杀、团灭、小龙和大龙（不会发送到任何地方）。添加录像后，片段会从真实事件开始，标题也能写出你的英雄名字。Delta Force 和英雄联盟还会从画面中识别，另有 13 款游戏（Valorant、CS2、Fortnite、Apex Legends 等）处于测试阶段。其他任何游戏都能通过你的声音、游戏声音和聊天来识别精彩时刻。

### 快速挑选
逐个全屏浏览片段，播放效果与分享出去的完全一样。向右滑选中，向左滑跳过，向上滑查看标题建议。随时一键撤销。

<p align="center"><img src="docs/readme/quick-pick.webp" width="760" alt="快速挑选：一个全屏片段，带有选中和跳过按钮"></p>

### 对局时间轴和自己的片段
完整视频下方的时间条会显示你的击杀、死亡、目标，你大笑或喊叫的时刻，以及你自己的标记。指向某个时刻，点击“从这里剪辑”，ClipShift 会选好合适的开头和结尾。你也可以自己设置开头和结尾。

<p align="center"><img src="docs/readme/timeline.webp" width="760" alt="视频下方的对局时间轴，显示击杀、目标和说话高峰"></p>

### 自动剪好的 YouTube 长视频
除了片段，ClipShift 还会把整段录像变成 10 到 14 分钟的视频。它会去掉安静的部分、阵亡后的等待和比赛之外的内容，保留你的声音、笑声和大战。章节、标题、简介和封面也都准备好了。分享之前，任何剪掉的部分都可以放回来。

### “为什么是这个分数？”
点一下片段的分数，就能看到它由哪些部分组成：时刻本身、前 3 秒、观众会不会继续看等等。一句话说明哪里强、哪里弱。如果更短或更长的剪法确实能得更高分，你会看到一键修改的建议。

<p align="center"><img src="docs/readme/score.webp" width="520" alt="分数面板，列出分数的各个部分和一句话总结"></p>

### 脏话哔声，预览即成品
12 种语言的脏话都会被哔掉，每个完成的片段都会再听一遍。如果某个片段里仍能听到脏话，它会被暂缓，直到你亲自听过。实时预览与成品视频使用相同的版式、字幕和哔声：所见即所发。

### 符合你频道风格的自然标题
简短的标题，说清楚发生了什么，不做标题党。每种语言和平台都有自己的风格，你自己频道的风格优先。“换标题”会给你三个新想法，而你自己写的标题永远不会被改动。

### 说“clip it”
可选功能：在对局中说“clip it”（或你自己的口令），这个时刻就会被标记成片段。只会收听你选择的麦克风，不保存任何声音。Ctrl+Alt+C 快捷键同样可用。

### 12 种语言
应用界面、语音识别、字幕、标题和脏话列表支持 English、Türkçe、Español、Português (Brasil)、Deutsch、Français、Magyar、Polski、Русский、العربية、中文 和 日本語。

### 应用内更新
有新版本时，一条小提示栏会让你选择“更新”或“稍后”。更新会等你的片段、上传和下载全部完成，校验文件，并且绝不会退回旧版本。你的项目和设置都会保留。

<details>
<summary><b>更多功能</b></summary>

- 独立的应用窗口，以及托盘图标：关闭窗口后仍会继续记录对局。
- 直播结束后自动出片：来自你的 OBS 录像文件夹，或你在 Kick、Twitch、YouTube 的频道。
- 通过你自己的免费 Telegram 机器人在手机上审核片段。
- 精彩时刻的慢动作回放，可按片段单独开启。
- 照片幻灯片：把 1 到 30 张照片做成竖屏视频。
- 磁盘空间卡片：显示什么占用了空间，只有经你同意才会释放。
- 深色和浅色主题；你玩游戏时自动暂停，把显卡留给游戏。

</details>

## 安装

### Windows 10 / 11

1. 用上面的按钮下载 **ClipShift-Setup-1.2.125.exe**（约 390 MB）。
2. 打开它，点击 **下一步**，然后点击 **安装**。不需要管理员权限。
3. ClipShift 会在自己的窗口中打开。它会询问你的语言、检查你的电脑，并一次性下载适合这台电脑的 AI 组件。之后可以离线使用。

**看到“Windows 已保护你的电脑”？** ClipShift 目前还没有使用付费的代码签名证书签名，所以 Microsoft SmartScreen 可能会对新下载的文件发出警告。点击 **更多信息**，然后点击 **仍要运行**。如需校验文件，在 PowerShell 中运行 `Get-FileHash ClipShift-Setup-1.2.125.exe`，并与[发布页面](https://github.com/alexmijack/clipshift/releases/latest)上的 `.sha256` 文件对比。

<p align="center"><img src="docs/screenshots/smartscreen.png" width="560" alt="SmartScreen：点击“更多信息”，然后点击“仍要运行”"></p>

### macOS

1. 从[最新版本](https://github.com/alexmijack/clipshift/releases/latest)下载 **`install.sh`**。同一个文件也能在 Linux 上安装 ClipShift。
2. 打开 **终端**，运行 `bash ~/Downloads/install.sh`。它会列出要安装的内容（例如 Homebrew、Python、FFmpeg、Ollama 和 AI 模型），并在开始前征求你的同意。
3. 从“应用程序”中打开 **ClipShift**。

需要 macOS 13 或更高版本（Apple Silicon 或 Intel）。Mac 版的测试少于 Windows 版。

### Linux

1. 从[最新版本](https://github.com/alexmijack/clipshift/releases/latest)下载 **`install.sh`**。
2. 打开终端，运行 `bash ~/Downloads/install.sh`。它会列出要安装的内容（Python、FFmpeg、Git、Deno、Ollama 和 AI 模型，通过 apt、dnf、pacman、zypper 或 apk 安装；可能会询问你的密码），并在开始前征求你的同意。
3. 从应用菜单或桌面快捷方式打开 **ClipShift**。

Ubuntu 24.04+、Debian 12+、Fedora、Arch 和 openSUSE，64 位（x86_64 或 arm64）。安装程序会用你的发行版的软件包配置 Python 3.11–3.13 和完整的 FFmpeg。开发者也可以从源代码运行 ClipShift：请参阅 [Setting up](CONTRIBUTING.md#setting-up)（英文）。

Linux 版的测试少于 Windows 版。
### 系统要求

| | 最低配置 | 推荐配置 |
|---|---|---|
| 系统 | Windows 10（1809 或更新）或 11、macOS 13 或更新、Linux（64 位） | Windows 11 |
| 内存 | 8 GB 内存 | 16 GB 内存 |
| 显卡 | 不需要：也能在处理器上运行，只是更慢 | 6 GB 或以上显存的 NVIDIA GeForce RTX |
| 硬盘 | 应用约 3 GB，AI 模型 2–10 GB，另需存放视频的空间 | 有 50 GB 以上可用空间的 SSD |

ClipShift 每次启动都会检查你的硬件，并选择能运行的最快配置。在我们的测试笔记本（NVIDIA RTX 5070 Laptop GPU，8 GB）上，一段 42 分钟视频的第一个片段大约 6 分钟就完成了。

## 常见问题

**免费吗？**
是的。ClipShift 是开源软件（MIT）。没有订阅、点数、水印或片段数量限制。

**我的视频会被上传到哪里吗？**
不会。一切都在你的电脑上完成。只有当你把片段分享到你自己连接的平台时，它才会离开你的电脑。

**它会自动发布到 TikTok 和 Instagram 吗？**
YouTube：一键发布。TikTok、Instagram、Facebook：视频、封面和文案都已备好，最后一步由你完成。如果连接你自己的免费 Zernio 账号，Instagram 和 TikTok 也会自动发布。ClipShift 的 Google 应用仍在等待 Google 的验证，所以在你授权之前，Google 可能会显示一个警告页面。在应用处于 Google 测试模式期间，Google 最多只允许 100 人通过它连接。如果你无法连接，可以改用你自己的免费 Google 项目：设置 > YouTube > **高级：使用你自己的 Google 项目**。它有自己的限额。

**它认识哪些游戏？**
英雄联盟（带对局数据）和 Delta Force，会从游戏画面中识别。Valorant、CS2、Fortnite、Apex Legends、Overwatch、PUBG、Warzone、Marvel Rivals、Dota 2、Minecraft、EA FC、GTA V 和 ARC Raiders 处于测试阶段。其他任何游戏以及聊天类直播，都能通过你的声音、游戏声音和聊天来识别。

**支持哪些语言？**
12 种：英语、土耳其语、西班牙语、葡萄牙语（巴西）、德语、法语、匈牙利语、波兰语、俄语、阿拉伯语、中文和日语。标题可以使用与说话不同的语言。

**怎么更新？**
有新版本时应用会提醒你：点“更新”即可。你也可以在设置中自己检查。你的项目和设置都会保留。

## 隐私

你的视频、转写文本和片段都留在你的电脑上。没有 ClipShift 账号，没有跟踪，也没有广告。ClipShift 只在你要求时联网：下载视频、下载 AI 模型（一次）、更新，以及分享到你连接的账号。你的登录信息加密保存在你的电脑上。请阅读[隐私政策](https://clipshift.ru/zh/privacy.html)。

## 反馈

非常欢迎报告问题和提出想法：[报告问题或分享想法](https://github.com/alexmijack/clipshift/issues/new/choose)。不接受代码贡献（pull request），详见 [CONTRIBUTING.md](CONTRIBUTING.md)。安全问题：[SECURITY.md](SECURITY.md)。

## 许可证

ClipShift 采用 [MIT 许可证](LICENSE)。它基于 Whisper、Qwen、Ollama、FFmpeg 和 yt-dlp 等开源工具和 AI 模型：请查看[它们的许可证](docs/licenses.md)。

<sub>网站：[clipshift.ru](https://clipshift.ru/zh/) · 技术指南：[docs/how-it-works.md](docs/how-it-works.md)（英文）· 曾用名 ClipForge。</sub>
