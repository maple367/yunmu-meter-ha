# Yunmu BLE Meter for Home Assistant

非官方、只读的 Home Assistant 自定义集成，通过本地 BLE 读取云木 / 包租婆管家预付费**电表和水表**的剩余量、累计量和估算余额。集成直接运行在 Home Assistant 内（使用 HA 的 `bluetooth` 集成和 bleak），不需要云服务、官方小程序、本机定时任务或外部脚本。

> 不是官方产品。协议来自公开逆向资料，未经验收的型号/固件请先手动验证；本集成只发送固定的只读抄表帧，不提供充值、清零、拉合闸或任意报文写入。

## 功能

- 配置流程：从 `YUNM*` 蓝牙广播发现，或手动输入蓝牙 MAC 地址；选择**电表（kWh）**或**水表（m³）**。
- 每台表一个设备，实体如下：

| 实体 | 类型 | 说明 |
|---|---|---|
| `sensor.yunmu_<power\|water>_remaining` | 剩余量 | 电表 kWh / 水表 m³，`total` 状态类（可增可减） |
| `sensor.yunmu_<power\|water>_total` | 累计量 | `total_increasing`，可用于能源/水务统计 |
| `sensor.yunmu_<power\|water>_balance` | 估算余额 | 剩余量 × 单价（CNY）；单价为 0 时不可用 |
| `sensor.yunmu_<power\|water>_last_read` | 诊断 | 最后成功抄表时间 |
| `sensor.yunmu_<power\|water>_status` | 诊断 | `ok` / `failed` / `pending`；属性含 `last_attempt`、`last_error`、`consecutive_failures` |
| `number.yunmu_<power\|water>_unit_price` | 配置 | 单价（CNY/kWh 或 CNY/m³） |
| `button.yunmu_<power\|water>_read_now` | 按钮 | 立即抄表（与定时抄表串行，10 秒冷却） |

- 默认每 15 分钟抄表一次，可在集成选项里设置 5–120 分钟；一次读取失败后 3 分钟会自动重试，成功后再回到正常间隔。
- 单次失败保留上次成功读数和时间；超过 `max(1 小时, 2 × 抄表间隔)` 没有新读数时，剩余量、累计量和估算余额变为不可用，最后成功时间仍可查看。断电/重启后通过 HA 本地存储恢复上次读数。
- 蓝牙读取在域级别串行执行，避免电表和水表同时连接同一适配器互相干扰。
- XOR 密钥：配置时可留空。留空时先尝试已知密钥，不匹配再按 32 个密钥一批自动扫描（每次抄表尝试一批，找到后写回配置条目）。也可以手动填入 `0xNN`。

## 安装

### HACS（自定义存储库）

1. HACS → 右上角菜单 → 自定义存储库：`https://github.com/maple367/yunmu-meter-ha`，类型 **Integration**。
2. 搜索并下载 **Yunmu BLE Meter**，重启 Home Assistant。

### 手动

把 `custom_components/yunmu_meter` 复制到 HA 配置目录的 `custom_components/yunmu_meter`，重启 Home Assistant。

### 配置

设置 → 设备与服务 → 添加集成 → **Yunmu BLE Meter**，或直接确认发现的 `YUNM*` 设备。选择表类型并可选填写 XOR 密钥。

要求：

- HA 有可用的蓝牙适配器（或支持主动连接的 ESPHome Bluetooth Proxy）。本集成在运行 HA Core 的进程内使用 bleak，不需要 Raspberry Pi 上的额外服务。
- 水表信号通常很弱（约 −85 dBm）。在 Linux 主机上，集成会尽力通过 BlueZ `MGMT_OP_LOAD_CONN_PARAM` 放宽该地址的连接参数（30–50 ms 间隔、16 s supervision timeout），降低 GATT 服务发现阶段断链的概率。这需要 HA 进程/容器有 `CAP_NET_ADMIN`；没有权限时会继续使用适配器默认参数，只影响弱信号水表的成功率。
- 首次自动扫描密钥或水表重试可能需要数分钟；期间状态传感器会显示 `failed` 并保留上一笔有效值。

## 协议与来源

固定只读帧的格式与字段释义来自公开逆向项目：

- [Tenqui-Noir/yunmu-ble-ha](https://github.com/Tenqui-Noir/yunmu-ble-ha)：YM-M4-BE 电表读表帧、每台设备独立 XOR 密钥的讨论。
- [CivetWyan/baozupo-meter](https://github.com/CivetWyan/baozupo-meter)：包租婆管家客户端，含电表和水表 profile 与抓包样例。

GATT 服务 `49535343-fe7d-4ae5-8fa9-9fafd205e455`；write-without-response `49535343-8841-43f4-a8d4-ecbe34729bb3`；notify `49535343-1e4d-4bd9-ba61-23c647249616`。请求帧 `plain = [01, seq, len(body), body..., (0x10+sum)&0xFF, seq ^ tail]`，整帧与每台表的 `tx_key` 异或；响应解出后 `remaining` / `total` 为 `d[7:11]` / `d[11:15]` 的大端 uint32 除以 100。电表 profile：空 body，tail `0x08`，响应 20 字节；水表 profile：body `03 FC`，tail `0xF7`，响应 19 字节。

## 已知限制

- 官方小程序抄表时不要同时使用本集成；同一表计不要同时从多个客户端连接。充值/缴费等重要操作前建议暂时禁用本集成。
- 水表链路弱，偶发超时属正常现象：每次读取最多尝试 4 轮，连续失败时 3 分钟后自动重试，并一直保留上次有效读数。
- 金额是“剩余量 × 你填写的单价”的估算值，不是官方账单余额。
- 已在 Home Assistant Core 2026.12.2、Raspberry Pi（BlueZ 5.66）上对真实电表和水表验证读数；其他型号或固件未验证。

## 开发与测试

```bash
python -m pytest -q
python -m compileall -q custom_components tests
```

`tests/test_protocol.py` 使用合成帧验证请求布局、解码往返与校验/长度/序列/范围错误处理，不包含任何真实表计地址或密钥。

## License

MIT，见 [LICENSE](LICENSE)。
