# Multisim MCP

通过 MCP (Model Context Protocol) 控制 NI Multisim 14.0 进行电路仿真自动化。让 AI 助手能够直接在 Multisim 中放置元件、搜索数据库、读取电路状态。

## 架构

```
Claude Code / MCP Client
       │ stdio
       ▼
  server.py (MCP Server)
       │ HTTP (localhost:9876)
       ▼
  worker.py (Admin Worker)
       │ pywinauto + COM
       ▼
  Multisim 14.0
```

- **server.py** — MCP stdio 服务器，向 AI 暴露工具接口
- **worker.py** — 以管理员权限运行的 HTTP 服务，执行 UI 自动化操作
- **search_index.py** — 38,845 元件的模糊搜索索引

## 快速开始

### 环境要求

- Windows (Multisim 14.0 仅支持 Windows)
- Python 3.12+ (32-bit 推荐)
- NI Multisim 14.0 已安装并激活

### 安装

```bash
pip install -r requirements.txt
```

### 启动

1. **以管理员身份启动 Worker**（必须与 Multisim 同权限）：
   ```bash
   python worker.py
   ```

2. **启动 Multisim 14.0**

3. **配置 MCP 客户端**，在 Claude Code 的 `~/.claude.json` 中添加：
   ```json
   "mcpServers": {
     "multisim": {
       "type": "stdio",
       "command": "python",
       "args": ["path/to/server.py"]
     }
   }
   ```

## MCP 工具列表

| 工具 | 说明 |
|------|------|
| `multisim_search_database` | 模糊搜索 38,845 元件数据库，返回精确名称和所属组 |
| `multisim_place_component` | 放置元件到原理图指定位置 |
| `multisim_list_groups` | 列出全部 18 个元件组 |
| `multisim_list_families` | 查看组内分类 |
| `multisim_recent_components` | 最近使用的 10 个元件 |
| `multisim_status` | 检查 Multisim 连接状态 |
| `multisim_list_components` | 列出当前电路中所有元件 (COM) |

## 使用工作流

### 放置元件（3 步）

```
1. multisim_search_database(query="coupled inductor")
   → COUPLED_INDUCTORS (basic/TRANSFORMER)

2. multisim_place_component(search="COUPLED_INDUCTORS", col=0, row=0, group="Basic")
   → ✓ 放置成功

3. 自动记录到最近使用列表
```

### 搜索支持

| 输入 | 匹配 | 类型 |
|------|------|------|
| `10k` | `10k` | 精确匹配 |
| `resistor` | `RESISTOR_RATED` | 前缀匹配 |
| `coupled` | `COUPLED_INDUCTORS` | 子串匹配 |
| `coupled inductor` | `COUPLED_INDUCTORS` | Token 匹配 |
| `bjn` | `BJT_NPN_RATED` | 缩略词匹配 |

## 元件组概览

| 组 | 元件数 | 主要内容 |
|----|--------|----------|
| basic | 13,496 | 电阻、电容、电感、变压器、开关 |
| sources | 150 | 电源、信号源、地线 |
| diodes | 1,367 | 二极管、稳压管、整流桥 |
| transistors | 4,679 | BJT、MOSFET、JFET、IGBT |
| analog | 3,503 | 运放、比较器、ADC/DAC |
| ttl | 1,176 | 74 系列 TTL 逻辑 |
| cmos | 1,111 | 4000 系列 CMOS 逻辑 |
| 其他 11 组 | 13,363 | 单片机、指示灯、电源模块、RF、连接器等 |

## 数据库

`database/` 目录存放 18 个 JSON 文件，包含从 Multisim Master Database 通过 UI 自动化读取的元件清单（共 38,845 个）。数据格式：

```json
{
  "families": [
    {
      "family": "RESISTOR",
      "count": 2500,
      "components": ["1.0Ω", "1.1Ω", "1.2Ω", ...]
    }
  ]
}
```

## 注意事项

- Worker **必须**以管理员身份运行（需要与 Multisim 同权限才能进行 UI 自动化）
- Worker 启动前确保 Multisim 已打开
- 中文 Windows 用户：组切换使用 `Ctrl+字母` 快捷键，不受输入法影响
- 放置元件时**务必指定 group 参数**，"All groups" 范围下部分具体数值（如 10kΩ）搜索不到

## 商标声明

Multisim 和 NI 是 National Instruments Corporation 的注册商标。本项目是独立的开源工具，与 National Instruments 无关联、未受其认可。

## License

MIT License — 详见 [LICENSE](LICENSE)
