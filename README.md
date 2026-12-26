# Astra S9 / Antminer S9 控制板（Zynq XC7Z010）开发参考

> 把一块二手的 Antminer S9 控制板（丝印 `AntMiner_ControlBoard_XC7Z010_V1.3`）改成能用的 Linux 开发板，
> 全程 **没有 USB-TTL 串口线、没有显示器**，只能靠网口 + 拔卡读 FAT 分区做"盲观测"。
> 这份仓库是那次调试的完整记录：启动链怎么断的、每个接口能干什么、以及踩过的坑为什么是坑。

English: A field-tested reference for repurposing an Antminer S9 control board (Xilinx Zynq-7000 XC7Z010)
as a Linux dev board without serial console or monitor. Boot chain, pinout map, pitfalls and the theory behind them.

---

## 1. 硬件与最终状态

| 项 | 值 |
|---|---|
| 板卡 | Antminer S9 控制板，V1.3 实物 / V1.01 图纸 |
| SoC | Xilinx Zynq-7000 **XC7Z010**（2×Cortex-A9 @667MHz + 28K 逻辑单元） |
| 内存 / 存储 | 512 MB DDR3、256 MB NAND、microSD、千兆网（RGMII）；**板上无 HDMI 座**（TMDS 经 J6/J7 自接线束，见 docs/02 §0、§8.3） |
| 启动介质 | TF 卡（跳线 `JP1–JP4 = 0/1/0/1`） |
| 系统 | Ubuntu 20.04 armhf（厂商镜像），内核 `4.0.0-xilinx` |
| 访问方式 | 静态 IP `10.4.2.50/24`（PC 侧 `10.4.2.2`），SSH |
| 磁盘 | rootfs 已扩容到当前 TF 卡全卡（冻结记录：32 GB 卡约 29 GB，详见 `docs/01`；其他容量卡以实测为准） |

**一句话结论**：这颗芯片里 PS（ARM 硬核 + 硬外设）和 PL（FPGA fabric）是两个世界。
串口、SD、网口、GPIO、按键、LED 在 PS 侧，Linux 起来就能用；
J1–J9 算力板接口、风扇 PWM、四颗 PL 灯在 PL 侧，**不写 bitstream 就只是悬空的铜**。

---

## 2. 这套资料能帮你省掉哪些时间

![接口标注图](docs/03-pinout-annotated.png)

*实物俯视标注图：左侧 8 个框是对外接口（引线落到元件边缘），右侧用括号覆盖成列接口（J9–J1 / 风扇），主芯片功能直接写在封装上。*

1. **启动链每一环的失败特征**：卡死在 BootROM / FSBL / 内核 / init 分别是什么现象（无串口时只能这样判断）。
2. **没有串口怎么定位**：把日志写到 FAT 分区、上电后拔卡在 PC 上读；用 `/proc` 做只读体检。
3. **接口标注图**：在一张实物俯视照片上标出全部对外接口与器件，附每个口"能干什么 / 需要什么前置条件"。
4. **14 个坑的现象 → 根因 → 原理 → 后果**四列对照，其中三个坑各花掉半天以上：
   - init 换成 systemd 的符号链接 → 系统再也起不来（必须先设网络再 exec）
   - 自编译内核缺 RTC/TRNG → `crng_init` 到不了 2 → `getrandom()` 阻塞 → sshd 卡在 KEX
   - microSD 虚标容量 → 写到后面全是坏块，报错却像文件系统损坏

---

## 3. 目录

```
docs/
  01-ubuntu-install-pitfalls-and-knowledge-map.md   装系统复盘 + 知识地图（原理为主，10 节）
  02-pinout-and-dev-guide.md                        接口标注与开发指导（§0–§15 共 16 节，含附录 A–D）
  03-pinout-annotated.png                           实物标注图（左侧对外接口 / 右侧成列接口 / 芯片功能）
scripts/
  board/    main.sh  main_v26.sh  init_v7.sh  grow_rootfs.sh       # 放到板子上的东西
  pc/       time_server.py  dhcp_serve.py  http_proxy.py           # PC 侧辅助服务（都不自启）
            ssh_run.py  ssh_probe.py                              # 批量执行/体检
            read_fat.ps1  assign_letter.ps1  eject_card.ps1  flash_and_verify.ps1
  tools/    annotate_figure.py                                     # 标注图坐标参考/渲染脚本（需自备 board-photo.jpg，见 §7）
```

`docs/01` 讲"为什么"，`docs/02` 讲"接什么、怎么接"，两者不重复。

---

## 4. 最短上手路径

1. **跳线**：`JP1–JP4 = 0 / 1 / 0 / 1`（1-2 短接=1，2-3 短接=0）。这是 TF 卡启动位型，其余位型见 `docs/02` §3.2 真值表。
2. **写卡**：`dd` 或 balenaEtcher 写厂商镜像（`BOOT.bin + uImage + devicetree.dtb + rootfs`）。
3. **上电**：PC 网口设 `10.4.2.2/24`，网线直连板子；`ssh root@10.4.2.50`（厂商镜像自带默认账号与出厂口令，仅适用于实验室直连，**联网前必须改口令**；`scripts/pc/ssh_probe.py`、`ssh_run.py` 已不再内置口令，改用 `BOARD_USER` / `BOARD_PASS` 环境变量）。
4. **扩容**：把 `scripts/board/grow_rootfs.sh` 传上去 `bash grow_rootfs.sh`，自动备份分区表 → 扩 p2 → `resize2fs`（在线扩容，不用重启）。
5. **要串口的话**：接 `J12`（3 针：**pin1=RXD、pin2=GND、pin3=TXD**，经 U7 转成 3.3V TTL，115200 8N1）；USB-TTL 的 TX 接 pin1、RX 接 pin3、GND 接 pin2，VCC 不接。厂商两份 DTB 的 `serial0` 都指向 `serial@e0001000` → `ttyPS0`，节点前缀与其余 alias 条目有差异（BOOT 版为 `/amba/serial@e0001000` 且 serial0/1/2 齐全，Debian_Ubuntu 版为 `/axi/serial@e0001000` 仅 serial0；详见 `docs/02` §4.4；UART1=MIO48/49=J12），故 **J12 就是 `ttyPS0`**；BOOT 版 DTB 的 `console=ttyPS0,115200` 本就指向它（Debian_Ubuntu 版由 `stdout-path="serial0:115200n8"` 指定，详见 `docs/02` §4.4），**接对线即见日志**，无需改设备树；上板核对命令见 `docs/02` §4.4。

---

## 5. 脱敏说明

本仓库从个人调试记录整理而来，已做以下处理：

- 脚本中的本机路径一律改为运行时变量（PowerShell 用 `$env:USERPROFILE` / `$PSScriptRoot`，Python 用 `Path.home()` / `__file__`），仓库中不保留任何 `C:\Users\<用户名>` 字面量，也不含个人目录与即时通讯临时路径
- 真实网卡 MAC 已从**全部提交历史**（含旧提交的任意 blob）中清除，统一替换为 `02:00:00:00:00:01` 等保留地址；当前工作树中 `dhcp_serve.py` 的忽略 MAC 列表默认留空，改由 `DHCP_LOCAL_MACS` 环境变量或未跟踪的 `dhcp_local_macs.txt` 读取
- `ssh_run.py` / `ssh_probe.py` 不再内置任何厂商出厂口令，统一读 `BOARD_USER` / `BOARD_PASS`（或 `BOARD_USERS`）环境变量；未设置且非交互终端时打印用法并退出
- 标注图 PNG 由脚本基于作者自备实物照片渲染，不含照片 EXIF；底图 `board-photo.jpg` 未随仓库分发（见 §7）

**保留**：`10.4.2.0/24` 直连网段（RFC1918 私有地址，仅板子与 PC 点对点，与你现有网络不冲突；如冲突改 `main.sh` 与 PC 网口即可）。厂商镜像自带的默认账号与出厂口令属于公开镜像的出厂默认值、不是个人凭据，本仓库不转写具体口令值，仅提示**联网前必须修改**；仓库脚本不保存任何口令。

---

## 6. 不包含什么

- 厂商原理图 PDF、`BOOT.bin` / `uImage` / bitstream 等二进制、Vivado 工程：版权归各自所有者，本仓库**不再分发**。
- 板卡资料与示例工程请走上游开源仓库：<https://github.com/astranome/Astra_S9_FPGA>
- 标注图所用实物照片为作者自拍，未随脚本分发；`docs/03-pinout-annotated.png` 是该照片的标注成品，按本仓库 §8 的 CC BY 4.0 声明使用。

## 7. 仍未闭环的待核项

图纸是 V1.01、实物是 V1.3。多数针脚/灯号/串口结论已对照原理图页与厂商 DTB 闭环（详见 `docs/02` §14 附录 C），仍需上板万用表/实测确认的主要是：

- bank34/35 的 VCCO 实际电平（`AstraS9.xdc` 写 `LVCMOS25` 而 p6 原理图接 V3P3，动 PL 前必须实测）；
- DDR 丝印 2×`MT41K256M16`（理论 1 GB）与软件/DTB 的 512MB（`mem=500M`）差异，以颗粒丝印和 `dmesg | grep Memory` 为准；
- 风扇 FAN2–FAN6 针序虽已由 p14 给出（1=GND / 2=V12 / 3=TACH / 4=PWM），上板前仍建议万用表复核。

已闭环的旧疑问：J1–J9 为 2×9（18 针，含 A0/A1/A2 地址 strap 与 NC），I2C 为两组共享总线；J10 图纸与实物均为 2×7；J14 是 3×2 的 12V 电源座（J15/J16 为 4pin）；J12 即 `ttyPS0`；电源灯是 D15（绿色 LED + R158 220Ω，V3P3 供电），D16 是 SMBJ15(C)A 双向 TVS。

**标注图可复现性**：`scripts/tools/annotate_figure.py` 是坐标参考与渲染脚本，但它依赖的同角度底图 `scripts/tools/board-photo.jpg` 为作者实物照片、未随仓库分发（`.gitignore` 已忽略），因此**标注图不能由脚本独立重渲染**；如需重渲染，请自备一张同角度板卡俯视照片命名为 `board-photo.jpg` 放在 `scripts/tools/` 下（或用命令行参数指定路径）。脚本会按候选列表探测中文字体，缺失底图或字体时给出明确报错。

---

## 8. 许可与免责

- 代码（`scripts/`）：MIT
- 文档与标注图（`docs/`）：CC BY 4.0，转载注明出处即可
- 改板有风险：写卡、跳线、12 V 供电都可能让板子变砖。按本文操作视为自行承担后果。
