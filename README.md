# 檐幕 · 会务无障碍字幕接收设备分配

松桥年度交流会设北、南两个无障碍取机台。工作组需要给明确登记语言与接收方式的与会组分配设备。纸本候位表容易争抢设备、机具转场后沿用旧推荐、取还时签错序号。服务贯通会务区位、领用组同意、设备状态、候位与签收。样例使用虚构团队与机具，时间按会务当天零点后秒数记账。

| 身份 | 操作 |
|---|---|
| admin | 发布会务图、领用签发、签未领取消 |
| operator | 录需求、设备观察、生成推荐、办理取还 |
| viewer | 查会务和设备、候位及预约进展 |

1. 会务领用台读取 CAP-FAIR 和北区 TAKE-3600。
2. TEAM-A 请求两个中文显示接收器，TEAM-B 晚十秒请求三台。
3. 系统按优先档、申请时间与编号生成可解释候位，两组看到同一条顺序。
4. 设备候选考虑区位、电量、模式、语言及历史使用观察，跨机型只在近分时略优。
5. 主管签两台，按同设备号和取件台及时领用。早于时段的实物见证会拒绝。
6. 按实际归还时间记两台，签收状态更新并可审查下一组候选。
7. 下一组值守按实借回执补录样本：签领后按实领机型入样，取最高版、撤回剔除，票数变化重排受影响推荐。

## 运行与验证

```sh
python3 -m app demo
python3 -m unittest discover -s tests -q
python3 -m app seed
python3 -m app call event-map --role viewer --body '{"event":"CAP-FAIR"}'
cp .env.example .env
docker compose up -d --build --wait
```

网关 `POST /session` 用 `role` 和 `password` 换令牌，演示密码为 `admin-demo`、`operator-demo`、`viewer-demo`。 `POST /commands/<command>` 收 JSON 对象并核 JWT。命令列表用 `python3 -m app commands --role admin` 查看。 `/health` 为连通检查。

模型的证据与业务阈值见 [设备评分](docs/caption-reliability.md)，前台操作见 [取还和值守](docs/caption-workflow.md)，命令示例见 [取机台协议](docs/caption-fields.md)。实现只使用 Python 3.11.2 的标准库。SQLite 保存真实状态和审计，事务及唯一键避免并发签重。MIT License。
