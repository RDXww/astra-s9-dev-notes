# Astra S9（原 Antminer S9 控制板 / XC7Z010 V1.3）接口标注与开发指导

> 配套图：`docs/03-pinout-annotated.png`（仓库 `docs/` 目录；由 `scripts/tools/annotate_figure.py` 配合自备底图渲染，见 README §7）
> 依据：厂商上游仓库 <https://github.com/astranome/Astra_S9_FPGA> 中的 15 页原理图 `AntMiner_ControlBoard_XC7010_V1.01.pdf`、`AstraS9.xdc`（板级引脚约束）、`board_files/astra_S9_FPGA/1.0/board.xml` 与实物俯视照片。上述厂商版权材料本仓库不再分发，需要时到上游仓库获取。
> 凡标注 **〔待核〕** 的条目，是从原理图推断、但实物板是 V1.3 版（图纸是 V1.01），接线前请用万用表核实。

---

## 0. 一页速览：这块板能给你什么

| 你想做的事 | 用哪个口 | 需要什么条件 | 难度 |
|---|---|---|---|
| 看内核启动日志、进 shell（不靠网络） | **J12**（UART1，3 针） | 一个 3.3V USB-TTL 小板（CH340/CP2102/FT232 均可） | ★ |
| 断电也能救砖、单步调试 | **J10**（JTAG 2×7） | Xilinx Platform Cable / Digilent HS2 + Vivado | ★★ |
| 现有系统跑 Linux | **J11**（microSD）+ **J13**（网口） | 已经在跑，别动 | 已通 |
| 点灯、按键、响蜂鸣器 | 板载 D2/D5–D8/红绿灯/S1/S2/BZ1 | PS 侧可直接 sysfs 操作 | ★ |
| 接 I2C/SPI 传感器 | **J1–J9** 的 SCL/SDA、TXD/RXD | 这些脚在 **PL 侧**；厂商 bitstream 已驱动部分接口（见 §8.2），自由使用仍需 PL 逻辑 | ★★★ |
| 接风扇、做温控 | **FAN1–FAN6** | PWM/TACH 全在 **PL 侧**，不写 PL 只能全速 | ★★★ |
| 接显示器 | **板上无 HDMI 座**；厂商 PL 例程/bitstream 含 TMDS 显示通路，需按厂商做法用 J6/J7（TMDS）+ J9（DDC）自接线束接 7 寸屏 | 需自做线束，别覆盖原 bitstream | 需接线 |

**一句话结论**：这块板的"便宜"体现在——**PS 侧的东西（串口、SD、网口、GPIO、按键、LED）白送，PL 侧的扩展口（J1–J9、风扇、四灯条）要自己写 FPGA 逻辑才能自由使用**（厂商 bitstream 已占用其中一部分，见 §8.2，并非"除 EN 外全是死的"）。你是 CS 背景，前者可以当天上手，后者是你要补的那部分硬件课。

---

## 1. 骨架：Zynq 到底是什么

### 1.1 一颗芯片里的两个世界

XC7Z010 里塞了两套完全不同的东西：

| | PS（Processing System） | PL（Programmable Logic） |
|---|---|---|
| 本质 | 双核 **Cortex-A9** 硬核 + 一堆硬外设 | 可编程逻辑阵列（FPGA fabric） |
| 你熟悉的部分 | 跑 Linux、跑 C 程序、有 MMU/中断/内存 | 没有"程序"，只有**电路**；综合出来的是一张网表 |
| 资源（7010） | 2×A9 @667MHz、512KB L2（双核共享）、256KB OCM、DDR 控制器 | 约 28K 逻辑单元 / 17.6K LUT / 80 个 DSP / 2.1Mb BRAM |
| 谁在管它 | 内核驱动 | 你的 Verilog/VHDL + Vivado |
| 掉电后 | 什么都没了（从 SD/NAND 重新加载） | 什么都没了（bitstream 要重新加载） |

**关键认知**：PS 是"主机"，PL 是"插在主机上的一块可重编程的协处理器"。两者之间有几条专用的高速通道（AXI HP/GP 端口、中断、DMA），但**引脚是分开的**——这就是下面 MIO 和 EMIO 的区别。

### 1.2 MIO：54 根"一个脚当八个用"的引脚

PS 的外设（UART、SPI、I2C、SD、以太网、USB、CAN、GPIO…）数量远多于引脚数，所以 Zynq 用了 **MIO 复用**：

- 一共 **MIO[0] ~ MIO[53]**，共 54 根。
- 每根脚有一个寄存器 `MIO_PIN_xx`，里面有 4 个选择位 `L0_SEL / L1_SEL / L2_SEL / L3_SEL`，每个功能占一个"层"。**同一时刻只能有一层生效**，靠优先级仲裁。
- 还有 `IO_Type`（LVCMOS18/25/33）、`PULLUP`、`DisableRcvr`、`DriveStrength` 等字段。

这块板的实际分配以**原理图第 4 页（p4）为主**，`AstraS9.xdc` 仅作交叉核对（XDC 只约束 43 个 MIO，未覆盖 MIO28–33/39/46/50/52/53，也不含全部 PL 脚）：

| 功能 | MIO | 说明 |
|---|---|---|
| NAND Flash | MIO[0]–MIO[14] | cs/ale/we/re/cle/busy + DQ0–7 |
| 用户灯 D2 + EN1–EN9 | MIO[15]、MIO[28]–MIO[36] | D2 是板中央绿灯；MIO28–36 依次对应九路算力板使能 EN1–EN9（p4 球号 C16/C13/C15/E16/A14/D15/A12/F12/A11） |
| 千兆网 Enet0 | MIO[16]–MIO[27] | RGMII |
| 红灯 / 绿灯 | MIO[37] / MIO[38] | 经 MOS 管驱动 |
| 蜂鸣器 BZ1 | MIO[39] | 经 MMBT3904 驱动 |
| SD 卡 SD0 | MIO[40]–MIO[45] | clk/cmd/d0–d3 |
| SD 卡检测 / 写保护 | MIO[46] / MIO[50] | CD_SW / CD_WP |
| 按键 S1 / S2 | MIO[47] / MIO[51] | 都是普通 GPIO 输入 |
| 调试串口 UART1 | MIO[48] TX / MIO[49] RX | 引到 **J12** |
| MDIO / MDC（PHY 管理） | MIO[52] / MIO[53] | 原理图第 4 页 |
| SPI1（SS/SCLK/MISO/MOSI） | MIO[37]/[36]/[35]/[34] | ⚠ 与红灯、EN9/EN8/EN7 复用（MIO34/35/36 同时是 EN7/8/9，见 §8.1），别同时用 |

> **注意 MIO37 被复用两次**：`AstraS9.xdc` 里它既是 `LED_0`（红灯）又是 `SPI1_SS`。这是厂商设计留下的冲突——真要用 SPI1 时红灯会乱闪。

### 1.3 EMIO：MIO 不够用时，把 PS 外设"伸"到 PL 引脚上

如果某个 PS 外设的 MIO 位置被占了，可以让它走 **EMIO**：信号先接到 PL fabric 内部，再由 PL 的任意引脚引出。代价是**必须有一个 PL 设计在跑**。这就是为什么第 8 节"想用 J1–J9 就必须写 PL"。

### 1.4 三个电压域，接错就烧

| 域 | 电压 | 覆盖 | 实测位置 |
|---|---|---|---|
| MIO bank0 | **3.3V** | MIO0–15（NAND、D2） | 原理图第 3 页注 `BANK500: 3.3V` |
| MIO bank1 | **2.5V** | MIO16–53（网口、SD、UART1、SPI1） | 原理图第 3 页注 `BANK501: 2.5V` |
| PL bank34 / bank35 | **3.3V** | J1–J9 的信号、四灯条、风扇 | 原理图第 6 页，VCCO 接 `V3P3` |
| DDR | 1.5V | U3/U4 | `V1P5` |

⚠ **两个坑**：
1. `AstraS9.xdc` 1.1 把 bank34 的灯写成 `LVCMOS25`，而 V1.01 原理图 p6 明确 bank34/35 的 VCCO 接 **V3P3（3.3V）**（C43–C51、C34–C42 一排去耦电容），两处冲突。**动 PL 之前先用万用表量一下这排电容上的电压**，以 V1.3 实物实测为准统一 IOSTANDARD（实测 3.3V 就写 `LVCMOS33`）。写错标准不会立刻冒烟，但会导致电平判错甚至长期损伤 IO。
2. MIO bank1 是 **2.5V**，不是常见的 1.8V。给 J12 接 USB-TTL 时务必选 **3.3V 电平**的模块（板上有 LSF0102 做过电平转换，J12 侧实际是 3.3V）。

### 1.5 这块板的资源清单

| 项 | 型号 / 容量 | 位置 |
|---|---|---|
| SoC | XC7Z010-1CLG400（实物丝印 `AntMiner_ControlBoard_XC7Z010_V1.3`；图纸为 V1.01，版本差异见 §14（附录 C）） | U1 |
| DDR3 | 软件配置/DTB 为 512MB（32bit，XSA 选 MT41K128M16，board.xml 与 DTB 一致）；V1.01 图纸 BOM 为 2×MT41K256M16（理论 1GB），存在版本差异，以颗粒丝印和 `dmesg \| grep Memory` 实测为准 | U3 / U4 |
| NAND | 256MB（2Gbit），Micron MT29F2G08 系列；图纸丝印 **MT29F2G08AACWP**（随附手册型号 MT29F2G08ABAGAWP-ITG），8bit、3.3V | U5 |
| 以太网 | 千兆 PHY（丝印 B50612 系列）+ **G2405CG** 网络变压器（MEC 等厂商兼容料，**不是** Micron C2405CG） | U8 / T1 / J13 |
| 存储卡 | microSD，SD0 四线 | J11 |
| 时钟 | 33.330MHz 晶振 → PS_CLK | Y1 |
| 供电 | 12V 输入 → 多路 DCDC（TLV62130：3A×1、2A×1、1A×3，另加 TPS51200 DDR 端接稳压器） | J14/J15/J16 / 第 15 页 |

---

## 2. 电源与上电时序

### 2.1 电源树

```
J14（3×2：pin1/2/3=V12P0，pin4/5/6=GND）；J15（HEADER 4，4 脚全 V12P0）与 J16（HEADER 4，4 脚全 GND）为成对的 12V/地电源座 ─► 12V 输入
D15 = 电源正常灯（绿色 LED，经 R158=220Ω 由 V3P3 供电；V3P3 正常即点亮——原理图 p15 旁注原文为“所有电源建立后灯亮”）
D16 = SMBJ15(C)A 双向 TVS（并在 V12P0 上做过压钳位，不发光、不防反接）
      │
      ├─► DCDC ──► V3P3 (3.3V) ──► MIO bank0 / PL bank34,35 / NAND / 外设
      ├─► DCDC ──► V2P5 (2.5V) ──► MIO bank1（网口、SD、UART1）
      ├─► DCDC ──► V1P8 / V1P0  ──► Zynq 内核、PLL、DDR 端接
      └─► DCDC ──► V1P5 (1.5V) ──► DDR3（U3/U4）
```

### 2.2 上电时序为什么重要

Zynq 的复位不是"一根线拉一下就完事"，而是有顺序的：

1. 各路电源建立 → 电源芯片输出 **`P_GOOD`**（原理图第 3 页，接 `PS_POR_B`）。
2. `PS_POR_B`（图纸网络名，PDF 文本中亦作 `PS_POR_B_500`）释放后，PS 内部复位逻辑开始跑，需要 **PS_CLK（33.33MHz）** 已经稳定。
3. BootROM 采样 **MIO[5:2]** 的电平，决定从哪启动（见第 3 节）。
4. BootROM 加载 FSBL → FSBL 初始化 DDR → 加载 U-Boot → 内核。

**所以：电源没稳、时钟没起、跳线不对，任意一环错都表现为"板子没反应"，而且现象一模一样（串口无输出、网口不亮）。**这就是我们之前排查那么久的结构性原因——没有串口时，这四种故障对你完全不可区分。

### 2.3 上电前 60 秒自检（建议固化成习惯）

1. **断电**，万用表二极管档量 `V3P3` 对 GND、`V12P0` 对 GND：读数接近 0 说明短路，别上电。
2. 量 J14/J15/J16 的 12V 与 GND 是否接反（D16 是 SMBJ15(C)A 双向 TVS，只做过压钳位，**不防反接、也不是指示灯**；反接可能已经伤了 DCDC）。
3. 确认 JP1–JP4 与你要的启动介质一致（第 3 节表格）。
4. 插卡/拔卡**必须断电**（SD 卡座没有热插拔保护电路）。
5. 上电后看灯：**D15（绿色电源灯，V3P3 正常即常亮；它不是 12V 指示灯）→ D1（PL DONE，说明 bitstream 加载成功）→ D2（用户灯，由软件控制）**。D16 是 TVS，不会亮。

---

## 3. 启动：从 BootROM 到你的 shell

### 3.1 四级启动链（这是理解"为什么卡在某个阶段"的关键）

| 阶段 | 谁做的 | 干什么 | 失败表现 |
|---|---|---|---|
| 0 | 芯片内 **BootROM**（固化，改不了） | 读 MIO[5:2]，从 SD/NAND/QSPI/JTAG 找 **BOOT.BIN** 头 | 完全无输出 |
| 1 | **FSBL**（First Stage Boot Loader，Xilinx 生成） | 初始化 DDR、时钟、加载 PL bitstream、跳 U-Boot | 卡住、DDR 报错 |
| 2 | **U-Boot** | 读 `uEnv.txt`、加载 `uImage` + `devicetree.dtb` | 提示符停在 `U-Boot>` |
| 3 | **Linux kernel** | 挂 rootfs（`root=/dev/mmcblk0p2`） | `Kernel panic: VFS unable to mount` |

你之前遇到的 `sshd` 起不来、`/dev/random` 阻塞，是**第 3 阶段之后**用户态的问题，跟启动链无关——这也是为什么"能 ping 通但 ssh 进不去"。

### 3.2 JP1–JP4 与启动介质

跳线电路（原理图第 1 页）：每根跳线的 **pin1 = 3.3V，pin3 = GND，pin2 = 经 20K 电阻接到对应的 MIO**。

- **1–2 短接 → 该 MIO 被拉高 = 逻辑 1**
- **2–3 短接 → 该 MIO 被拉低 = 逻辑 0**

厂商给的真值表（原理图第 1 页，原样抄录）：

| Boot Mode | JP1 | JP2 | JP3 | JP4 |
|---|---|---|---|---|
| Cascade JTAG | 0 | 0 | 0 | 0 |
| **TF Card（当前在用）** | **0** | **1** | **0** | **1** |
| QSPI Flash | 0 | 0 | 0 | 1 |
| NOR Flash | 0 | 0 | 1 | 0 |
| NAND Flash | 0 | 1 | 0 | 0 |

跳线对应的 MIO：`JP1→MIO2`、`JP3→MIO3`、`JP2→MIO4`、`JP4→MIO5`（即 `MIO[5:2] = {JP4, JP2, JP3, JP1}`）。

> 顺带解释你之前的困惑：这张板子**丝印顺序与实际位权不一致**（丝印从下到上是 JP1→JP4，而位权顺序是 JP1/JP3/JP2/JP4）。所以"看起来是 0/1/0/1 就对了"这句话只在 TF 卡模式下成立，换模式必须查表。

### 3.3 动手：换启动介质

```text
1) 断电
2) 按上表拨 JP1–JP4
3) 上电，看 D1（PL DONE）是否亮
4) 若要从 NAND 启动，需事先把 BOOT.BIN 写进 NAND 的 0x0 偏移（nanddump/nandwrite）
```

⚠ **不建议动现在的 TF 卡启动配置**——这是目前唯一被实测验证过的路径。

---

## 4. 串口（J12）：整块板最值钱的一根线

### 4.1 UART 到底在传什么

UART 是**异步**串行：没有时钟线，双方靠"约定的波特率"各自计时。一帧 8N1 的结构：

```
空闲(高) ─┐ 起始位 ┌D0 D1 D2 D3 D4 D5 D6 D7┐ 停止位 ┐ 空闲
          └──低────┘  （LSB 先发）           └──高───┘
```

- **起始位**：一个低电平，接收方靠它的**下降沿**重新对齐采样时钟（这就是异步能工作的全部秘密）。
- **波特率误差**：接收端以 16× 波特率采样，在第 7/8/9 个采样点取值。累积 10 位后误差不能超过约 ±2%~3%，否则最后几位会采错。
  - UART 参考时钟是 XSA 配置的 **100MHz**（`PCW_UART_PERIPHERAL_FREQMHZ=100`，不是 33.333MHz 的 PS_CLK）。Cadence UART 分频为 `CD = UART_CLK / (16 × baud)`：100e6/(16×115200)=54.25，整数分频 CD=54 时实际波特率 = 100e6/(16×54) ≈ **115741**，相对 115200 偏差约 **+0.47%**，在容限内（以板上实测为准）。
- **115200 8N1 的实际吞吐** = 每字节 10 位 → 11.52 KB/s。

### 4.2 TTL / RS232 / USB 三层别搞混

| 层 | 电平 | 说明 |
|---|---|---|
| TTL（板上 J12） | 0V / 3.3V | 经 U7（LSF0102）电平转换后的 3.3V TTL（MIO 侧为 2.5V），**不能直接接老式 DB9 串口** |
| RS232 | ±3~15V，逻辑反相 | 需要 MAX3232 之类转换 |
| USB | 差分 | 需要一个"USB-TTL 桥"（CH340/CP2102/FT232）在电脑侧把 USB 转成 TTL |

**你需要买的只有一个 3.3V 的 USB-TTL 小板**（淘宝十几块）。买的时候确认跳线到 **3.3V**，不是 5V。

### 4.3 接线（J12，3 针）

原理图第 11 页（p11，U7 = LSF0102 双向电平转换）：`J12 pin1 = MIO49_UART_RXD_V3P3`（板收，经 U7 转到 3.3V 侧）、`pin2 = GND`（直接下地）、`pin3 = MIO48_UART_TXD_V3P3`（板发，经 U7 转换）。p11 该座标注 `HEADER_3 DEPOP`（V1.01 可能未贴装），V1.3 实物以目检和通断测量为准。

| 板上 J12 | 接到 USB-TTL |
|---|---|
| pin1 RXD（MIO49，板收） | **TXD**（USB-TTL 的 TX 接板的 RXD，交叉！） |
| pin2 GND | **GND（必须共地）** |
| pin3 TXD（MIO48，板发） | **RXD**（USB-TTL 的 RX 接板的 TXD） |
| — | **VCC 不接**（板子自己供电，接 3.3V 或 5V 都可能倒灌） |

参数：`115200 8N1`，无流控。

### 4.4 J12 就是 ttyPS0：接对线即见日志（重要）

先区分两个来源：上板后 `cat /proc/cmdline` 看到的是 U-Boot 最终传给内核的参数（可能被 `uEnv.txt`/U-Boot 环境覆盖）；厂商 DTB 里固化的是 `chosen.bootargs`。

- 厂商 **BOOT 版 DTB**（`Examples/BOOT/devicetree.dtb`）的 `chosen.bootargs` 原文为：

  ```text
  console=ttyPS0,115200 root=/dev/mmcblk0p2 rw earlyprintk rootfstype=ext4 rootwait devtmpfs.mount=1
  ```

  其中没有 `tty7`，波特率也没有 `n8` 后缀。
- 若 U-Boot/`uEnv.txt` 覆盖了 bootargs，`/proc/cmdline` 可能是 `console=tty7 console=ttyPS0,115200n8 root=/dev/mmcblk0p2 ...` 这类合并后的形态（`115200n8` 写法同时出现在 Debian_Ubuntu 版 DTB 的 `stdout-path="serial0:115200n8"`，而该版 `chosen.bootargs` 仅为 `earlycon`）；本仓库未提供 `uEnv.txt`，覆盖来源无法从仓库确认，**以板上 `cat /proc/cmdline` 实测为准**。
- `console=ttyPS0,115200` 是**串口控制台**；`ttyPSN` 里的数字来自设备树 `aliases` 的 `serialN` 编号，**不等于 UART 控制器编号**。若 cmdline 中出现 `console=tty7`，它是帧缓冲虚拟终端：只有加载 DRM/显示 bitstream 且外接显示时才存在；无头（不接屏）环境下没有这个 VT，不影响串口 console，也不会和 `ttyPS0` 冲突。

两份厂商 DTB（`Examples/BOOT/devicetree.dtb` 与 `Examples/Debian_Ubuntu/devicetree.dtb`）的 `/aliases` **并不完全一致**：`serial0` 都指向 `serial@e0001000`（结论相同），但总线前缀与其余别名条目不同。

`Examples/BOOT/devicetree.dtb`（16097 B）的 `/aliases` 为：

```dts
serial0 = "/amba/serial@e0001000";    /* UART1，MIO48/49，即 J12 */
serial1 = "/amba/serial@e0000000";    /* UART0，MIO14/15，被 NAND busy / D2 占用，未引出 */
serial2 = "/amba_pl/serial@42c00000";/* AXI UartLite，J9 */
/* 另有 ethernet0=/amba/ethernet@e000b000、spi0=/amba/spi@e0006000、i2c0=/amba/i2c@e0004000、i2c1=/amba/i2c@e0005000 */
```

`Examples/Debian_Ubuntu/devicetree.dtb`（11280 B）仅含：

```dts
serial0 = "/axi/serial@e0001000";     /* 另有 ethernet0=/axi/ethernet@e000b000、mmc0=/axi/mmc@e0100000、gpio0=/axi/gpio@e000a000；无 serial1/serial2 */
```

两版 `serial0` 地址相同，故 `ttyPS0=J12` 的结论一致；差异仅在路径前缀（`/amba` 与 `/axi`）与别名条目数。

Cadence `xuartps` 驱动按 `serialN` 别名把 `serial@e0001000` 注册为 **`ttyPS0`**，所以 **J12 = UART1 = `ttyPS0`**；BOOT 版该节点 `status="okay"`、`current-speed=<115200>`，其 `chosen.bootargs` 指向 `ttyPS0`（Debian_Ubuntu 版由 `stdout-path` 指向 `serial0`，见上）。**不需要使能 uart1、不需要改 `devicetree.dtb`、也不需要更换 console 设备名**——旧稿"J12 对应另一个 ttyPS 编号、设备树没使能 uart1、要重编 DTB"的判断是错的，根源是把设备名里的 `0/1` 当成了 UART 控制器编号；按本节接线与核对即可，无需改设备树或 console 参数。

**按 §4.3 接好线（pin1=RXD、pin2=GND、pin3=TXD），上电即可在 115200 8N1 看到完整启动日志。** 上板后先用下面三条命令核对（若卡上 DTB 被换过，以实测为准）：

```bash
cat /proc/device-tree/aliases/serial0; echo   # BOOT 版期望 /amba/serial@e0001000；Debian_Ubuntu 版为 /axi/serial@e0001000
cat /proc/cmdline                              # 期望看到 console=ttyPS0（波特率写法以实际 bootargs 为准）
ls -l /dev/ttyPS*                              # 期望存在 /dev/ttyPS0
```

再做一次手动收发验证（SSH 进去后）：

```bash
stty -F /dev/ttyPS0 115200 cs8 -cstopb -parenb raw
cat /dev/ttyPS0          # 一个窗口收
echo hello > /dev/ttyPS0 # 另一个窗口发
```

仅当核对显示 `serial0` 不指向 `e0001000`、或 `/dev/ttyPS0` 不存在时，才需要按实测别名调整 `console=` 参数或设备树。

### 4.5 乱码排查表

| 现象 | 原因 |
|---|---|
| 全是乱码但长度对 | 波特率不匹配（试 57600 / 9600） |
| 偶尔乱码 | 没共地，或杜邦线太长（>20cm 就明显） |
| 只能收不能发 | TX/RX 没交叉 |
| 完全没数据 | J12 针脚接错（注意 pin2 是 GND、pin3 是 TXD），或卡上 DTB 别名/使能被改（见 §4.4） |
| 有数据但一上电就停 | 内核没往 ttyPS0 写（如 console 被改、或运行的是不含 console 的旧内核，见 §4.4） |

---

## 5. JTAG（J10）：不启动也能进芯片

### 5.1 JTAG 是什么

JTAG 是芯片内部的**调试状态机（TAP）**，通过 4~5 根线：

| 信号 | 作用 |
|---|---|
| TCK | 时钟（由下载器给） |
| TMS | 模式选择（每个 TCK 采样一次，决定状态机往哪走） |
| TDI / TDO | 数据进 / 出（串成菊花链） |
| /SRST | 系统复位（可选） |
| VREF | 参考电压（下载器用它判断目标电平） |

它的价值：**CPU 没起来、DDR 没初始化、Flash 是空的，JTAG 依然能连上**——因为 TAP 是纯硬件状态机，不依赖任何软件。

### 5.2 针序（J10，2×7 = 14 针）

照录原理图第 2 页的**非标准 2×7 排布**（不是 Xilinx 标准 14-pin 座的针序；图中 `V3P3` 经 R18=0Ω 接到 pin2 的 VREF，TMS 为 pin4）：

| 奇数针（1,3,5,7,9,11,13） | 偶数针 |
|---|---|
| GND | 2 = VREF (3.3V) |
| GND | 4 = TMS |
| GND | 6 = TCK |
| GND | 8 = TDO |
| GND | 10 = TDI |
| GND | 12 = NC |
| GND | 14 = /SRST |

〔已闭环〕图纸 p2 与实物照片均为 2×7（14 针、2.54mm），上表照录 p2。**复核方法**：断电，用万用表二极管档量 4/6/8/10 脚对 GND，Xilinx 芯片内部对这些脚有弱上拉，读数会与纯 GND 针不同；pin2 对 GND 应量到 3.3V 供电的二极管特性。

⚠ 注意这是 **2.54mm 间距**的排针，不是 Xilinx 官方下载器的 2mm 接口，需要转接板或自己压线。

### 5.3 用法

- **Vivado → Hardware Manager → Open Target → Auto Connect**：能识别到 `xc7z010` 就说明链路 OK。
- **XSCT（命令行）**：
  ```tcl
  connect
  targets
  rst -system
  ```
- **救砖场景**：`Program FPGA` 直接灌 bitstream，或 `Program Flash` 把 BOOT.BIN 写进 NAND，全程不需要板子能启动。

### 5.4 与启动模式的关系

BootROM 把 `MIO[5:2]=0000` 解释为 JTAG 模式，此时芯片**不自己加载任何东西**，等你在 JTAG 上灌。所以"JTAG 连不上"的两个常见原因：① 跳线不是 JTAG 模式；② 板子没供电（JTAG 不给目标供电）。

---

## 6. 存储：microSD（J11）与 NAND（U5）

### 6.1 SD 协议要点

- 板上走 **SD0 四线**：`CLK / CMD / DAT0–DAT3`（MIO40–45）。
- `CMD` 是双向的命令线，`DAT0-3` 在 4-bit 模式下并行传数据。
- 初始化是"喂命令"的过程：`CMD0` 复位 → `CMD8` 问电压 → `ACMD41` 问 OCR（容量/是否就绪）→ `CMD2/CMD3` 取 CID/RCA → `CMD7` 选中 → `ACMD6` 切 4-bit。
- Zynq 的 SD 控制器支持到 **SDR50（50MHz）**；本板 SD0 为 3.3V 供电（无 1.8V 电平切换），板级上限即 SDR50。4-bit 理论 25MB/s，实测十几 MB/s。

### 6.2 你现在这张卡的布局（别动）

| 分区 | 起点（扇区） | 大小 | 文件系统 | 内容 |
|---|---|---|---|---|
| p1 | 2048 | 522240（255MB） | FAT32（标签 `BOOT`） | BOOT.BIN / uImage / devicetree.dtb / uEnv.txt / main.sh |
| p2 | 524288 | ≈29 GB（32 GB 卡） | ext4（标签 `rootfs`） | Linux 根文件系统 |

超块在分区偏移 1024 字节处——这就是为什么镜像工具必须知道"分区从哪个扇区开始"，否则会把分区表当超块读（此前一次 ext4 修复脚本就踩过这个坑；该一次性脚本未纳入本仓库）。

### 6.3 NAND 的坑

MT29F2G08 系列（图纸丝印 **MT29F2G08AACWP**，2Gbit=256MB）是**并口 NAND**，不是 NOR，也不是 eMMC：

- **按页读写**（每页 2048B 数据 + **128B** OOB/spare，共 2176B；随附 Micron 手册第 1 页），**按块擦除**（每块 64 页 = 128KiB 数据 + 8KiB OOB）。
- 写之前必须擦；擦除次数有限（约 10 万次）；**出厂就有坏块**，必须靠 ECC + 坏块表管理。
- 所以 NAND 上**不能直接放一个 ext4 当系统盘**（除非有 UBI/UBIFS）。这块板原厂就是用它存 BOOT.BIN。

### 6.4 为什么"不要反复全量写卡"

你这张 TF 卡已经在几十轮实验里被反复整盘写过。每次全量写 = 把约 29 GB（32 GB 卡）的数据重新编程一遍，对消费级卡是实实在在的磨损。**正确姿势**：只改 FAT 分区里的几个小文件（`uEnv.txt`/`devicetree.dtb`/`main.sh`），或者用 `debugfs` 做 ext4 的"微创手术"。

---

## 7. 网络（J13）：RGMII 为什么是 12 根线

### 7.1 三代 MAC-PHY 接口

| 接口 | 数据位宽 | 时钟 | 速率 | 引脚数 |
|---|---|---|---|---|
| MII | 4 bit 单向 | 25MHz | 100Mbps | ~16 |
| GMII | 8 bit 单向 | 125MHz | 1Gbps | ~24 |
| **RGMII** | **4 bit 双向，DDR** | **125MHz（双沿）** | **1Gbps** | **12** |

RGMII 的"偷懒"办法：数据线只有 4 根，但在时钟的**上升沿和下降沿都采样**（DDR），所以一个周期传 8 bit；同时把 TX_CTL/RX_CTL 也编码成"数据有效 + 错误"两位信息，省掉独立控制线。

代价是**时序极其紧张**（数据窗口只有 ~1ns），所以 RGMII 通常需要 PHY 内部做延迟（`rgmii-id`），设备树里 `phy-mode = "rgmii-id"` 就是这么来的。

### 7.2 板上链路

```
Zynq PS (Enet0, MIO16–27) ──RGMII──► U8 (千兆 PHY) ──MDI 差分──► T1 (G2405CG 网络变压器) ──► J13 (RJ45)
                                        ▲
                              MDC/MDIO (MIO52/53)  ← 读写 PHY 内部寄存器
```

- **变压器（T1）**的作用：隔离（防雷、防地环流）+ 阻抗匹配 + 共模抑制。所以 RJ45 的 8 根线与 PHY 之间**不是直连**的。
- **MDIO/MDC** 是 PHY 的"管理总线"：读 PHY ID、协商结果、连接状态。`ethtool` 看到的速度/双工就是从这读的。

### 7.3 常用命令

```bash
ip link show                          # 看 eth0 是否 UP
ethtool eth0                          # 看协商速率、双工
ethtool -S eth0                       # 收发统计（排查丢包）
cat /proc/net/dev
```

---

## 8. 算力板接口 J1–J9：最容易被浪费的资源

### 8.1 18 针（2×9）针脚定义与地址 strap

原理图第 13 页：J1–J9 九个座**均为 18 针 2×9（2.54mm）**，与实物照片一致（旧稿"2×8~2×10、以实物为准"无依据，已删）。以 J1 为例（p13 针号；奇数针在一行、偶数针在另一行）：

| pin | 信号 | 说明 |
|---|---|---|
| 1 / 2 | GND | 地 |
| 3 | SDA | I2C 数据（组 1 用 BANK34_L22P/N，组 2 用 BANK34_L23P/N） |
| 4 | SCL | I2C 时钟 |
| 5 | PLUG | 插入检测，PL 输入 |
| 6 | A2 | 地址 strap，经 4.7K 电阻上/下拉（J1 为下拉） |
| 7 | A1 | 地址 strap，同上 |
| 8 | A0 | 地址 strap，同上 |
| 9 / 10 | GND | 地 |
| 11 | TXD | 板发（PL 输出） |
| 12 | RXD | 板收（PL 输入） |
| 13 / 14 | GND | 地 |
| 15 | RST | 复位，PL 输出 |
| 16 | VCC | **V3P3（3.3V）** |
| 17 | NC | 空脚 |
| 18 | EN | 使能，PS MIO28–36（4.7K 下拉，默认关） |

- **I2C 是两组共享总线，不是每个座独立一组**：组 1（SCL1/SDA1）使用 `BANK34_L22P/L22N`，并联到 **J1–J5**；组 2（SCL2/SDA2）使用 `BANK34_L23P/L23N`，并联到 **J6–J9**。
- **A0/A1/A2（pin8/7/6）是九链地址 strap**，各经 4.7K 电阻上拉或下拉，用于区分九块算力板；各座具体上下拉组合以 p13 标注为准（J1 三个均为下拉）。
- PLUG/RST/TXD/RXD 每链一对，L 网络映射见附录 B。

⚠ **VCC 是 3.3V，不是 12V**。别把风扇、电机、继电器直接挂上去——那根线只供得起几十 mA。

### 8.2 谁归谁管（这是关键）

| 资源 | 在 PS 还是 PL | 后果 |
|---|---|---|
| 9 路 EN | **PS 的 MIO28–36** | 用 sysfs GPIO 就能开关（★） |
| PLUG/RST/TXD/RXD | **PL bank34**（每链一对） | 要写 PL 逻辑（★★★） |
| 两组共享 I2C（SCL/SDA） | **PL bank34**：组 1 L22P/N→J1–J5，组 2 L23P/N→J6–J9 | 要写 PL 逻辑；同组 5/4 个座并联，不能当独立总线 |
| 四灯条 D5–D8 | XDC 1.1：PL bank34（W14/Y16/T16/P14）；p6 图纸另绘 bank35（F17/M19/M17/L19） | 两版差异，以实物实测为准 |
| 风扇 PWM/TACH | PL bank35 | 同上 |

**结论（按现有证据修正）**：公开例程没有提供 J1–J9 全部信号的现成驱动，但厂商随附工程（`Examples/HDMI_Uart01_PlUart_SPI_I2C_SignalGen_PS2Mouse`）对应的现卡 bitstream 已驱动：**J2**（UART0 EMIO，V12/W13）、**J3**（SPI0，T14/T15/P14/R14）、**J6/J7**（HDMI TMDS）、**J8**（PS/2，Y18/Y19）、**J9**（UartLite R18/T17 与 DDC）以及两组共享 I2C。因此不能笼统说"除 EN 外全是死的"；J1/J4/J5 等其余链是否被该 bitstream 使用，需读 bitstream 或实测电平确认。要自由使用这些脚仍需自己的 PL 设计。

### 8.3 运行时加载比特流（不用重烧 BOOT.BIN）

这是最实用的一条：Zynq 支持在 Linux 运行时通过 **PCAP** 重新配置 PL。

```bash
# 1) 把 Vivado 生成的 .bit 转成 .bit.bin（bin 格式才是给 Linux 用的）
bootgen -image design.bif -arch zynq -process_bitstream bin -o design.bit.bin
#   design.bif 内容：
#   all:
#   {
#       design.bit
#   }

# 2) 老接口（4.0 内核一般都有）
cp design.bit.bin /lib/firmware/
cat /lib/firmware/design.bit.bin > /dev/xdevcfg

# 3) 新接口（如果内核开了 CONFIG_FPGA_MGR）
echo design.bit.bin > /sys/class/fpga_manager/fpga0/firmware
```

⚠ **警告**：加载新 bitstream 会**覆盖**厂商那一版。厂商 bitstream 含 HDMI 显示通路（`rgb2dvi`+VDMA+DRM），其 TMDS 四对信号复用在 **J6/J7**（U14/U15、U18/U19、T20/U20、V20/W20，见 `Examples/HDMI_Uart01_.../Linux14_1.srcs/constrs_1/new/system.xdc` L15–18），DDC 在 **J9-3（SDA=P18）/J9-4（SCL=N17）**，HPD=L14 板载 4.7K 上拉，OEN=V17 图纸 NC；板上**没有 HDMI 座**，外接 7 寸屏要按厂商做法自做屏蔽线束。覆盖后原显示通路失效——**先把原 bitstream 备份出来再玩**。

### 8.4 电气注意

- 电平 **3.3V**，不要接 5V 信号。
- EN 上有 4.7K 下拉，悬空 = 关。
- 排针没有 ESD 保护，插拔前先摸一下机壳放电。
- 想做长线（>20cm）通信，TXD/RXD 上串 33–100Ω 电阻抑制振铃。

---

## 9. 风扇 FAN1–FAN6

### 9.1 4pin 定义（PC 标准）

| 针 | 信号 | 说明 |
|---|---|---|
| 1 | GND | |
| 2 | +12V | 12V 直供；D9–D14（1N4148）是 SPEED 转速线到 V12P0 的**钳位保护**二极管，不串在供电回路，不是续流/防反接二极管 |
| 3 | TACH（转速反馈） | **开漏输出**，风扇每转给 2 个脉冲，需要上拉（板上 **R137=10K** 上拉到 V3P3；4.7K 的 R139 是 PWM 串联电阻，与 C187=0.1µF 构成 RC 滤波，不是 TACH 上拉） |
| 4 | PWM（调速） | 标准 **25kHz**，占空比调速；开漏/推挽因风扇而异 |

图纸 p14 已给出针序（pin1=GND、pin2=V12P0、pin3=SPEED、pin4=PWM），FAN2–FAN6 同构；V1.3 实物接线前仍建议用万用表复核 12V/GND 位置（接反会烧风扇或烧板）。

### 9.2 全部在 PL 侧，而且共用一路 PWM

原理图第 14 页：

- **PWM**：6 个风扇**共用** `BANK35_L14P_FAN_PWM`（一路 PWM 驱动 6 个风扇，所以做不到独立调速）。
- **TACH**：`BANK35_L15P/L15N/L16P/L16N/L17P/L17N` 分别对应 6 路转速。

因为是 PL 引脚，**不写 PL 就没有调速、也读不到转速**。

### 9.3 不写 PL 的土办法

- **全速常开**：直接把风扇插上，PWM 悬空时多数风扇按 100% 跑（部分型号会停转，需实测）。
- 若要可控：用 PL 做一个"PWM 发生器 + 6 路计数器"，通过 AXI-Lite 寄存器暴露给 Linux（这就是厂商 `SignalGen` 例程的套路，可直接改）。

### 9.4 温控思路（等你写完 PL 之后）

```
Zynq 内部温度：/sys/class/thermal/thermal_zone0/temp
风扇转速    ：rpm = 60 × f_tach / P（f_tach 为每秒脉冲数，P 为每转脉冲数，常见 2，以风扇规格为准）
策略        ：温度 <50°C 停转 / 50–70°C 线性 / >75°C 全速
```

---

## 10. 板载 IO：LED、按键、蜂鸣器

### 10.1 对照表（极性很重要）

| 器件 | 引脚 | 极性 | 驱动方式 |
|---|---|---|---|
| D2（板中央绿灯） | MIO15 | 高电平亮 | 直连（LVCMOS33） |
| 红灯（D3 内） | MIO37 | **高电平亮** | 经 Q3 (2N7002) MOS 管 |
| 绿灯（D3 内） | MIO38 | **高电平亮** | 经 Q2 (2N7002) MOS 管 |
| 四灯条 D5–D8 | XDC 1.1：PL bank34（W14/Y16/T16/P14）；p6 图纸另绘 bank35（F17/M19/M17/L19），两版差异待实测 | **低电平亮** | LED 阳极上拉 V3P3，串 220Ω（R178–R181） |
| 蜂鸣器 BZ1 | MIO39 | 高电平响 | 经 Q1 (MMBT3904) + D4 续流管 |
| 按键 S1 | MIO47 | 按下=低 | 上拉 + 轻触开关到地 |
| 按键 S2 | MIO51 | 按下=低 | 同上 |

> 注意：`board.xml` 里的 "LEDs, Active Low"（board.xml 第 42/63–65 行，对应 `leds_2bits`）指的是 **PS 红绿双灯 D3（MIO37/38，球号 A10/E13，见 part0_pins.xml 第 6–7 行）**，**不是** PL 四灯条；该声明与 p4"共阳 + 低边 MOS、MIO 高电平点亮"的拓扑相反，board 文件可能陈旧，以原理图/实测为准。PL 四灯条才是低电平点亮（见上表）。

### 10.2 sysfs 操作 GPIO

```bash
# 第一步：找到 GPIO 控制器基址（Zynq 的 MIO 全在一个 chip 里）
for c in /sys/class/gpio/gpiochip*; do
  echo "$c  label=$(cat $c/label 2>/dev/null)  base=$(cat $c/base)  ngpio=$(cat $c/ngpio)"
done
# 典型输出（base 因内核/设备树而异，切勿照抄 906）：
# gpiochip0 label=zynq_gpio base=906 ngpio=118   ← 118 = 54 个 MIO + 64 个 EMIO

# 第二步：按 label 动态取 zynq_gpio 控制器的 base；GPIO 号 = base + MIO 号
BASE=$(for c in /sys/class/gpio/gpiochip*; do
  if [ "$(cat $c/label 2>/dev/null)" = "zynq_gpio" ]; then cat $c/base; fi
done)
echo "BASE=$BASE"
LED_RED=$((BASE + 37))

# 第三步：导出并点灯（必须 root）
echo $LED_RED > /sys/class/gpio/export
echo out      > /sys/class/gpio/gpio${LED_RED}/direction
echo 1        > /sys/class/gpio/gpio${LED_RED}/value    # 亮
echo 0        > /sys/class/gpio/gpio${LED_RED}/value    # 灭
```

按键（输入）：

```bash
BTN=$((BASE + 47))
echo $BTN > /sys/class/gpio/export
echo in > /sys/class/gpio/gpio${BTN}/direction
cat /sys/class/gpio/gpio${BTN}/value     # 1=松开，0=按下
```

> 4.0 内核用 sysfs 没问题；换新内核请改用 `libgpiod`（`gpioget` / `gpioset`）。

### 10.3 第一个实验建议：红灯 1Hz 闪

```bash
# 沿用 §10.2 同一 shell 里的 BASE；若新开终端，先重跑上面的 BASE 提取
LED_RED=$((BASE + 37))
while true; do
  echo 1 > /sys/class/gpio/gpio${LED_RED}/value; sleep 0.5
  echo 0 > /sys/class/gpio/gpio${LED_RED}/value; sleep 0.5
done
```

能闪，说明你对"PS → MIO → 引脚 → MOS → LED"这条链的理解是对的，后面所有 PS 侧外设都是同一套逻辑。

---

## 11. 外设接入路线图（按投入产出排序）

| 阶段 | 做什么 | 学到什么 | 风险 |
|---|---|---|---|
| **1** | 买 3.3V USB-TTL，按 §4.3 接 J12（1=RXD/2=GND/3=TXD），打通 `ttyPS0` 控制台 | UART、电平、交叉接线、console | 极低 |
| **2** | sysfs 点红/绿灯、读 S1/S2、响蜂鸣器 | MIO 复用、GPIO 编号、极性 | 极低 |
| **3** | MIO28–36 当 EN 用（点亮一路算力板使能） | 输出驱动、下拉、时序 | 低（别接负载） |
| **4** | 写第一个 PL 设计（Vivado 点灯），运行时加载 | PS-PL 接口、XDC、bitstream | 中（会覆盖 HDMI） |
| **5** | PL 做 I2C/SPI 主机，接传感器到 J1–J9 | 时序、AXI-Lite、Linux 驱动 | 中高 |
| **6** | PL 做风扇 PWM + TACH 计数，接进 hwmon | 时钟分频、计数器、sysfs 接口 | 中高 |

**建议先停在 2 和 3**——它们不需要装 Vivado（十几 GB），当天就能有反馈。

---

## 12. 附录 A：PS 侧 MIO 全表（以原理图 p4 为主，AstraS9.xdc 交叉核对）

> `AstraS9.xdc` 只约束 43 个 MIO（且不含全部 PL 脚）；MIO28–33、39、46、50、52、53 的球号来自原理图 p4，两源冲突时以 p4 与实物为准。

| MIO | BGA | 功能 | 方向 | 备注 |
|---|---|---|---|---|
| 0 | E6 | NAND CS# | O | 上拉 |
| 2 | B8 | NAND ALE | O | 兼 boot mode bit |
| 3 | D6 | NAND WE# | O | 兼 boot mode bit |
| 4–6, 9–13 | B7/A6/A5/B5/E9/C6/D9/E8 | NAND DQ2 / DQ0 / DQ1 / DQ4 / DQ5 / DQ6 / DQ7 / DQ3（按 MIO 升序；XDC L312/318/324 等） | B | |
| 7 | D8 | NAND CLE | O | |
| 8 | D5 | NAND RE# | O | |
| 14 | C5 | NAND BUSY | I | |
| 15 | C8 | D2 绿灯 | O | LVCMOS33 |
| 16 | A19 | ETH TX_CLK | O | RGMII |
| 17–20 | E14/B18/D10/A17 | ETH TXD0–3 | O | |
| 21 | F14 | ETH TX_CTL | O | |
| 22 | B17 | ETH RX_CLK | I | |
| 23–26 | D11/A16/F15/A15 | ETH RXD0–3 | I | |
| 27 | D13 | ETH RX_CTL | I | |
| 28–36 | C16/C13/C15/E16/A14/D15/A12/F12/A11 | 算力板 EN1–EN9（依次对应 MIO28–36） | O | 4.7K 下拉（p4） |
| 37 | A10 | 红灯 / SPI1_SS | O | **复用冲突** |
| 38 | E13 | 绿灯 | O | |
| 39 | C18 | 蜂鸣器 | O | 经 Q1（p4；XDC 未覆盖） |
| 40 | D14 | SD CLK | B | |
| 41 | C17 | SD CMD | B | |
| 42–45 | E12/A9/F13/B15 | SD DAT0–3 | B | |
| 46 | D16 | SD 卡检测 | I |（p4；XDC 未覆盖） |
| 47 | B14 | 按键 S1 | I | |
| 48 | B12 | UART1 TX | O | → J12 pin3（经 U7） |
| 49 | C12 | UART1 RX | I | → J12 pin1 |
| 50 | B13 | SD 写保护 | I |（p4；XDC 未覆盖） |
| 51 | B9 | 按键 S2 | I | |
| 52 / 53 | C10 / C11 | ETH MDC / MDIO | O/B | PHY 管理（p4；XDC 未覆盖） |

## 13. 附录 B：PL bank34 / bank35 主要信号（源：原理图第 6、13、14 页）

| 用途 | 信号名 | 备注 |
|---|---|---|
| 四灯条 | `IO_L8P_T1_34`(W14) / `L7P`(Y16) / `L9P_T1_DQS_34`(T16) / `L6P`(P14) | 低电平亮，串 220Ω |
| 算力板链 1–9（J1–J9） | 每链 4 对 PL 网络，按 p13 映射：**J1=L1/L2，J2=L3/L4，J3=L5/L6，J4=L7/L8，J5=L9/L10，J6=L11/L12，J7=L15/L16，J8=L17/L18，J9=L19/L20**（每链含 PLUG/RST/RXD/TXD 各一对） | 2×9 18 针；针号见 §8.1 |
| 共享 I2C 组 1（SCL1/SDA1） | `BANK34_L22P/L22N` | 并联到 J1–J5（非每座独立总线） |
| 共享 I2C 组 2（SCL2/SDA2） | `BANK34_L23P/L23N` | 并联到 J6–J9（非每座独立总线） |
| 风扇 PWM | `BANK35_L14P_FAN_PWM` | **6 路共用** |
| 风扇转速 | `BANK35_L15P/L15N/L16P/L16N/L17P/L17N` | 6 路 TACH |

## 14. 附录 C：待核清单（原理图 V1.01 vs 实物 V1.3）

| # | 事项 | 怎么核 |
|---|---|---|
| 1 | bank34/35 的 VCCO 到底是 3.3V 还是 2.5V | 上电后量 C43–C51 / C34–C42 电容正极对 GND |
| 2 | ~~J1–J9 针数与针序~~ **已闭环**：p13 与实物照片均为 2×9（18 针），针表见 §8.1；V1.3 可万用表复核 | 对照 p13 逐针通断 |
| 3 | ~~风扇 4pin 针序~~ **图纸 p14 已给**：1=GND、2=V12P0、3=SPEED(TACH)、4=PWM；V1.3 上板前万用表复核 | 断电通断 + 上电量电压 |
| 4 | ~~J10 针序~~ **已闭环**：p2 非标准 2×7（14 针），实物照片同为 2×7，针表见 §5.2 | 万用表二极管档复核 |
| 5 | ~~J14/J15/J16 归属~~ **已闭环**：J14 为 p15 的 3×2 12V 电源座（pin1/2/3=V12P0、pin4/5/6=GND）；J15 为 4pin 且 4 脚全 V12P0，J16 为 4pin 且 4 脚全 GND（二者为成对 12V/地电源座）；与 J1–J9 算力板座无关 | 量通断/上电测电压 |
| 6 | DDR 实际容量（丝印 MT41K256M16×2 理论 1GB，系统 `mem=500M`；软件/DTB 按 512MB 配置） | `dmesg \| grep Memory`（表格内竖线转义为 `\|`） |
| 7 | 卡上 DTB 的 serial 别名与 console 指向（两版 DTB 的 serial0 均指向 serial@e0001000 → ttyPS0=J12；BOOT 版为 /amba/... 且有 serial0/1/2，Debian 版为 /axi/... 仅 serial0，chosen 为 earlycon+stdout-path） | `cat /proc/device-tree/aliases/serial0`、`cat /proc/cmdline`、`ls -l /dev/ttyPS*` |

## 15. 附录 D：资料索引

| 文件 | 看哪一页 | 内容 |
|---|---|---|
| `AntMiner_ControlBoard_XC7010_V1.01.pdf` | 第 1 页 | Boot Mode 跳线 + 真值表 |
| 同上 | 第 2 页 | JTAG J10、按键 S1 |
| 同上 | 第 3 页 | 33.33MHz 时钟、PS_POR_B 复位、bank 电压注释 |
| 同上 | 第 4 页 | Enet0 + SD + UART1 + 红绿灯 + 蜂鸣器 + 按键 S2（MIO28–36 EN、MIO39/46/50/52/53 球号也在此页） |
| 同上 | 第 10 页 | NAND 颗粒（MT29F2G08AACWP）与引脚 |
| 同上 | 第 6 页 | PL bank34/35 全部信号、四灯条、风扇 |
| 同上 | 第 11 页 | microSD(J11) + UART(J12) 针序 |
| 同上 | 第 12 页 | 以太网 PHY + 变压器 + RJ45 |
| 同上 | 第 13 页 | 9 组 HashBoard 连接器 |
| 同上 | 第 14 页 | 风扇 6 路 |
| 同上 | 第 15 页 | 12V 输入（J14 3×2、J15/J16 4pin）、D15 电源灯/R158、D16 TVS、各路 DCDC（3A×1/2A×1/1A×3 + TPS51200） |
| [AstraS9.xdc](https://github.com/astranome/Astra_S9_FPGA/blob/main/AstraS9.xdc) | 全文 | 仅覆盖 43 个 MIO 的球号/IOSTANDARD；MIO28–33/39/46/50/52/53 与 PL 脚以原理图 p4/p6 为准 |
| [board.xml](https://github.com/astranome/Astra_S9_FPGA/blob/main/board_files/astra_S9_FPGA/1.0/board.xml)（上游 `board_files/astra_S9_FPGA/1.0/board.xml`） | 全文 | 器件型号、LED 极性声明（其 "Active Low" 声明与 p4 拓扑冲突，见 §10.1） |
| [MT29F2G08ABAGAWP-ITG-Micron.pdf](https://github.com/astranome/Astra_S9_FPGA/blob/main/MT29F2G08ABAGAWP-ITG-Micron.pdf)（上游仓库根目录） | — | NAND 时序/页块结构（2176B/页 = 2048+128 OOB） |
| [Examples/](https://github.com/astranome/Astra_S9_FPGA/tree/main/Examples)（上游目录） | — | HDMI / Uart01 / I2C / SPI / 信号发生器 / PS2 等完整例程，学 PL 从这里改 |
