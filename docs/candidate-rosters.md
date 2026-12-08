# 河段回读与出访候选清单

值班员按河段一次回读，而不必逐处翻设施表。`read-reach-facilities` 在同一查询时点返回该河段每一条当前坡道的完整画像：

- `facilities.available`：当前裁定为「可用」的已复核能力标记，附报告编号、目击与复核时刻。
- `facilities.pending_witnesses`：已上报但尚未复核的目击，只作线索，永远不能让坡道变成可用。
- `facilities.invalid_witnesses`：不再能作为依据的已复核记录，包括确认缺失（`absent`）、阻塞（`blocked`）、已过期（`witness_expired`）和被更新裁定取代（`superseded`）。
- `facilities.missing`：本次出访所需、却没有当前「可用」裁定的能力，即缺项。
- `usable=false` 时给出 `reason`：艇型不符为 `boat_class_unsupported`，并在 `detail` 里写明请求艇型与该坡道实际支持的艇型；水位不符为 `water_outside_range` 或 `water_range_indeterminate`；另有坡道关闭、限制、无有效目击、标尺异常等原因。

## 冲突裁定

同一能力存在两条互相矛盾的已复核结论时，只有「目击时刻最新」的那条作为当前依据（`ruling=true`）。较旧的一条不会被删除，而是标记为 `superseded` 留在回读和台账里，值班员能同时看到被采信和被取代的记录。待核（未复核）与失效（缺失、阻塞、过期、被取代）的目击都不算可用。

## 候选清单

`candidates` 把所有通过艇型、所需能力和水位硬条件的坡道合成一张出访候选清单，沿用查询等级排序：已核查命中在前，条件命中（仅主标尺无读数或过时时采用同河段备用标尺）在后并标注 `needs_local_confirmation`。水位区间或艇型不符的坡道不进入清单，只在 `ramp_readback` 中说明原因。

`issue-visit-roster` 由联络员及以上角色把当时的候选清单冻结成一份持久凭证（`ROSTER-` 编号），记录每条坡道的版本、标尺证书、测次序号、水位区间和所需能力的报告编号。

- 清单一经发出即固化：之后到达的目击记录不会改写已存清单，也不会改变其编号与内容。非所需能力的晚到目击不影响凭证；所需能力的依据发生变化时，原单保留并转入待重查。
- 水位标尺证书更新后，旧测次按新证书不再成立，原清单保留，查阅时返回 `recheck_required` 且原因为 `water_certificate_replaced`。
- 其余漂移原因包括候选集合变化、坡道版本变化、测次来源变化、所需设施证据变化和有效期截止。
- 后台巡检把需要处理的清单放入 `visit-roster-review-queue`，只登记待重查，绝不重写原始清单。没有任何可用坡道时不产生凭证，仅返回回读结果。

`read-visit-roster` 随时复看清单原文与当前状态；传 `as_of` 可重放历史时点的判断口径。
