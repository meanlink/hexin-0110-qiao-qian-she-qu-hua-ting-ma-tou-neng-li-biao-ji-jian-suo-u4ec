# 桥签 · 社区划艇码头能力标记检索

杨溪社区联络队出访前会核对坡道、艇型、扶手、水位和测量基准。队员以前要对照旧设施表和不同标尺的照片，容易把未复核的停车或出入口登记当成现状。桥签按同一河段基准筛选水位和已核验设施，附上勘查信息、测次和有效期。

## 本地运行

项目使用 Python 3.11.2 标准库。

```sh
python3 -m unittest
python3 -m app demo
python3 -m app seed
python3 -m app call find-visit-ramps --body '{"reach":"WILLOW-CHANNEL","boat_class":"kayak","required":["handrail"],"as_of":"2026-12-03T10:10:00Z","include_conditional":true,"water_min_mm":1300,"water_max_mm":1400}'
python3 -m app call read-reach-facilities --body '{"reach":"WILLOW-CHANNEL","boat_class":"kayak","required":["handrail"],"as_of":"2026-12-03T10:10:00Z","include_conditional":true,"water_min_mm":1300,"water_max_mm":1400}'
docker compose up --build --wait
```

本机 `python3 -m app api` 默认 8000。Docker 映射见 [.env.example](.env.example)。通过 `POST /session` 登录，以 `POST /commands/操作名` 发送 JSON。演示账号 viewer / viewer-demo、operator / operator-demo、admin / admin-demo，部署时请更换口令和签名密钥。

| 角色 | 使用场景 |
|---|---|
| 队员 | 查找符合艇型、设施及水位的坡道，复看出访提示 |
| 联络员 | 上报现场目击和水位测次，签出有依据的短期出访提示 |
| 河段负责人 | 发布坡道和标尺版本，复核设施证据，撤销过期出访提示 |

在演示中，Lantern Ramp 的扶手已核查，水位与河段基准对齐。Stone Sill Ramp 的主标尺已老化，备用读数可以给出现场复核线索。测站发布校正后，Lantern Ramp 的旧读数在更正测次录入前退出硬条件检索。新的水位区间超出原搜索范围，旧提示需要重新检查。

设施和河段数据均为虚构示例。查询与提示反映标注时点的证据。实际出访仍应核对现场公告、天气和临时限制。未传 `as_of` 的请求用当前 UTC，传 `as_of` 可重放同一天的观察口径。

- [水位与设施核验](docs/field-evidence.md)
- [查询等级与提示记录](docs/visit-advisories.md)
- [河段回读与出访候选清单](docs/candidate-rosters.md)
- [HTTP](docs/http.md)
- [运行](docs/operating.md)
- [持久化](docs/persistence.md)
- [恢复](docs/recovery.md)
- [权限](docs/roles.md)

`domain/` 是业务代码和 SQLite 迁移，`fixtures/` 包含演示证据，`runtime/` 提供命令分发、网关、备份和审计。MIT 许可，见 [LICENSE](LICENSE)。
