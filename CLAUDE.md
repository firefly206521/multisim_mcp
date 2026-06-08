# Multisim MCP — AI 使用指南

通过 MCP 工具自动化控制 NI Multisim 14.0 进行电路仿真。7 个 MCP 工具覆盖元件搜索、放置、电路检查。

## 前提条件

- Multisim 14.0 必须正在运行
- Admin Worker 必须以管理员身份运行（`python worker.py`）
- 如果工具返回连接错误 → 提醒用户检查 Worker 是否以管理员启动

## 核心铁律

1. **永远先搜索，再放置** — `multisim_search_database` 是放置元件前的第一步，禁止猜测元件名
2. **放置必须带 group** — 默认 "All groups" 范围不索引具体数值（如 10kΩ），不传 group 会搜索失败
3. **Worker 需管理员权限** — 与 Multisim 同权限才能做 UI 自动化

## 放置元件（3 步标准工作流）

```
Step 1: multisim_search_database(query="coupled inductor")  → COUPLED_INDUCTORS (basic/TRANSFORMER)
Step 2: multisim_place_component(search="COUPLED_INDUCTORS", col=0, row=0, group="Basic")
Step 3: 自动记录到最近使用列表
```

## 搜索策略

数据库支持 5 种模糊匹配（按优先级）：
| 输入 | 匹配 | 类型 |
|------|------|------|
| `10k` | `10k` | 精确匹配 |
| `resistor` | `RESISTOR_RATED` | 前缀匹配 |
| `coupled` | `COUPLED_INDUCTORS` | 子串匹配 |
| `coupled inductor` | `COUPLED_INDUCTORS` | Token 匹配 |
| `bjn` | `BJT_NPN_RATED` | 缩略词匹配 |

## 常用元件速查

| 用户想要 | 数据库名 | Group |
|---------|---------|-------|
| 电阻 | RESISTOR_RATED | basic |
| 电容 | CAPACITOR_RATED | basic |
| 电感 | INDUCTOR_RATED | basic |
| 地线 | GROUND | sources |
| 直流电源 | DC_POWER | sources |
| NPN 三极管 | BJT_NPN_RATED | basic |
| PNP 三极管 | BJT_PNP_RATED | basic |
| 二极管 | DIODE_RATED | basic |
| 红色 LED | LED_RED_RATED | basic |
| 运放 | OPAMP_RATED | basic |
| 555 定时器 | 555_TIMER_RATED | basic |
| 耦合电感 | COUPLED_INDUCTORS | basic |
| 变压器 | TS_VIRTUAL | basic |
| 保险丝 | FUSE_RATED | basic |
| 电位器 | POTENTIOMETER_RATED | basic |

## 全部 18 组概览

| 组 | 元件数 | 内容 |
|----|--------|------|
| basic | 13,496 | 电阻、电容、电感、开关、虚拟元件 |
| sources | 150 | 电源、信号源、地线 |
| diodes | 1,367 | 二极管、稳压管、整流桥 |
| transistors | 4,679 | BJT、MOSFET、JFET、IGBT |
| analog | 3,503 | 运放、比较器、ADC/DAC |
| ttl | 1,176 | 74 系列 TTL |
| cmos | 1,111 | 4000 系列 CMOS |
| mcu | — | 单片机 |
| indicators | — | LED、显示屏 |
| power | — | 电源模块、SMPS |
| mixed | — | ADC、DAC、定时器 |
| rf | — | 射频元件 |
| electro_mechanical | — | 电机、继电器 |
| connectors | — | 连接器、排针 |
| misc_digital | — | TIL、VHDL、Verilog |
| advanced_peripherals | — | 键盘、LCD、终端 |
| ni_components | — | NI 硬件模块 |

## 注意事项

- 中文 Windows：组切换用 `Ctrl+字母` 快捷键，不受输入法影响
- `multisim_list_components` 需要电路至少保存过一次（COM API 限制）
- 网格坐标：(0,0) = 画布中心，col 右为正，row 下为正，1 单位 ≈ 150px
- Worker 启动前确保 Multisim 已打开
