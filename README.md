# 羁绊手帐 · FGO Bond Desk

**桌面版开发与维护　donkey**　·　[在 B 站观看教程与实战](https://www.bilibili.com/video/BV1ZCStznEpG/)　·　[使用说明](使用说明.txt)

在 Windows 上规划 FGO 国服的羁绊轮换。设好主力、礼装和局数，手帐会按每段方案调整编队，交给 BBC 选助战、战斗和连续出击。结算后进度会同步回规划器。只想算队伍也可以单独使用。

## 下载与上手

在本仓库的 **Releases** 里选择 `BondDesk-1.0.0-beta.18-win-x64.zip`，完整解压，再打开 `BondDesk/BondDesk.exe`。源码包与校验值随版本一起提供。

1. 选择本机的国服登录文件，或点「试用示例」。可关联 PaperMoon 根目录、`results` 或 `results/CN`，勾选「自动同步」。手帐只读取已有的登录结果，本身不抓包。
2. 找到要刷的关卡，设置局数与 AP 预算，锁定脚本需要的从者和礼装，留出助战位。想自动轮换时，把「按编队顺序分配局数」留空。填 `1,2` 表示总共三局。
3. 计算轮换，确认每段编成。使用 BBC 时，保存旧脚本，从托盘退出原版。在手帐设置中关联 MaaFgo，启动 BBC 助战版，在第一个标签页配置对应关卡的战斗、助战和补给。
4. 从关卡列表进入助战选择页，在手帐结果页点「一键启动周回」。检查形象、目标和补给后确认。建议第一次只试一局。

## 使用范围

- 已测试的环境为 Windows x64、MuMu 模拟器、国服 1280×720 横屏、MaaFgo MXU 的 BBC 3.90.20260817 x64。模拟器、游戏、BBC 和抓包工具需另行准备。关卡库可用于规划，特殊地图、强制 NPC 和分支关卡可能需要手动操作。
- 自动梦火默认关闭。开启后会实际消耗梦火和量子。苹果由 BBC 的补给设置管理。请先确认预算和游戏规则。遇到助战失效或识别异常，请先核实游戏画面和已结算局数。
- 请勿提交登录文件、账号目录、请求内容、个人路径、设备信息或未脱敏的截图。问题反馈请附版本、复现步骤及隐去敏感信息的错误提示。

## 本版更新

- 同步 [上游 1.14.5 和 1.14.6](https://github.com/Gulzar2000/fgo-bond-planner/compare/7be84bf59...69c6f3a70)。自动配装会去掉只对已满绊成员生效的礼装，仍能帮助其他成员的礼装和玩家手动锁定的礼装会保留。冠位额外两栏仍不占 COST。
- 每个关卡的最新结果、方案选项和标记阶段保存在本机。编成或账号改变时，旧结果可供查看，请重新计算后再启动。要继续上次任务，请点「上次周回」里的恢复按钮。清除计算结果不会删除已核实的结算记录。
- 「满绊后按计划继续」默认开启。仅手帐发起的 BBC 批次临时忽略提前满绊，批次结束后恢复设置。到达计划中的梦火节点仍按原有授权和预算处理，助战失效仍会暂停。请保存并完全退出旧 BBC（含托盘），从新版手帐设置重新启动 BBC 助战版。
- 遇到疑似漏记时，需在同一编队下核对战利品和连续出击画面，并在下一次胜利读到至少两列一致的 NEXT 变化才可补记一局。证据不足时保留待核实状态。旧存档不会被追溯修改。

## 回关核对

先定位唯一的「上次执行」，等菜单渐亮结束后再复核关卡。短暂的闪烁会自动重试。卡片仍有疑问时，玩家可以检查关卡名称、难度和消耗，确认后程序还会重新取图。标记不唯一、AP 明确不符或确认后卡片又变化时不会点击。

## 致谢与许可

桌面版由 **donkey** 基于 [Gulzar2000 的 FGO 羁绊规划器](https://github.com/Gulzar2000/fgo-bond-planner) 1.14.6 改编。感谢 [BBchannel / BBC](https://github.com/Meowcolm024/FGO-Automata)、[MaaFgo](https://github.com/xlxyvergil/MaaFgo)、PaperMoon、Chaldea、Atlas Academy 及所有贡献者。

程序代码使用 [AGPL-3.0-or-later](LICENSE)。请保留原作者和桌面版的署名与修改说明。游戏素材、数据及第三方组件的权利归各自权利人，详见 [NOTICE.txt](NOTICE.txt) 和 [notices](notices)。本项目为非官方玩家工具。

## 从源码运行

在 Windows x64 上安装带 Tcl/Tk 的 CPython 3.13。构建机使用 3.13.2。
在这个目录用命令提示符执行下列命令。安装依赖需要使用 Python 包源。

```bat
py -3.13 -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install -r requirements.txt
python -B -X utf8 -m unittest discover -s tests
python -B -X utf8 desktop.py --self-check
python -B -X utf8 desktop.py
```

## 构建

在同一环境运行 `build.cmd`，产物位于 `dist\BondDesk`。构建会重建同名输出目录。
脚本生成图标、构建无控制台的文件夹版程序、复制说明和许可并运行自检。
发布时只打包产物目录，以及单独的干净源码包。不要附带 .venv、build、个人设置、抓包、
日志、截图或开发期的存档。构建依赖版本变化时请相应更新 notices 内的第三方声明。

## 代码导览

默认只核对自有编队。前端的 ownOnly 在预检时绑定单次任务，不改变方案标识。仅核对
自有编队时，游戏内的助战标记和 BBC 的助战位置仍须一致，禁止修改助战位。

- `desktop.py` 和 `deskcfg.py` 负责启动、本机接口、会话与设置。只有本机窗口可以请求周回操作。
- `web/` 包含离线资料、页面、计算引擎和 `actions.js` 中的同步及执行面板。
- `local_data.py` 仅解析用户选择的本地目录，按字段白名单返回规划数据。
- `rotation_host.py`、`planbundle.py`、`planlib.py` 检查计划、任务范围和进度。
- `engine.py`、`bridge.py`、`watch.py` 协调 BBC 和结算。操作模拟器前必须由玩家确认。
- `bondscore.py` 从五列结算读出实际羁绊和 NEXT，只保存数值。未能读取的列回退到规划值，重新导入登录数据可校准。
- `questguard.py` 按本次方案核对回关卡片。它使用离线文字识别、玩家确认和内存中的图像特征。
- `device.py`、`runner.py`、`filters.py`、`vision.py`、`cevision.py`、`paladin.py`、
  `navigation.py`、`resultvision.py` 以及 NPY 和 NPZ 中的控件模板用于本机画面核验。
- `lantern.py` 通过 MaaFgo 自带的 Python 环境执行 `bond_ocr.py`。此可选功能还需其 OCR 模型、
  OpenCV、NumPy 与 ONNX Runtime。规划和基础桌面自检不依赖其安装。

`--self-check` 会加载资源、检查首页和本机接口的会话验证，成功时返回 0。不会连接模拟器、
进入战斗或操作 BBC。该自检无法证明特定版本游戏画面、脚本和所有关卡均可自动运行。

