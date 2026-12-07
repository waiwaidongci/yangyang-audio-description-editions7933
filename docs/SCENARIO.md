# 带影片剪辑版指纹的口述影像音轨的操作演示

在工程根目录对新库运行 `python3 -m service --db state/demo.sqlite3 demo`。输出逐步列出结构化响应。使用 `python3 -m service actions` 获取其余操作，`recall-edition-tracks` 是一个可单独调用的业务入口。按下表准备前置状态后，再执行该动作。

| 步骤 | 动作 | 核对字段或状态 |
| --- | --- | --- |
| 1 | `stage-edition-tracks` | `accepted`、`quarantined` |
| 2 | `publish-edition-tracks` | `epoch`、`revision` |
| 3 | `reconcile-edition-fingerprint` | `epoch` |
| 4 | `recall-edition-tracks` | `status`、`epoch`、`watermark` |
| 5 | `issue-playout-clearance` | `active`、`commitment_id`、`epoch` |
| 6 | `post-track-takedown` | `watermark` |
| 7 | `inspect-playout-clearance` | `review_required`、`impediments` |
| 8 | `issue-playout-clearance` | HTTP 409 |
| 9 | `recall-edition-tracks` | `status`、`watermark` |
| 10 | `withdraw-playout-clearance` | `active` |
| 11 | `post-track-takedown` | `watermark` |
| 12 | `recall-edition-tracks` | `status`、`watermark` |
