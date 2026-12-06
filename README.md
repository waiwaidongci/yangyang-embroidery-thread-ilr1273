# 手绣挂幅色线覆面复绣配包

南湾手绣坊的四位挂幅复绣师与一名配线员的纯后端工作流。师傅用点阵照片记同一纹样四种线色覆盖点。不同尺寸不能直接比点数，对着总占比改一个颜色会连带影响其余分量，往年逐条纠补时也容易用错色线包。交接纹样冷暖与组内色平衡坐标、对应色组短缺和按工作台色线格位生成的复绣配包单。

## 目录结构

```text
├── backend/                   构建 FastAPI 服务和后台计算进程
│   ├── migrations/            PostgreSQL 建表脚本，定义用户、数据集、计算任务和审核记录
│   ├── scripts/               装载演示账号和样本数据
│   │   └── seed_demo.py       创建演示用户并导入本项目的样本批次
│   ├── src/                   API 和后台任务共用的 Python 源码
│   │   ├── app.py             FastAPI 应用入口，挂载路由和中间件
│   │   ├── worker.py          后台进程入口，领取并执行队列中的计算任务
│   │   ├── domain/            手绣挂幅色线覆面复绣配包的输入约束、算法和样本生成逻辑
│   │   │   ├── contract.py    定义观测字段、取值范围和计算参数
│   │   │   ├── algorithm.py   实现顺序二分等距对数比编码（ILR）
│   │   │   ├── balances.py    四种线色闭合与三条正交 ILR 轴
│   │   │   ├── spotcheck.py   无放回超几何报警概率、序列裁决与退额规则
│   │   │   ├── sampling.py    spotcheck 的短名同义导出
│   │   │   ├── inspection.py  spotcheck 的抽检词汇同义导出
│   │   │   └── fixture.py     生成演示用的合成观测数据
│   │   ├── tests/             不依赖数据库的领域规则单测（pytest）
│   │   ├── models/            读写 PostgreSQL 中的用户、数据集、任务和审计记录
│   │   ├── routes/            提供登录、数据集导入、任务查询和结果审核接口
│   │   ├── schemas/           校验数据集和计算任务的请求字段
│   │   └── services/          处理数据导入、执行计算，并导出审核通过的结果
│   ├── Dockerfile             构建 API 和后台进程共用的镜像
│   └── requirements.txt       后端 Python 依赖
├── gateway/                   Nginx 入口配置，将 HTTP 请求转发至后端 API
└── docker-compose.yml         配置网关、API、后台进程、PostgreSQL 和 Redis
```

## 本机启动

```bash
cp .env.example .env
python3 -c 'import pathlib,secrets; p=pathlib.Path(".env"); s=p.read_text(); p.write_text(s.replace("replace-with-a-random-string-of-32-or-more-characters",secrets.token_hex(32))); p.chmod(0o600)'
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18322/healthz
curl --fail http://127.0.0.1:18322/api/workflow
```

直接访问 API 使用端口 19322，通过网关使用 18322，PostgreSQL 映射至 17822。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `nanwan-embroidery-motif-board-22.json` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-embroidery-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/embroidery-color-cover-counts` 定位 `nanwan-embroidery-motif-board-22.json`。自有批次通过 `POST /api/embroidery-color-cover-counts` 以名称和 JSON 行导入。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。该结果的 `handoff.review_ids` 列出待复核项。
5. 审核员检查 顺序二分等距对数比编码（ILR） 指标 `holdout_reference_rmse`。门槛为 ≤ 0.15，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 的发布清单，并从同前缀的 `release.csv` 获取观测级或特征级交付。

登录请求样例

```bash
curl --fail http://127.0.0.1:18322/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-embroidery-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 容量约束交接

审批通过后，`GET /api/runs/{id}/release/embroidery-rework-trays?capacity=5` 生成本班次计划。
容量接受 0–500 的整数。容量为 0 时交接项为空，同时保留本批的需求摘要。下游可用返回的输入 SHA-256 定位源批次。

每幅挂幅按四种色线计覆盖点。先按总点数闭合，有零点的颜色用半个覆盖点的等价份额替代，同时等比压缩其余颜色。ILR 的三条正交轴为暖组几何均值与冷组几何均值之比、暖组朱红与赭色之比、冷组靛青与玉绿之比。每种纹样按非留出参考框均值定锚，留一整框核验距离均方根。坐标逆变换把目标转回合法的四份比例，以颜色目标减实际估计备料方向。和每种颜色相对同一几何均值的 CLR 不同，本批三轴各有独立解释，去掉了线性依赖。

15:00 配线员比对纹样留出参考框，15:30 复绣师领取色线托盘。每个名额代表一个待复绣框的补线托盘。整框只取异常最明显的测次，优先覆盖尚少的颜色。托盘上附受影响的比值轴和缺色百分点，复绣师据此展开对应色区。

模拟六种纹样及不同大小拍摄框，共 180 张覆盖单。等比放大非零覆盖次数应保持坐标和还原构成，零覆盖按半点处理。少于四十点或同一纹样少于三个不同参考框时拒绝计算。

## 盲判抽检与判色包退额交接

师傅把复绣照片的盲判封成判色包，对同一纹样**已获批**的三轴色差判定做无放回随机抽检。每位分析员/审核员均可开单与记录，读者只读。新子系统与既有 ILR 流程共用用户、审计与 PostgreSQL/Redis，迁移 `migrations/002_spotcheck.sql` 随启动自动安装；演示种子额外生成 180 个判色包（`PKG-P1-001`…`PKG-P6-030`，每纹样 30 包，三轴坐标来自固定种子的 ILR 评估），全班额度池初始 100。

### 抽检规则与概率口径

每单约定两个数：`draw_count`（抽到第几张，即无放回抽样数 n）与 `error_threshold`（累计判错几张报警，k）。照片按订单种子做确定性随机排列并持久化为 `rng_order`，报警永远按原单排列的位次裁决，与记录到达顺序无关。报警事件等价于 n 张样本中错判数 X≥k，X 服从超几何分布 `Hypergeometric(N, M, n)`。按“错判至多一成”，总体错包数取 `M = floor(0.10·N)`；尾部对 M 单调，故该边界给出“至少报一次”的最大概率。全班合用 `α=0.05`：开单响应与 `risk` 中返回 `max_alarm_probability`、`worst_case_defects`、`within_class_alpha`；`GET /api/spot-check-class` 用 Bonferroni 并集界汇总全班各单风险。示例：N=30、n=3、k=2 时最大报警概率为 0.02019704，满足 5%。

```bash
curl --fail 'http://127.0.0.1:19322/api/spot-check-plans/evaluate?population_size=30&draw_count=3&error_threshold=2' \
  -H "Authorization: Bearer <access_token>"
```

### 接口（主前缀 `/api/spot-check-orders`，并挂载 `spot-checks`、`inspection-orders`、`audit-orders`、`blind-judgment-orders`、`color-judgment-orders`、`judgment-orders` 等同义前缀）

| 方法与路径 | 作用 |
|---|---|
| `POST /api/judgment-packs` | 批量登记判色包（`{"packs":[{code,motif,axes,...}]}`，也接受裸数组；`/api/color-judgment-packs` 同义） |
| `GET /api/judgment-packs?motif=&status=&limit=&offset=` | 分页查包；`GET /api/judgment-packs/{code}` 回读包及其原单 |
| `POST /api/spot-check-orders` | 开单：`motif`、`draw_count`、`error_threshold`，可选 `seed`、`quota_cost`(默认1)、`max_error_rate=0.1`、`family_alpha=0.05`、`run_id`（取已批准 run 的同纹样记录）或 `packs`（随单登记） |
| `GET /api/spot-check-orders` / `GET /api/spot-check-orders/{id}` | 列表 / 回读原单：含 `draws` 位次明细、`alarm`（触发位次与**报警包 code**）、退款状态与事件流 |
| `POST /api/spot-check-orders/{id}/verdicts`（别名 `/draws`、`/inspections`） | 记录判定，支持单条或 `{"results":[{position\|pack_code\|pack_id, wrong, opened_at}]}`；按原单顺序重算累计，首次越阈即固定报警包 |
| `POST /api/judgment-packs/{code}/unseal` | 拆封记录；可带 `occurred_at`，晚到记录仍归因于该包的原单并触发退款重算 |
| `POST /api/judgment-packs/{code}/return` | 单包退回；拆过封的包只能以非原封状态退回 |
| `POST /api/spot-check-orders/{id}/packages/return`（别名 `/returns`） | 批量退包：`{"codes":[...]}` 或 `{"all_packs":true}` |
| `POST /api/spot-check-orders/{id}/cancel`（亦支持 `PUT` 与 `DELETE` 同路径） | 撤单并按退额规则对账 |
| `GET/PUT /api/spot-check-quota`、`POST /api/spot-check-quota/topup` | 全班额度余额、设置与充值（`/api/class-quota` 等同义） |
| `GET /api/spot-check-class` | 全班订单计数、状态分布与合用 5% 的家庭风险汇总 |
| `GET/POST /api/spot-check-plans/evaluate` | 只算概率不开单；请求字段兼容 `total/samples/k` 等别名 |

### 退额与额度规则

- 开单在单个事务内做条件扣额 `UPDATE spotcheck_quota SET balance=balance-cost WHERE id=1 AND balance>=cost`；并发开单时额度不足的请求收到 `409 quota_insufficient`，**额度够才接**，台账 `spotcheck_quota_ledger` 记录 charge/refund/clawback/adjustment/topup。
- 撤单退额的唯一条件是该单已领判色包**全数退回且全部原封未拆**。状态机 `none → pending → refunded/denied/reversed`：撤单时未退齐置 `pending`，之后每次退包/拆封事件都在同一事务内重新对账；任一包裹曾拆封即 `denied`，整单额度照占（哪怕只拆一包）。
- 退款后才到达的拆封记录按原单判定：若发现拆封，自动 `clawback` 扣回已退额度并置 `reversed`，审计与事件流均可在原单回读中查到。
- 原单回读的 `alarm.pack_code`/`alarm.position` 与 `draws[*]` 直接给出“哪一包在第几张报了警”；`/api/audit` 保留 `spotcheck.*` 审计动作。

纯概率与规则函数在 `backend/src/domain/spotcheck.py`（`sampling.py`、`inspection.py` 为同义导出），无数据库依赖的单测见 `backend/tests/test_spotcheck_domain.py`。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束。

| 字段 | 输入范围 |
|---|---|
| `motif` | 类别字符串 |
| `frame` | 类别字符串 |
| `role_name` | 类别字符串 |
| `scarlet_count` | 0–2000 |
| `ochre_count` | 0–2000 |
| `indigo_count` | 0–2000 |
| `jade_count` | 0–2000 |

调优字段为 `balance_limit`。可查阅 `backend/src/domain/algorithm.py` 中的拟合、指标和导出字段。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发使用 Python 3.11.2，容器构建时验证补丁版本。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
