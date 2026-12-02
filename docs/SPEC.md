# 广播节目补档索引接口与数据说明

档案台编目员查询地方广播补录音轨时，使用 `POST /api/find-recording`。可以在调用之前查看 `GET /healthz` 和 `GET /routes`。

## 查询契约

```json
{
  "at": 1796176800,
  "request": "replay-normal",
  "query": "找 午间补档",
  "facts": {
    "program": "noon",
    "duration": 140,
    "max_gap": 2,
    "max_loss": 3,
    "copy": true
  },
  "limit": 6
}
```

`request` 是同一身份下的幂等键。`at` 使用 UTC Unix 秒，省略时取当前时间。`limit` 范围为 1 至 20。已验证身份可通过 `follows` 指向自己的上一条请求，查询词「还有呢」会沿用原问题，并读取当前词典、目录与授权。相同请求键不能用于不同的输入。批量查询发送到 `POST /api/find-recording/batch`，请求体为 `{"queries":[...]}`，最多 24 条，整批使用同一个发布版号。

| 请求字段 | JSON 类型 | 示例 |
|---|---|---|
| `program` | 字符串 | `"noon"` |
| `duration` | 整数 | `140` |
| `max_gap` | 整数 | `2` |
| `max_loss` | 整数 | `3` |
| `copy` | 布尔 | `true` |

查询也接受 ` 节目=值`，可直接提供 `program`。同一字段在两处给值时必须一致。

## 写入和发布

| 路由 | 关键字段 | 处理 |
|---|---|---|
| `POST /api/import` | `batch`, `rows` | 暂存待发布记录，返回通过数与隔离行。 |
| `POST /api/publish` | `expected`, `batch` 或 `aliases` | 对发布头做版本比较，生成新快照。 |
| `POST /api/rollback` | `expected`, `target` | 保留持续撤回标记与缩小后的授权范围。 |
| `POST /api/signals` | `event`, `target`, `kind`, `revision`, `at`, `data` | 按目标修订号写入实时事件，重试使用原事件键。 |
| `GET /api/state` | 操作员身份 | 查看版本历史和近期响应汇总。 |

发布响应的 `impact` 下用 `program_coverage` 展示本版业务目录。运行状态的 `traffic.recording_copy` 汇总近期查询中实际出具的结果和拒绝原因。

来源行具有 `key`、`revision`、`label`、`body`、`market`、`group`、`opens`、`closes`、`audience`、`tags` 和领域专用的 `fields`。词典条目包括 `term`、`target`、`locale`、`from`、`until` 与 `priority`。增量撤单只提交 `key`、`revision` 和 `withdraw: true`。时间窗口采用左闭右开。

## 检索与响应

本服务使用 `按字段加权的 BM25F` 文本检索和 `proximity` 辅助路径。每路先确定名次，再加总 `1 / (28 + rank)`。无权限和已停用记录不进入倒排集合。授权变动以当前时间和请求时间中较晚的时间核验，特征观测仍读取请求时点。每个返回结果附业务判定理由、来源和对象修订号。`metrics.considered` 等于 `eligible + withheld`，`rendered` 受结果数量上限约束。

`status=insufficient_evidence` 表示没有可返回的业务结果。常见请求错误包括 `OBJECT_REQUIRED`、`REQUEST_ID_CONFLICT`、`EDITION_ADVANCED`。写请求和读取发布状态要求配置的操作员令牌，匿名查询只能使用读者权限，不能承接其他查询的会话上下文。

## 复测读数与有效电平

`POST /api/signals` 的 `reading` 事件除 `schema` 外可携带复测读数：`level_db`（电平）与 `noise_floor_db`（底噪），取值范围 -100 至 0；携带任一读数时必须给出 `valid_until`（UTC Unix 秒）且不早于观测时刻。读数按目标修订号折叠：上游发布新转制版后旧复测不再生效，记录被停用或授权收窄时同样不参与签发。

裁决把入库电平 `ingest_db` 与未过期复测合成有效电平 `effective_db`：复测权重随剩余有效期线性衰减，临近过期影响减弱；稀疏复测受先验权重约束，不会单独掀动排位；互相矛盾的读数按权重取确定性均值。底噪读数侵蚀可用余量时进一步压低有效电平。有效电平跌破下限的候选以 `LEVEL_DEGRADED` 不予放行，其余候选按有效电平与 -12 dB 目标值的距离排序。每条结果附 `effective_db`、`noise_db` 与 `readings_used`，汇总见 `business_checks.airtime.effective_levels`。
