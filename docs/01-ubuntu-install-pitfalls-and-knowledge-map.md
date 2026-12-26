# Astra S9（Zynq XC7Z010）装 Ubuntu 复盘 · 知识地图 · 上手路线

> 文档性质：最终方案记录 + 面向 CS 背景的硬件/系统知识地图
> 板卡：Antminer S9 控制板改制（Astra S9），SoC = Xilinx Zynq-7000 XC7Z010，内存 512 MB
> **当前状态：✅ 已成功。板子从 TF 卡启动 Ubuntu 20.04，使用厂商默认账号可 SSH 登录（出厂口令不写入本仓库），rootfs 已扩到全卡（32 GB 卡约 29 GB，冻结记录）。配置已冻结。**
> 约束：无 USB-TTL 串口线、无显示器，只能靠网口 + 拔卡读 FAT 做"盲观测"

---

## 一、最终可用方案（冻结版）

启动链全程只有四个环节，任何一环被"优化"错都会连锁失败，所以先把它钉死：

```
BootROM → BOOT.bin(FSBL+bitstream+U-Boot) → uImage(内核) + devicetree.dtb → ext4 rootfs
                                                                              ↓
                                                                    /sbin/init (v7 dash 启动器)
                                                                              ↓
                                                          mount /dev/mmcblk0p1 → /mnt/boot
                                                                              ↓
                                                                    exec main.sh (v26)
                                                                              ↓
                                                          设静态 IP 10.4.2.50 → exec systemd
```

关键设计：**`/usr/sbin/init` 是一个 1263 字节的 dash 脚本（v7 启动器），`main.sh` 放在 FAT 分区里**。这样改网络/改启动行为只需改 FAT 上的一个文本文件，永远不用再碰 ext4。

| 项 | 冻结值 |
|---|---|
| 跳线 JP1–JP4 | `0 / 1 / 0 / 1`（1-2 短接=1，2-3 短接=0；丝印从上到下为 JP4→JP1） |
| `/usr/sbin/init` | v7 dash 启动器，1263 B，inode 128，mode 0755 |
| FAT `main.sh` | v26，852 B，LF 换行；**绝不触碰 `/usr/sbin/init`** |
| 内核 | 原厂 `4.0.0-xilinx`，`uImage` = 3,543,424 B |
| IP | 静态 `10.4.2.50/24`，网关 `10.4.2.2`（PC 侧"以太网"） |
| 凭据 | 厂商镜像出厂默认账号与口令（仅实验室直连，联网前必须改；具体口令值不写入本仓库；仓库脚本不内置口令，走 `BOARD_USER` / `BOARD_PASS` 环境变量） |
| 分区 | p1 FAT32 标签 BOOT（1 MiB 起，255 MiB）；p2 ext4 标签 rootfs（256 MiB 起，全卡） |

`main.sh` v26 的核心逻辑（设 IP → 交给 systemd）：

```sh
#!/bin/sh
LOG=/mnt/boot/myinit.log
exec > "$LOG" 2>&1
hostname astra-s9
ip link set lo up
for d in /sys/class/net/*; do
  n=${d##*/}; [ "$n" = "lo" ] && continue
  ip link set "$n" up
  ip addr add 10.4.2.50/24 dev "$n" 2>/dev/null
  ip route add default via 10.4.2.2 dev "$n" 2>/dev/null
  break
done
sync
exec /lib/systemd/systemd --system --unit=multi-user.target
```

> 这里有个**必须记住的硬约束**：`main.sh` 里绝对不能出现 `rm /usr/sbin/init; ln -s /lib/systemd/systemd /usr/sbin/init` 这类"把 init 换成 systemd"的操作。原因见 3.3。

---

## 二、四个真正吃透的原理

### 2.1 Zynq 启动链：为什么"卡里放对 4 个文件"就能开机

Zynq-7000 上电后的顺序**硬编码在片内 BootROM**，改不了，只能顺着它：

1. **BootROM** 按 boot mode 引脚电平决定从哪启动（SD / NAND / NOR / QSPI / JTAG）——这就是跳线的作用。
2. 选定 SD 后，它在卡的起始区域**扫描启动头**，标志是魔术字 `0xAA995566`（小端字节 `66 55 99 AA`）。
3. **FSBL** 初始化 DDR、把 bitstream 灌进 PL、把 U-Boot 搬进内存并跳转。
4. **U-Boot** 读 FAT 分区里的 `uImage` 与 `devicetree.dtb`，`bootm` 交给 Linux。
5. **内核**按 `bootargs` 里的 `root=/dev/mmcblk0p2 rootfstype=ext4` 挂根，执行 `/sbin/init`。

实测 dump `BOOT.bin` 可看到：

```
0000  FE-FF-FF-EA ...        ← 8 条 ARM 指令 0xEAFFFFFE = "B ."（跳到自己），中断向量表
0020  66-55-99-AA 58-4E-4C-58 ← 启动头！sync=0xAA995566，紧跟 'XNLX'
```

关键细节：**启动头不在文件第 0 字节，而在 0x20**。BootROM 是在一个小窗口里"搜索"魔术字，而不是死板要求偏移 0 —— 所以"MBR + 1 MiB 处 FAT 分区 + 分区里放 BOOT.bin"这种布局才能启动。

三种容器格式：

| 文件 | 本质 | 识别特征 |
|---|---|---|
| `BOOT.bin` | Zynq 启动容器（boot header + FSBL + bitstream + U-Boot） | 0x20 处 `66 55 99 AA` |
| `uImage` | U-Boot 格式内核（64 B 头 + zImage） | magic `0x27051956`，load/ep = `0x00008000` |
| `devicetree.dtb` | 设备树（二进制硬件说明书） | magic `0xD00DFEED` |

`uEnv.txt` 是 **U-Boot 环境变量块**，前 4 字节是 CRC32（本例 `0xD8D4D482`），后面才是 `bootargs=... bootcmd=...`。**不能用记事本改**：改一字节 CRC 就对不上，U-Boot 直接丢弃整块。要用 `mkimage -T script` 重新生成，或在 U-Boot 命令行 `setenv/saveenv`。

```bash
# 看设备树文本
dtc -I dtb -O dts devicetree.dtb -o board.dts
# 会看到 chosen{bootargs=...}、memory@0{reg=<0 0x20000000>}（0x20000000=512MB，对应 mem=500M）、serial@e0001000
```

### 2.2 跳线编码：Zynq 的 boot mode 引脚真值

板上 JP1–JP4 是 4 个 3 针跳线柱，**短路第 1-2 针读作 1，短路第 2-3 针读作 0**。Zynq 用这几个 MIO 引脚的电平组合选启动介质。

- SD 卡启动的真值：**JP1=0, JP2=1, JP3=0, JP4=1**
- 丝印的物理顺序是从上到下 **JP4 → JP1**，所以从上到下看到的短接方式是"右、左、右、左"

这类"引脚电平决定启动介质"的设计在嵌入式里很常见（STM32 的 BOOT0/BOOT1、Allwinner 的 FEL 模式同理）。教训是：**跳线的物理位置和逻辑编号经常不一致，必须对着丝印或原理图确认，不能靠猜**。

### 2.3 init 的三层接力：为什么"改掉 init"会让 main.sh 永久失效

这是本次最值钱的一条原理。Linux 启动到最后一步是内核执行 `/sbin/init`（在合并了 `/usr` 的系统上，`/sbin` 是指向 `/usr/sbin` 的符号链接，实际是同一个文件）。

我们用的是**三层接力**：

```
kernel ──exec──> /usr/sbin/init (v7 dash 脚本) ──exec──> /mnt/boot/main.sh ──exec──> systemd
```

- 内核 `execve("/sbin/init")` 遇到 **shell 脚本**时，`binfmt_script` 机制会读 shebang（`#!/bin/sh`），自动拉起 `/bin/sh` 去执行它。**所以内核可以直接"运行"一个脚本作为 init，不需要它是 ELF。**
- v7 启动器干的活：挂 proc/sys/dev、把 FAT 分区挂到 `/mnt/boot`、如果那儿有 `main.sh` 就 `exec /bin/sh /mnt/boot/main.sh`。

**致命故障模式**：如果 main.sh 里执行了 `rm /usr/sbin/init; ln -s /lib/systemd/systemd /usr/sbin/init`，那么：

1. 当次开机还能跑通（因为 v7 启动器**已经在运行**，并把控制权交给了 main.sh）；
2. 但**磁盘上的 `/usr/sbin/init` 已经被换成了指向 systemd 的符号链接**；
3. **下一次开机**：内核直接 `exec` 到 systemd，**v7 启动器再也不存在了** → `main.sh` 从此不再被执行 → 没人设 IP → ping/SSH 全断。

这个故障特别隐蔽，因为它"成功过一次"，之后所有对 FAT 上 `main.sh` 的修改**都静默失效**（日志永远停在最后一次真正执行的那一版）。判据很简单：**看 FAT 上 `myinit.log` 的时间戳/版本号是否更新**——不更新就说明 main.sh 根本没跑。

**结论**：在 `init → 脚本 → systemd` 这种接力结构里，**中间层（dash 启动器）必须常驻不动**，业务逻辑只能放在末端可热改的位置（FAT 的 main.sh）。

### 2.4 systemd 为什么能在老内核 4.0 上跑

一度怀疑"老内核没开 namespaces，所以 systemd 跑不起来"，于是去自编内核开 `CONFIG_NAMESPACES`/cgroup —— 这条路走不通：新内核的熵池（`crng_init`）在无 RTC、无硬件随机源的板子上推不到 2，OpenSSH 的 `getrandom()` 永久阻塞，sshd 连 KEX 都过不去。

**真相是：老内核上 systemd 完全能跑**。只要它被正常 `exec` 起来（PID 1），`systemctl is-system-running` 能返回 `running`，`ssh.socket` 能按需拉起 ssh 实例。

所以正确解法不是一个更强的内核，而是**修正启动顺序**：先用最小 dash 启动器把网络配好（不依赖 systemd 的单元依赖图），再 `exec systemd`。这样即使 systemd 的某些单元有问题，网络也已经通了，SSH 就能进来排查。

> 附带一条硬件常识：这类板子**没有 RTC**（掉电不记时间），开机时间默认是 1970 或 RTC 芯片的"假时间"。要么靠 NTP/手动 `date -s`，要么用 `fake-hwclock` 这种"关机存、开机读"的土办法，但后者会引入 `Before=sysinit` 的时序依赖，可能拖慢启动——不如放在 main.sh 里直接对时干净。

---

## 三、ext4 微创修复：为什么只写 248 KB 就能救回来

把已经指向 systemd 的 `/usr/sbin/init` 恢复成 v7 脚本，直觉上要重刷整卡（32 GB 卡约 29 GB）。实际上**只写了 61 个 4 KB 块 + 1 个 journal 超级块 ≈ 248 KB**。原理如下。

### 3.1 ext4 删除文件不清数据块

`rm` 一个文件只做三件事：inode 标记为空闲、块位图把数据块标空、目录项删除。**数据块里的字节原封不动留在磁盘上**。所以我们恢复 `/usr/sbin/init`，只需要：

- 把 **inode 表里那个 inode** 改回 v7 脚本的元数据（size=1263、mode=0755、extent 指向原数据块）；
- 把**目录项**的 inode 号指回去；
- 把**块位图 / inode 位图**改回"已分配"；
- 把**超级块**改回 clean。

而那份 v7 脚本的数据本身（block 9247）**一直在卡上**，不需要重写。这就是为什么"差异块"只有几十个、而非整盘。

### 3.2 一致性必须整组恢复

位图、inode 表、目录块、超级块这四者是**互相咬合**的。只改 inode 不改位图，`e2fsck` 会报"块已分配但未被引用"；只改位图不改 inode，会报"inode 引用了空闲块"。所以按"已知干净快照"整组覆盖差异块，是最稳妥的做法——一次性把这一小片区域恢复成某个自洽状态。

### 3.3 journal 重放是个隐形杀手

ext4 有日志（journal），用来保证崩溃后一致性。**未提交的事务会留在 journal 里，下次挂载时内核自动重放**。

这里有个坑：这张卡的 journal 在**物理块 557056（约 2.28 GB 处）**，远在"前 512 MB"之外。如果只修了前 512 MB 的 inode/位图，而 journal 里还躺着旧事务，开机重放就会把位图又改回去，造成不一致（极端情况下把刚修好的东西覆盖掉）。

**正确做法**：把 journal 超级块里的 `s_start` 置 0（表示"无待重放事务"），等于丢弃未提交的尾部事务——回滚到最近一次 checkpoint，这是 ext4 保证自洽的安全点。这一步只要写 **1 个块（4 KB）**。

journal 超级块布局（jbd2，大端）：

| 偏移 | 字段 |
|---:|---|
| 0x00 | `h_magic` = `0xC03B3998` |
| 0x04 | `h_blocktype`（4 = SUPERBLOCK_V2） |
| 0x08 | `h_sequence` |
| 0x0C | `s_blocksize` |
| 0x10 | `s_maxlen` |
| 0x18 | `s_sequence` |
| 0x1C | **`s_start`（0 = 干净）** |

### 3.4 flex_bg：为什么"只 dump 前 512 MB"对 debugfs 不够用

ext4 的 `flex_bg` 特性会把多个块组（block group）的位图/inode 表**打包放在第一个块组里**，以减少寻道。这张卡有 190 万 inode、232 个块组，元数据被拉得很宽，`debugfs` 打开文件系统时会尝试读**所有块组**的位图——其中靠后的块组位图在数百 MB 之外，所以只拿前 512 MB 的镜像去开它会报 `Can't read a block bitmap`。

绕过办法是 `debugfs -c`（catastrophic 只读模式，不读位图，只按 inode 直读），足够做"确认某个文件内容对不对"这类验证。

### 3.5 实操：块级差分写回

整体思路是"三件套"：**读一小段 → 与干净快照逐 4 KB 比对 → 只把不同的块写回**。

```powershell
# 1) 读卡上 ext4 分区的前 512MB（需管理员，原始设备访问）
$fs=[IO.File]::Open('\\.\PHYSICALDRIVE1','Open','Read',([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
$fs.Position=268435456   # ext4 分区起始字节
# ... 分块读到 D:\ext4_now.img ...

# 2) 逐 4KB 与已知干净快照比较，不同的块直接写回物理磁盘同一偏移
#    （C# FileStream + FileOptions.WriteThrough，保证真正落盘）
# 3) 单独把 journal 超级块（块 557056）写成 s_start=0
```

三个必须遵守的工程原则：

1. **认盘保护**：只认 `BusType=USB` 且整卡容量≈29.3 GB 的磁盘（这是 32 GB 卡被 Windows 识别出的**整卡容量阈值**，与 rootfs 扩容后约 29 GB 的分区/已用容量不是同一口径），绝不碰磁盘 0（系统 NVMe）。写错盘是不可逆灾难。
2. **`WriteThrough`**：原始设备写入必须写穿，否则数据停在 Windows 缓存里，拔卡就丢。
3. **验证而非盲信**：写回后重新读回该区间，用 `debugfs -c -R "stat /usr/sbin/init"` 确认 inode 号、size、mode 全对，再上电。

---

## 四、知识地图（分层）

| 层 | 领域 | 具体点 |
|---|---|---|
| 硬件 | 板级电路、电源、连接器 | 12V 供电、RJ45 的 PHY、microSD 卡座、跳线帽选 boot mode、J12 的 UART 排针 |
| 芯片 | SoC 架构 | Zynq-7000 = **PS**（双核 Cortex-A9 + 外设）+ **PL**（FPGA 逻辑），一颗封装两颗芯片 |
| 固件 | 启动链、镜像格式 | BootROM → FSBL → bitstream → U-Boot → kernel → rootfs；BOOT.bin / uImage / DTB / uEnv.txt |
| 存储 | 分区表、文件系统、闪存 | MBR/GPT、FAT32、ext4（超级块/inode/extent/journal/flex_bg）、SD 协议、NAND FTL、坏块、扩容卡 |
| 系统 | Linux 用户态 | init 与 binfmt_script、systemd、namespaces、networkd、sshd、getty、交叉编译、chroot |
| 网络 | 二层/三层 | 链路协商、DHCP 四步、ARP、广播域、静态 IP vs DHCP |
| 主机 | Windows 存储栈 | 物理磁盘 vs 卷、原始设备访问、写缓存、`FlushFileBuffers`、自动挂载锁卷、UAC/sudo |
| 方法论 | 排错工程 | 单一变量、分层隔离、可观测性阶梯、逐字节比对、缓存假象、**改动可回滚** |

---

## 五、基础专题

### 5.1 串口 UART（本板无串口时的"盲观测"替代）

UART 是异步串行，无时钟线，靠约定波特率。一帧 10 bit（1 起始 + 8 数据 + 1 停止，即 **8N1**）：

$$T_{bit}=\frac{1}{115200}\ \text{s}\approx 8.68\ \mu s,\qquad T_{frame}\approx 86.8\ \mu s$$

允许累计误差约 ±2%~3%，超过开始乱码：

$$\varepsilon=\frac{|f_{actual}-f_{target}|}{f_{target}}$$

电平分两类：**TTL/CMOS**（0V=0，3.3V=1，芯片引脚直连，本板 J12 是 3.3V TTL）与 **RS-232**（±3~±15V 反相，老式 DB9，**绝不能直连 TTL**）。USB-TTL 线里的 CH340/CP2102/FT232 就是把 USB 转成 TTL 电平 UART。

接线八个字：**TX 接 RX、RX 接 TX、GND 共地、VCC 不接**。

**没有串口时能用什么判断板子状态**？按可信度从弱到强：

```
网口链路灯 < 网卡收发计数 < ARP 表 < 抓包 < 串口日志
```

链路灯亮只能证明 **PHY 有电、线通**（PHY 是独立模拟电路，和 CPU 有没有跑毫无关系）。真正有信息量的是"网卡是否收到板子发出的包"——有包说明至少跑到网络栈了。

### 5.2 网络：直连为什么拿不到 IP

以太网物理层是 **PHY**（模拟收发、自协商），数字逻辑是 **MAC**（在 SoC 里）。插线后 PHY 用 FLP 脉冲协商速率/双工，现代网口有 **Auto-MDI/MDIX**，直连不需要交叉线。

但**链路通 ≠ 有 IP**。DHCP 是四步广播握手（UDP 67/68）：

| 步骤 | 方向 | 内容 |
|---|---|---|
| DISCOVER | 客户端 → `255.255.255.255` | "有服务器吗？"（源 IP 0.0.0.0） |
| OFFER | 服务器 → 客户端 | "给你 10.4.2.50/24，网关 10.4.2.2" |
| REQUEST | 客户端 → 广播 | "我接受" |
| ACK | 服务器 → 客户端 | "确认，租期 XX" |

**两台机器一根线直连时网段内没有 DHCP 服务器**，双方都拿不到地址。本项目最终选择**静态 IP**（板子 10.4.2.50，PC 10.4.2.2），比跑 DHCP 服务器简单可靠得多。

> 踩坑：第一版 DHCP 服务器绑 `0.0.0.0:67`，把本机 WLAN 的续租包也 ACK 了。教训：服务端要**绑具体网卡地址**并做 MAC 隔离。

### 5.3 Windows 的"磁盘"到底怎么写入

三个不同层的对象，名字很像但完全不是一回事：

| 对象 | 路径 | 能力 |
|---|---|---|
| 物理磁盘 | `\\.\PHYSICALDRIVE1` | 按扇区读写、改分区表；**需管理员** |
| 卷（分区） | `\\.\Volume{GUID}` 或 `E:` | 按扇区读写单个分区；**需管理员** |
| 文件 | `E:\a.txt` | 走文件系统驱动 |

存储栈自下而上：`disk.sys` → `partmgr`（分区枚举）→ `volmgr`（卷管理）→ 文件系统驱动（`fastfat`/`ntfs`）→ 用户态 API。

四个真实坑：

1. **`wsl --mount \\.\PHYSICALDRIVE1 --bare` 报 `0x8007000f`**：该 API 对可移动介质/读卡器支持很差，找不到设备对象。
2. **usbipd 直通看不到 `/dev/sdX`**：WSL2 用微软精简内核，**没编译 `usb-storage`**，设备在 `/sys/bus/usb` 里但永远不会有块设备节点。
3. **"写成功但读回旧数据"**：原始设备写入走 Windows 缓存，`Flush($true)` 在磁盘句柄上不保证下发 `SYNCHRONIZE CACHE`。拔插断电就丢——必须用 `FILE_FLAG_WRITE_THROUGH` / `NO_BUFFERING`。
4. **写到一半 `Access denied (5)`**：MBR 一写进去，`partmgr` 立刻发现新分区、自动挂载并锁卷。解法是**把 MBR（首个 1 MiB）放到最后写**，全程不让系统看见合法分区表。

补充：`diskpart clean` **只清分区表**不擦数据；`automount disable`（`mountvol /N`）能禁掉自动挂载盘符，用完必须 `mountvol /E` 还原。

**还有一层容易忽略的**：Windows 的 `sudo` 要在"设置 → 开发者选项"里手动启用，默认是**禁用**的；`Start-Process -Verb RunAs` 会弹 UAC，需要人工点"是"。所以"以管理员身份写物理磁盘"这一步，在自动化脚本里必须有明确的提权入口。

### 5.4 交叉编译与 rootfs

板子是 **32 位 ARM（armhf，Cortex-A9）**，PC 是 x86-64，指令集不同，不能直接跑 ARM 二进制。三种做法：

1. **qemu-user-static + chroot**（本项目用法）：注册 `binfmt_misc`，内核遇 ARM ELF 自动交给 qemu 解释，于是能在 x86 上 `chroot` 进 ARM 根目录跑 `apt install`。
2. 完整模拟（`qemu-system-arm`）：慢，但能模拟整块板子。
3. 交叉编译工具链（`arm-linux-gnueabihf-gcc`）：适合编单个程序。

rootfs 里必须配好（少一件就"启动了但没反应"）：

| 文件/操作 | 作用 |
|---|---|
| `/etc/fstab`: `/dev/mmcblk0p2 / ext4 defaults 0 1` | 根分区挂载点 |
| `systemctl enable serial-getty@ttyPS0` | 串口登录 shell（配合 `console=ttyPS0,115200n8`） |
| `systemctl enable ssh` + `PermitRootLogin yes` | 有网就能 SSH |
| `/etc/hostname`、root 密码、sudo 用户 | 基本可用性 |

`mem=500M` 强制内核只用 500 MB —— 板子物理 512 MB，留一点给 PL/保留区，Zynq 上很常见。

---

## 六、踩过的坑 ↔ 原理对照

| 现象 | 根因 | 原理 | 后果 |
|---|---|---|---|
| 板子零收包、链路灯亮 | PHY 与 CPU 无关 | 链路层可观测性 ≠ 系统状态 | 误判"板子在跑"，白花时间查网络和跳线，实际内核压根没挂上根 |
| 跳线换了组合还是起不来 | 引脚真值没对准丝印 | 物理编号 ≠ 逻辑编号 | BootROM 没选 SD，跳到别的介质或干等，整机"完全无反应" |
| 改 FAT 上 main.sh 后毫无变化 | 磁盘上的 init 已被换成 systemd，main.sh 不再执行 | init 接力链被中途掐断 | v23/v24/v25 三版修改全部白做，ping/SSH 全断，反复回滚多次才定位到真凶 |
| 自编新内核后 sshd 永久卡住 | 无 RTC/随机源，`crng_init` 推不到 2，`getrandom()` 阻塞 | 熵池初始化条件 | 22 端口能 OPEN 但 KEX 阶段连接被 reset，SSH 永远登不上，新内核路线整体作废、被迫回滚 |
| `wsl --mount --bare` 报 0x8007000f | API 不支持可移动介质 | WSL2 块设备直通限制 | WSL 无法直接改卡，只能走"dump 镜像→改→写回"的绕行路线 |
| usbipd 直通看不到 `/dev/sdX` | WSL 内核无 `usb-storage` | 精简内核裁剪模块 | 直通路线同样堵死，改卡只能在 Windows 侧做原始扇区操作 |
| 写入"成功"但回读旧数据 | 缓存未落盘 | `WRITE_THROUGH` / `SYNCHRONIZE CACHE` | 以为刷好了卡，实际卡里是空/旧数据，上板必 panic；坏卡真相被缓存掩盖了很久 |
| 写到一半 `Access denied (5)` | 分区表出现→系统自动挂载并锁卷 | `partmgr` 自动挂载 | 刷写中途失败，镜像只写一半，卡处于不一致状态，必须重刷 |
| `err=1117`、只有前 ~790 KB 落地 | NAND 坏块/控制器失效 | FTL 与坏块管理 | 第一张卡物理报废，只能等新卡，整个项目停摆数日 |
| 各偏移全 0、无回绕镜像 | 不是扩容卡，是坏卡 | 扩容卡会"折叠"回低地址 | （正面结论）排除"虚标容量"嫌疑，把故障锁定为硬件坏卡，不必再怀疑买错卡 |
| `uEnv.txt` 改了就失效 | 前 4 字节是 CRC32 | U-Boot 环境变量块格式 | bootargs 修改不生效，U-Boot 退回默认环境，可能起不来或参数与预期不符 |
| BOOT.bin 放 FAT 分区里也能启动 | BootROM 在窗口内搜索 `0xAA995566` | 启动头定位机制 | （正面结论）证明"MBR + FAT 分区"布局可行，不必把 BOOT.bin 写进裸扇区 |
| `debugfs` 打不开 512 MB 镜像 | flex_bg 把后段块组位图拉到数百 MB 外 | ext4 元数据布局 | 无法用部分镜像做校验，只能 dump 全量，或用 `debugfs -c` 只读模式绕过 |
| 修复后开机遇 journal 重放又变回去 | journal 在 2.28 GB 处未被覆盖 | jbd2 事务重放 | 修好的 init 可能被重放覆盖、位图不一致，修复前功尽弃，必须额外清 journal |

---

## 七、术语速查

| 词 | 一句话 |
|---|---|
| **PS / PL** | Zynq 里的 ARM 处理器系统 / FPGA 可编程逻辑 |
| **BootROM** | 芯片内固化的第一段代码，决定从哪启动 |
| **FSBL** | 第一段引导，初始化 DDR、加载 bitstream、跳 U-Boot |
| **BOOT.bin** | Zynq 启动容器：boot header + FSBL + bitstream + U-Boot |
| **uImage** | U-Boot 格式内核镜像（64 字节头 + zImage），magic `0x27051956` |
| **DTB / 设备树** | 给内核的硬件描述二进制，magic `0xD00DFEED` |
| **uEnv.txt** | U-Boot 环境变量块（前 4 字节 CRC32，不能用文本编辑器改） |
| **bootargs** | 传给内核的命令行：`root=`、`console=`、`mem=` |
| **binfmt_script** | 内核看到脚本 shebang 时自动拉起解释器的机制（能让脚本当 init） |
| **init / PID 1** | 内核启动的最后一步，所有用户态进程的祖先 |
| **journal / jbd2** | ext4 日志，崩溃后靠重放保证一致性 |
| **`s_start`** | journal 超级块里"待重放事务起点"，0 = 干净 |
| **inode / extent** | 文件的元数据 / 记录数据块位置的结构 |
| **flex_bg** | 把多个块组的位图/inode 表打包放置，减少寻道 |
| **MBR / GPT** | 老/新分区表；MBR 512 字节、末两字节 `55 AA` |
| **ext4 superblock** | 分区内偏移 1024，魔数 `0xEF53` |
| **FTL** | 闪存转换层，逻辑块→物理块映射、管坏块与磨损 |
| **扩容卡** | 固件虚报容量，超出部分静默丢弃/回绕 |
| **UART / TTL / RS-232** | 异步串口 / 3.3V 逻辑电平 / ±12V 反相电平 |
| **8N1** | 8 数据位、无校验、1 停止位 |
| **PHY / MAC** | 以太网模拟收发器 / 数字控制器 |
| **DHCP 四步** | DISCOVER → OFFER → REQUEST → ACK |
| **WRITE_THROUGH / NO_BUFFERING** | 写穿 / 读穿，绕过系统缓存直击设备 |
| **UAC / sudo(Windows)** | 提权确认框 / Win11 自带的命令行提权（默认禁用） |

---

## 八、当前项目文件与设备状态

| 项目 | 状态 |
|---|---|
| `main.sh` / `main_v26.sh` | ✅ v26 冻结版（852 B，LF），板子 FAT 与本地一致 |
| `init_v7.sh` | ✅ ext4 `/usr/sbin/init` 的源文件（1263 B） |
| `grow_rootfs.sh` | ✅ 板端扩容脚本（已执行成功，32 GB 卡 rootfs 扩到约 29 GB） |
| `time_server.py` | PC 侧 TCP 9876 对时服务，**不自启**，需要时手动 `python time_server.py` |
| `dhcp_serve.py` / `http_proxy.py` | 备用服务，均**不自启** |
| `ssh_run.py` / `ssh_probe.py` / `read_fat.ps1` / `assign_letter.ps1` / `eject_card.ps1` | 常用维护脚本 |
| 上游仓库 [Astra_S9_FPGA](https://github.com/astranome/Astra_S9_FPGA) | 板卡资料（原理图 PDF、`Examples/BOOT` 启动文件等），版权材料不随本仓库分发 |
| 跳线 | JP1–JP4 = `0/1/0/1`，已按此接好，保持不动 |
| PC 网络 | "以太网"静态 `10.4.2.2/24`，MAC 已脱敏为保留地址 `02-00-00-00-00-01`（历史提交中的真实 MAC 已全部清除） |
| ⚠️ 禁写 | 磁盘 0 = 系统 NVMe；任何写卡操作前必须确认目标盘是 `BusType=USB` 的读卡器 |

**恢复基准**：目前唯一的可用基准就是**这张已经跑通的 TF 卡本身**（之前的完整卡镜像已按需清理）。

---

## 九、上手路线（按性价比）

**第 0 阶段：补齐工具（几十元）** —— USB-TTL 线（CH340，3.3V）、杜邦线母对母 3 根、一个靠谱读卡器。有了串口，后面所有"盲猜"都变成"看得见"。

**第 1 阶段：串口（半天，收益最大）**

```bash
picocom -b 115200 /dev/ttyUSB0
```
上电观察 FSBL/U-Boot 打印，敲回车进 U-Boot 命令行练这几条，就能"看见"文件系统：

```
mmc info                 # 卡容量、速率
mmc part                 # 分区表
fatls mmc 0:1            # 列 FAT 里的文件
fatload mmc 0:1 0x3000000 uImage
md.b 0x3000000 0x40      # 看 uImage 头（应见 27 05 19 56）
printenv bootargs
```

**第 2 阶段：分区与文件系统（1 天，纯软件，用镜像文件练）**

```bash
dd if=/dev/zero of=t.img bs=1M count=512
parted t.img mklabel msdos
parted t.img mkpart primary fat32 1MiB 64MiB
parted t.img mkpart primary ext4 64MiB 100%
losetup -Pf t.img && lsblk
mkfs.vfat -F32 -n TEST /dev/loop0p1
mount /dev/loop0p1 /mnt && cp 文件 /mnt && umount /mnt
xxd -l 512 t.img          # 亲眼看看 MBR 的 55AA 和分区项
debugfs -R "stat /" /dev/loop0p2   # 直接读 inode，不用 mount
```

**第 3 阶段：启动链（2~3 天）** —— QEMU 模拟一块 ARM 板跑内核；`dtc` 反编译 `devicetree.dtb` 对着原理图看 `serial@`/`memory@`；读 Xilinx **UG585**（Zynq TRM）第 6 章 Boot and Configuration；学 `bootgen -image boot.bif -o BOOT.bin`。

**第 4 阶段：可靠性工程（半天）**

- 铁律：**写完必须逐字节回读**。Windows 用 `h2testw`（写满+校验，专治扩容卡），Linux 用 `f3write/f3read`
- 记三个 Win32 错误码：`5` = 访问被拒（卷被锁）、`1117` = 设备 I/O 错误（硬件）、`87` = 参数无效（对齐/大小不对）
- 大成本写盘前先算账：这次救回 init 只用了 248 KB，而不是重刷约 29 GB（32 GB 卡）

---

## 十、推荐资料

1. **Xilinx UG585《Zynq-7000 TRM》** —— 第 6 章启动、第 13 章 SD、第 19 章 UART。官方免费 PDF。
2. **U-Boot 官方文档** `doc/usage/` —— `mmc`、`fatload`、`bootm`、`env` 各一节。
3. **Device Tree Specification** —— 30 页，读完 `dtc` 反编译就全懂。
4. **ext4 磁盘布局**（kernel doc `Documentation/filesystems/ext4/`）—— 超级块、块组、inode、extent、journal、flex_bg 的实现细节。
5. 实操工具：`h2testw`（Win 验卡）、`f3`（Linux 验卡）、`pktmon`/Wireshark（抓包）、`picocom`（串口）、`debugfs`（不挂载直接读 ext4）。

