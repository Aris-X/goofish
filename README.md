# 闲鱼商品爬虫（GUI + MCP）

一个在本机运行的闲鱼（Goofish）商品工具：用你自己的账号在独立浏览器窗口中完成登录，程序保存登录会话，然后通过本地 Web GUI 搜索商品、查看公开商品详情并导出结果，或通过 MCP 服务完成这些查询、核对多款式价格与库存、筛选卖家评价并按需查看商品图片。

> **使用边界**
>
> 本项目只用于个人学习与对公开商品信息的低频整理。请遵守闲鱼用户协议、robots 规则和适用法律，不要高频抓取、批量转售数据或采集与商品无关的个人信息。项目不接入第三方打码/识图服务，也不支持拼图、点选类验证码的自动识别或批量账号运营；如需关闭滑块自动拖动，可设置 `XIANYU_AUTO_VERIFY=0`。

![GUI 预览](docs/preview.png)

*界面预览：使用模拟数据展示已登录状态与结果卡片，实际数据取决于登录账号和闲鱼返回。*

![商品详情弹层预览](docs/detail-preview.png)

*商品详情弹层预览：使用模拟数据展示图片画廊、价格、参数、卖家公开资料与全部字段入口。*

## 功能

- **浏览器扫码登录**：点击“登录闲鱼”后，Playwright 启动有界面的 Chromium 并打开官方登录页；由你本人扫码或按页面提示登录，程序只负责保存登录后的会话。
- **登录态本地保存**：Cookie、storage state 和浏览器 UA 保存到 `data/session.json`，文件权限为 `0600`。界面和 MCP 工具只展示脱敏后的令牌。
- **本地 Web GUI**：登录状态卡、重新登录/取消/清除会话、Cookie 导入兜底、关键词搜索、排序、价格区间、页码分页（上一页/下一页、省略号、跳页）、商品详情弹层以及 JSON/CSV 导出。
- **商品详情**：点击搜索结果卡片上的“查看详情”，可查看图片画廊、价格与促销、描述、商品参数、服务信息、热度、发布时间和卖家公开资料；未单独排版的公开字段可在“全部可获取字段（JSON）”中查看。
- **详情风控冷却与自动验证**：商品详情触发 `RGV587` 后进入约 10 分钟冷却，冷却期内不再发出详情请求；可在详情弹层点击“在浏览器中验证”，程序会优先自动拖动阿里 `nc` 滑块，成功后保存会话并自动重试。自动验证失败、遇到拼图/点选类验证或超时前，仍可由你本人在浏览器窗口中完成。自动拖动默认启用，可用 `XIANYU_AUTO_VERIFY=0` 关闭。
- **MCP 服务**：提供登录状态、搜索、抓取、详情、款式/SKU、批量详情、商品对比、卖家评价和按需图片共九个工具，支持 stdio 与 Streamable HTTP；搜索结果与详情附带本地计算的统计和字段缺口，不额外发起请求。
- **款式/SKU 价格与库存**：新增只读的 `get_item_skus`，返回每个款式组合的价格、库存和是否有货。标题或主图写“主板”时，降价款可能实际是 CPU 或套装；工具会明确提示标题/主图/标价可能只对应某一款，AI 不应把页面标价直接当成标题物品的价格，也不能因为商品未下架就认为所有款式有货。
- **卖家评价与差评筛选**：MCP 的 `get_seller_reviews` 读取卖家主页公开展示的评价，支持 `all` / `positive` / `negative` 筛选和翻页；不返回评价人昵称、头像或 IP。`negative` 是平台标记的非好评（包括中评/差评），可作为风险线索，但不代表全部交易情况。
- **按需查看商品图片**：详情工具只返回图片 URL 与尺寸等元数据；需要看图时由 AI 主动调用 `get_item_image`，每次只取一张，并以 MCP `ImageContent` 返回给客户端。只有支持图片内容块且具备视觉能力的客户端/模型才能看到画面。
- **跨进程会话同步**：GUI 与 MCP 可以同时运行；会话文件变化后，MCP 会自动重新加载，无需重启。
- **克制的请求策略**：默认每次请求间隔 1.2 秒、串行请求，不并发轰炸接口。
- **清晰的错误提示**：搜索遇到 `RGV587` 等安全校验时仍返回可操作的错误；商品详情则进入冷却并提供带自动验证的浏览器处理入口。

## 工作原理

1. GUI 点击登录后，程序启动官方登录页 `https://www.goofish.com/login`。
2. 检测到登录凭据 `unb`（以及 `cookie2` / `_m_h5_tk`）后，保存浏览器返回的 Cookie 和 storage state。
3. 搜索时加载会话，按闲鱼 PC 网页端同款格式构造 `mtop.taobao.idlemtopsearch.pc.search` 请求；签名使用 Cookie `_m_h5_tk` 的前半段。
4. 接口刷新 `_m_h5_tk` 时自动写回会话并重试签发。
5. 商品详情使用同一套签名与会话调用 `mtop.taobao.idle.pc.detail`；成功结果在进程内缓存 60 秒，减少重复打开同一商品带来的请求。
6. 详情请求触发 `RGV587` 后进入 10 分钟冷却；点击“在浏览器中验证”时，程序用当前会话打开对应商品页，优先自动拖动页面中的阿里 `nc` 滑块，最多尝试 `XIANYU_AUTO_VERIFY_ATTEMPTS` 次。检测到详情接口成功响应后会自动保存会话并清除冷却；自动验证失败时可手动完成并点击“我已完成验证”。
7. 卖家评价调用 `mtop.idle.web.trade.rate.list`，`rateType=0/1/2` 分别对应全部/好评/差评（非好评）；成功结果缓存 120 秒，遇到风控进入独立的 10 分钟冷却，不能通过详情验证弹层恢复。
8. 多款式商品通过只读接口 `mtop.taobao.idle.trade.common.sku.selector` 获取款式分组、各款式的价格和库存；单款式返回明确业务标记时按 `has_multi_sku=false` 处理。成功结果缓存 60 秒；遇到风控进入独立的 10 分钟冷却，不能通过详情验证恢复；不创建订单、不锁定库存。
9. 商品图片只在 AI 主动调用 `get_item_image` 时下载：优先请求阿里 CDN 的 960px 小图，失败时回退到原图；图片请求使用公开 CDN、不携带登录 Cookie，单张上限 8 MB，仅接受 JPEG / PNG / GIF / WebP。
10. GUI 和 MCP 共用同一份会话文件，因此无需在两处重复登录。

当前采集搜索结果列表字段（商品 ID、标题、价格、所在地、标签、主图、链接）、商品详情的公开字段（描述、图片、视频链接、属性、标签、价格与促销、库存/销量、热度、状态、服务信息、发布时间、公开卖家资料等）、多款式商品的款式分组与各 SKU 的价格/库存，以及卖家主页公开展示的评价（评分、内容、时间、角色、标签、图片 URL、追评等）。详情不会返回卖家联系方式、聊天记录、买家信息或内部跟踪参数；评价结果不会返回评价人的昵称、头像或 IP。程序不支持私信/对话，也不提供留言、下单或交易操作；款式查询同样只是读取，不会创建订单。

## 快速开始

环境要求：Python 3.11 及以上（本项目在 Python 3.14 上完成验证），建议使用虚拟环境。

```bash
cd /path/to/闲鱼爬虫

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate

pip install -r requirements.txt
# 中国大陆网络可使用镜像：
# pip install -r requirements.txt -i https://mirrors.aliyun.com/pypi/simple/

python -m playwright install chromium
# 若 Linux 缺少系统库，可改用：python -m playwright install --with-deps chromium

python main.py
```

默认会启动本地服务并尝试打开系统浏览器：

```text
http://127.0.0.1:8765
```

常用启动参数：

```bash
python main.py gui --host 127.0.0.1 --port 8765
python main.py gui --no-browser
```

如果无法写入用户主目录（例如部分容器环境），可以把 Chromium 安装到项目内：

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.browsers" python -m playwright install chromium
```

项目检测到 `.browsers/` 存在时会自动使用它。

## 登录与会话

1. 打开 GUI，点击会话卡片里的 **登录闲鱼**。
2. 程序会弹出一个独立的 Chromium 窗口并打开闲鱼登录页，可用闲鱼 App 扫码或按页面提示登录。
3. 登录成功后页面自动更新状态，浏览器窗口关闭；之后就可以搜索了。
4. 会话过期或想换账号时，点击 **重新登录**；**清除会话** 会删除本地保存的凭据。

会话文件默认位于 `data/session.json`，同时包含你的登录 Cookie 和浏览器 storage state。**不要把它提交到 Git、发给别人或上传到网盘。** 项目已通过 `.gitignore` 忽略 `data/`。

### 无法弹出浏览器时

在服务器、无桌面环境或浏览器启动失败时，可以：

1. 在能正常访问闲鱼的浏览器中登录；
2. 打开开发者工具，切到 Network（网络）面板，刷新页面；
3. 找一个发往 `h5api.m.goofish.com` 的请求，复制请求头里的 `Cookie`；
4. 在 GUI 的 **无法打开浏览器？导入 Cookie** 中粘贴并导入。

导入内容需要包含 `unb`；`cookie2`、`_m_h5_tk` 等字段会一并保存。也支持直接粘贴 Playwright storage state JSON。完整 Cookie 属于敏感凭据，请只在本机使用。

### 遇到安全校验（RGV587）

闲鱼可能对搜索或商品详情请求返回：

```text
RGV587_ERROR::SM::哎哟喂,被挤爆啦,请稍后重试!
```

这属于平台风控。程序默认只会对商品详情验证页中的 `nc` 滑块做有限次自动拖动，不会接入第三方打码服务，也不会自动处理拼图/点选类验证码。处理方式：

- **搜索请求**：在浏览器中按页面提示完成验证，确认账号状态正常，然后降低抓取频率；不要连续快速翻页或并发调用。
- **商品详情**：触发后程序会自动进入约 10 分钟冷却，冷却期内不会再次请求详情。界面显示“详情请求已暂停”，不再提供普通“重试”按钮，以免持续触发。可以等待冷却结束，或在详情弹层点击“在浏览器中验证”：
  1. 程序使用当前保存的会话打开 Chromium 窗口，停在对应商品页。
  2. 程序会在主页面和 iframe 中查找 `#nc_1_n1z` 滑块，生成带加减速与轻微过冲的连续拖动轨迹；默认最多尝试 3 次，每次尝试前会等待页面更新状态，失败后只点击滑块自带的刷新控件，不刷新整个验证页。
  3. 如果页面随后成功加载出商品详情，程序会自动捕获这次响应、保存浏览器中的 Cookie、清除冷却并显示详情；也可以手动点击“我已完成验证”，保存当前会话并重试一次。
  4. 自动验证失败、检测到拼图/点选类验证或未找到可处理滑块时，浏览器窗口会保持打开，界面会提示你手动完成，再点击“我已完成验证”。自动检测等待时间由 `XIANYU_AUTO_VERIFY_WAIT` 控制（默认 20 秒），并非整个验证窗口的超时。
  5. 等待超过 `XIANYU_VERIFY_TIMEOUT`（默认 300 秒）、关闭验证浏览器或点击“取消验证”时，验证会结束；取消和超时不会写回会话。
- **验证状态只在程序内有效**：在普通浏览器中完成验证不会自动同步到程序，因为程序只读取自己保存的 `data/session.json`。要更新程序会话，请使用程序内的“在浏览器中验证”，或按“无法弹出浏览器时”的步骤重新导入 Cookie。
- 如果自动/手动验证后重试仍被平台拒绝，程序会重新进入冷却。不要反复点击或重启进程来绕过风控；等待冷却、降低频率更稳妥。

## GUI 使用

- **关键词**：必填，最长 80 个字符。
- **排序**：综合、最新发布、价格从低到高、价格从高到低、新降价。
- **价格区间**：可选，单位为元；例如最低 1000、最高 6000。最高价不能低于最低价。
- **分页导航**：结果区底部提供与闲鱼搜索页一致的分页栏，包括上一页/下一页、页码、省略号和“到第 N 页”跳转。每页最多 30 条，最多展示 50 页；每次只请求当前页，翻页时会沿用当前的搜索条件。
- **查看详情**：每张结果卡片右上角有“查看详情”。详情弹层包含图片画廊（可切换缩略图）、价格与原价、促销信息、商品描述、参数、服务、热度统计、分类、发布时间、卖家公开资料等；底部可展开“全部可获取字段（JSON）”。支持按 `Esc`、点击右上角按钮或遮罩关闭，并会把焦点还给原按钮。
- **风控冷却与验证**：详情请求被平台拦截时，弹层会显示“详情请求已暂停”和剩余等待时间，并提供“在浏览器中验证”。弹层会显示“正在自动完成人机验证”或失败后的手动处理提示；验证进行中可点击“我已完成验证”或“取消验证”，关闭弹层会自动取消正在进行的验证。验证成功后会自动重新请求一次详情。
- **导出**：结果区右上角可下载 JSON（包含查询参数和导出时间）或 CSV（带 BOM，方便 Excel 打开）。
- 每张商品卡片包含图片、价格、所在地、标题、标签、商品 ID 和闲鱼商品链接；只有点击“查看详情”时才会请求对应商品，搜索时不会预先批量抓详情。

GUI 不再要求手动选择“抓取页数”，而是通过结果下方的分页栏逐页浏览。需要程序化批量抓取时，仍可使用 CLI 的 `--pages` 参数或 MCP 的 `crawl_items` 工具。

## MCP 服务

### 使用前

MCP 服务读取与 GUI 相同的会话文件。**先用 GUI 完成登录**；MCP 自身不会弹出登录窗口。如果 MCP 返回 `not_logged_in`，请检查：

- GUI 是否显示“已登录闲鱼”；
- MCP 客户端启动的进程与 GUI 是否使用同一个 `XIANYU_SESSION_FILE`（默认都是项目的 `data/session.json`）；
- 是否在 GUI 登录之前就已经启动了 MCP —— 正常情况下程序会自动重载会话，不需要重启，但请先确认会话文件已生成。

### stdio 模式（推荐）

在支持 MCP 的客户端里添加如下配置，把路径替换为本机实际路径：

```json
{
  "mcpServers": {
    "xianyu-crawler": {
      "command": "/absolute/path/闲鱼爬虫/.venv/bin/python",
      "args": ["/absolute/path/闲鱼爬虫/main.py", "mcp"],
      "cwd": "/absolute/path/闲鱼爬虫"
    }
  }
}
```

GUI 中的“复制 MCP 客户端配置”按钮会根据当前运行路径生成同样的 JSON，可直接粘贴。

手动启动 stdio 服务（一般由 MCP 客户端拉起，不需要单独运行）：

```bash
python main.py mcp
```

stdio 模式只通过标准输入输出传输 MCP 协议，日志写到标准错误，不会污染协议流。

### Streamable HTTP 模式

```bash
python main.py mcp --transport streamable-http --host 127.0.0.1 --port 8766
```

端点为：

```text
http://127.0.0.1:8766/mcp
```

HTTP 模式默认只监听回环地址，没有额外鉴权。**不要把它直接暴露到公网或不可信网络。**

### 工具

| 工具 | 参数 | 说明 |
| --- | --- | --- |
| `get_login_status` | 无 | 返回是否已登录、用户 ID、脱敏令牌和最近更新时间；未登录时附操作提示。 |
| `search_items` | `keyword`（必填）、`page`、`page_size`、`sort`、`min_price`、`max_price` | 搜索单页。`page` 从 1 开始，`page_size` 为 1–30；响应附带 `insights` 样本统计。 |
| `crawl_items` | `keyword`（必填）、`pages`、`page_size`、`sort`、`min_price`、`max_price`、`max_items` | 连续抓取 1–5 页并去重；`max_items` 默认 50，范围 1–150；统计只针对截断后返回的商品。 |
| `get_item_detail` | `item_id`（必填，数字商品 ID 或商品链接） | 获取单个商品的公开详情与卖家公开资料，响应附带 `insights`。`images` 只有 URL 与尺寸等元数据，不含图片本体。成功结果在进程内缓存 60 秒。 |
| `get_item_skus` | `item_id`（商品 ID 或链接） | 只读获取商品的款式/SKU 选项、每个款式组合的价格和库存；单款式返回 `has_multi_sku=false`。不创建订单、不锁库存。成功结果缓存 60 秒。 |
| `get_item_details` | `item_ids`（1–10 个商品 ID 或链接）、`include_extra`（默认 `false`） | 逐个获取并复用缓存，自动去重；默认省略原始 `extra`。部分失败不中断，遇风控或登录失效立即停止剩余请求。 |
| `compare_items` | `item_ids`（2–5 个商品 ID 或链接） | 逐个获取后并排对比价格、属性和公开字段，并给出不可比提示。价格排行使用页面标价，未核对多款式；需先用 `get_item_skus` 确认具体款式。至少需要两个成功获取的不同商品。 |
| `get_seller_reviews` | `seller_id` 或 `item_id`（至少一个）、`filter`（`all` / `positive` / `negative`，默认 `all`）、`page`（1–100）、`page_size`（1–20） | 获取卖家主页的公开评价列表。传 `item_id` 时会先获取详情以解析 `seller.id`。不返回评价人昵称、头像或 IP。成功结果缓存 120 秒。 |
| `get_item_image` | `item_id`（商品 ID 或链接）、`index`（图片序号，默认 `0`，从 0 开始） | 按需读取一张商品图片，返回文字元数据和 MCP `ImageContent`；每次只取一张。优先 960px 小图，失败回退原图；单张上限 8 MB。 |

`sort` 可选值：`default`（综合）、`newest`（最新发布）、`price_asc`、`price_desc`、`reduce`（新降价）。

成功调用示例（`search_items` / `crawl_items`）：

```json
{
  "ok": true,
  "keyword": "iPhone 15 Pro",
  "page": 1,
  "page_size": 30,
  "pages_fetched": 1,
  "total": 187,
  "has_more": true,
  "items": [
    {
      "id": "910000000000",
      "title": "iPhone 15 Pro 256G 国行",
      "price": 4999.0,
      "price_text": "¥4999",
      "location": "广东 深圳",
      "image_url": "https://img.alicdn.com/...",
      "url": "https://www.goofish.com/item?id=910000000000",
      "category_id": "50023914",
      "tags": ["包邮", "验货宝"]
    }
  ],
  "insights": {
    "based_on": "returned_items",
    "sample_size": 1,
    "truncated": false,
    "price": {
      "used": 1,
      "missing": 0,
      "min": 4999.0,
      "median": 4999.0,
      "max": 4999.0
    },
    "locations": [{"name": "广东 深圳", "count": 1}],
    "tags": [{"name": "包邮", "count": 1}, {"name": "验货宝", "count": 1}],
    "notes": ["统计仅覆盖本次返回的 1 件商品，不代表闲鱼全站或全部搜索结果。"]
  },
  "fetched_at": "2026-01-01T00:00:00Z",
  "elapsed_ms": 840
}
```

`get_item_detail` 成功时把详情放在 `item` 中：

```json
{
  "ok": true,
  "item": {
    "id": "910000000000",
    "title": "iPhone 15 Pro 256G 国行",
    "url": "https://www.goofish.com/item?id=910000000000",
    "price": 4899.0,
    "price_text": "¥4899",
    "original_price": 5999.0,
    "shipping": "0.00",
    "status": "在线",
    "status_text": "在售",
    "condition": "几乎全新",
    "description": "国行正品，支持验货宝。",
    "images": [
      {
        "url": "https://img.alicdn.com/...",
        "is_main": true,
        "width": 1200,
        "height": 900,
        "type": 0,
        "photo_search_url": null
      }
    ],
    "video_url": null,
    "tags": ["验货宝", "包邮", "国行"],
    "attributes": [
      {"name": "成色", "value": "几乎全新", "property_id": "1", "value_id": "2"}
    ],
    "browse_count": 1280,
    "want_count": 36,
    "collect_count": 22,
    "seller": {
      "id": "2200000001",
      "nick": "卖家昵称",
      "good_rate": "99%",
      "badges": [{"text": "实名认证", "image_url": null, "link": null}]
    },
    "extra": {"item": {}, "seller": {}, "response": {}},
    "fetched_at": "2026-01-01T00:00:00Z"
  },
  "insights": {
    "listing_age_days": 12,
    "price": {
      "current": 4899.0,
      "original": 5999.0,
      "saving": 1100.0,
      "saving_percent": 18.34,
      "is_range": false
    },
    "description_chars": 14,
    "image_count": 1,
    "has_video": false,
    "attribute_count": 1,
    "tag_count": 3,
    "missing_fields": [],
    "notes": ["原价为页面展示的参考价，实际价格以当前售价为准。"]
  }
}
```

详情字段还包括 `min_price`、`max_price`、`price_unit`、`price_note`、`promotion_name`、`promotion_desc`、`promotion_tag`、`promotion_price`、`quantity`、`sold_count`、`desc_tag`、`location`、`category_id`、`want_count_unit`、`favor_count`、`interact_favor_count`、`appraisal_title`、`appraisal_description`、`appraisal_benefit`、`created_at` 等；卖家字段还包括 `avatar_url`、`city`、`publish_city`、`signature`、`summary`、`registered_days`、`sold_count`、`item_count`、好评/中评/差评数、回复指标、`last_visit`、`zhima_auth`、`zhima_level`、`credit_badge`。

`extra` 保存页面未单独映射的其余公开字段，分为 `item`、`seller`、`response` 三组；买家信息、联系方式、内部跟踪参数和下单链接会在解析时过滤。

### 款式、价格与库存（SKU）

`get_item_detail` 的 `title`、主图和 `price` 是页面级信息，不等于每个可选款式的实际物品。闲鱼卖家可能在一个链接里用“款式”区分主板、CPU、CPU+主板或不同容量；标题和主图写的是主板时，页面标价可能实际对应 80 元的 CPU 款式，主板款式也可能库存为 0。**仅凭标题、主图和详情标价无法判断**，需要调用只读的 `get_item_skus`。

`get_item_skus` 只读取款式选择器，不创建订单、不锁库存。多款式成功结果示例（省略部分字段）：

```json
{
  "ok": true,
  "item_id": "910000000000",
  "has_multi_sku": true,
  "variant_count": 3,
  "specifications": [
    {
      "name": "款式",
      "options": [
        {"id": "opt-cpu", "value": "酷睿I5-4570"},
        {"id": "opt-board", "value": "技嘉B85M-D3H"},
        {"id": "opt-combo", "value": "CPU+主板"}
      ]
    }
  ],
  "variants": [
    {
      "sku_id": "sku-cpu",
      "options": {"款式": "酷睿I5-4570"},
      "price": 80.0,
      "price_text": "¥80",
      "stock": 2,
      "available": true
    },
    {
      "sku_id": "sku-board",
      "options": {"款式": "技嘉B85M-D3H"},
      "price": 120.0,
      "price_text": "¥120",
      "stock": 0,
      "available": false
    },
    {
      "sku_id": "sku-combo",
      "options": {"款式": "CPU+主板"},
      "price": 199.0,
      "price_text": "¥199",
      "stock": 1,
      "available": true
    }
  ],
  "default_sku_id": "sku-cpu",
  "available_count": 2,
  "out_of_stock_count": 1,
  "unknown_stock_count": 0,
  "quantity_adjust": false,
  "notes": ["页面标题、主图和标价可能只对应其中某一款，不能仅凭标题判断价格对应的具体物品。"]
}
```

- `specifications` 是页面的款式分组和可选项；`variants[].options` 是该 SKU 对应的选择，例如 `款式=酷睿I5-4570`。
- `variants[].price` 是该款式的价格；`stock` 是库存；`available=true` 表示有库存，`false` 表示库存为 0，`null` 表示接口未给出可识别库存。`available_count`、`out_of_stock_count`、`unknown_stock_count` 汇总这些状态。
- `default_sku_id` 是页面中第一个有库存的款式，不是用户最终选择；`quantity_adjust=false` 时平台提示每次最多购买 1 件。`notes` 会说明款式差异、库存为 0 和价格区间等风险。
- 单款式商品返回 `ok=true`、`has_multi_sku=false`、空的 `variants` 和说明，不是错误。接口解析失败不会被当成“单款式”。
- **AI 使用规则**：当标题/主图描述某一物品（如主板），而款式可能包含 CPU、主板、套装，或需要确认实际价格/库存时，必须先调用 `get_item_skus`，并以对应 `variants` 的 `price` 和 `stock` 为准。不能把标题价格当作所有款式价格，也不能因为商品整体未下架就认为某个具体款式有货。
- 搜索结果和详情 `insights.notes` 会提示标题/主图/标价可能只对应某一款；`compare_items` 的价格排行使用页面标价、未核对 SKU，比较具体款式前需先查款式。搜索/详情/对比中的这些提示是通用的款式不确定性警告，不表示每个商品都有多款式。
- 成功结果缓存 60 秒；遇到 `risk_cooldown` 时等待冷却结束，不要反复重试。该冷却与详情验证无关。

### 洞察与对比

`insights` 是由已获取数据在本地计算的，不会额外请求闲鱼：

- `search_items` / `crawl_items` 的价格统计只使用单值正数价格，缺失和零价分别计数；少于 4 个有效价格时不计算异常值边界。地点和标签只列出频次最高的 5 项，其余数量放在 `*_other`。
- `get_item_detail` 的发布天数按页面发布时间计算；原价只作页面参考价；`missing_fields` 列出描述、图片、属性、价格或卖家指标等缺口，不构成质量评分。
- 统计只描述当前样本，不推断全站行情；分类、成色或价格单位不一致时，不跨口径比较。

`get_item_details` 适合查看一批搜索候选。它按顺序请求，支持去重和 60 秒缓存；默认返回完整的结构化详情但省略原始 `extra`，需要时传 `include_extra=true`。结果结构：

```json
{
  "ok": true,
  "requested": 3,
  "returned": 2,
  "items": [
    {"item": {"id": "910000000000", "...": "..."}, "insights": {}}
  ],
  "failures": [
    {"item_id": "99999999999", "error": {"code": "item_not_found", "message": "..."}}
  ],
  "stopped": null
}
```

遇到 `risk_cooldown`、`risk_control`、`not_logged_in` 或 `session_expired` 时，`stopped` 会给出原因和 `remaining_ids`，剩余商品不会被请求。即使已有成功结果也应按提示等待或让用户在 GUI 中完成验证，不要再次批量重试。

`compare_items` 返回每个商品的 `item` / `insights` 和 `comparison`：单值价格排名与价差、属性并集及 `shared` / `differing` / `partial` 分类、成色和卖家等字段的并排值，以及 `caveats`。区间价格、缺失价格或零价不参与排名；分类、成色不一致时会提示不能直接比较。工具只给客观差异，不判断真伪、好坏或是否值得购买。

### 卖家评价

`get_seller_reviews` 读取卖家主页公开展示的评价列表。优先传入 `get_item_detail` 返回的 `item.seller.id`；如果只有商品 ID 或链接，也可以只传 `item_id`，工具会额外请求一次详情来解析卖家 ID，并在结果中用 `resolved_from` 说明来源。`filter` 映射到接口的 `rateType`：

- `all` → `0`，全部可见评价；
- `positive` → `1`，好评；
- `negative` → `2`，平台标记的非好评（可能包含中评/差评）。

每页最多 20 条，`page` 为 1–100。成功结果的 `reviews` 每条包含 `id`、`rating`（`positive` / `negative` / `unknown`）、`rate_code`、`content`、`created_at`、`role`、`tags`、`images`、`item_id`、`dimensions`、`append_reviews` 和 `follow_up`；另有 `total`（当前筛选下平台给出的总数）、`returned`（本页实际返回条数）、`has_more` 和 `tabs`（页面可见的“全部/好评/有图/来自买家”等页签及数量）。示例（已省略部分字段）：

```json
{
  "ok": true,
  "seller_id": "2200000001",
  "resolved_from": "seller_id",
  "filter": "negative",
  "page": 1,
  "page_size": 20,
  "total": 3,
  "returned": 2,
  "has_more": false,
  "reviews": [
    {
      "id": "review-1",
      "rating": "negative",
      "rate_code": 0,
      "content": "描述与实物有差异",
      "created_at": "2026-01-01 10:00:00",
      "role": "buyer",
      "tags": ["买家"],
      "images": ["https://img.alicdn.com/..."],
      "dimensions": [{"tag": "描述相符", "description": "较差"}],
      "append_reviews": [],
      "follow_up": null
    }
  ],
  "tabs": [{"name": "全部", "type": 0, "count": null}],
  "fetched_at": "2026-01-01T00:00:00Z",
  "elapsed_ms": 320
}
```

- `role=buyer` 表示买家给卖家的评价，`role=seller` 表示卖家给买家的评价；它由评价标签推断，无法判断时为 `null`。列表可能同时包含这两种角色，需要只关注买家对卖家的评价时请按 `role=buyer` 再筛选。
- 评价结果不返回评价人昵称、头像或 IP。`tabs` 仅用于说明页面可见的页签及数量，本工具固定支持 `all` / `positive` / `negative`，不会额外请求“有图”“来自买家”等页签。
- 成功结果在进程内缓存 120 秒。评价接口遇到 `RGV587` 时进入独立的 10 分钟冷却（`risk_cooldown`）；冷却期内不要反复调用，通常只能等待，不能通过 GUI 的详情验证弹层恢复。
- 平台可能折叠、隐藏或限制展示评价。`total` 与 `returned` 可能不同，差评筛选也可能少于卖家资料里的历史差评计数；这些指标只能作为线索，不能单独用来判断卖家是否可靠。

### 按需查看商品图片

`get_item_detail`、`get_item_details` 和 `compare_items` 只返回 `images` 中的 URL、宽高、是否主图等元数据，不返回图片本体，避免普通详情查询占用大量上下文。

只有用户明确要求查看某张图片，或确实需要视觉信息（例如成色、瑕疵、款式）时，AI 才应调用 `get_item_image`，并且每次只传一个 `index`、只取一张。不要在一次详情后自动遍历所有图片。成功时工具返回两个 MCP 内容块：

1. `TextContent`：JSON 元数据，含 `ok`、`item_id`、`title`、`index`、`image_count`、`image_url`、`fetch_url`、`mime_type`、`bytes`、`resized` 和提示语；
2. `ImageContent`：一张图片的 base64 数据。

客户端和模型需要支持 MCP 图片内容块并具备视觉能力，才能真正“看到”图片；否则只能读到文字元数据，AI 不应声称已经看过画面。图片优先从阿里 CDN 请求 960px 小图，失败时回退原图，并接受 JPEG / PNG / GIF / WebP，单张上限 8 MB。`fetch_url` 是实际使用的地址，`resized=true` 表示使用了小图变体。图片请求不携带登录 Cookie。

如果详情还没有缓存，`get_item_image` 会先获取详情，因此可能触发详情侧的风控冷却；这种冷却仍可在 GUI 详情弹层中完成浏览器验证。图片地址失效、格式不支持或超过大小限制时返回 `image_error`，可提示用户在闲鱼商品页直接查看。

失败调用统一返回：

```json
{
  "ok": false,
  "error": {
    "code": "not_logged_in",
    "message": "尚未登录闲鱼。请先在 GUI 中登录，或导入有效的登录 Cookie。"
  }
}
```

常见错误码：`not_logged_in`、`session_expired`、`risk_control`、`risk_cooldown`、`invalid_argument`、`item_not_found`、`insufficient_items`、`network_error`、`api_error`、`image_error`。`item_not_found` 表示商品不存在或已删除；`insufficient_items` 表示对比时成功获取的不同商品不足两个；`risk_control` 表示被平台安全校验拦截；`risk_cooldown` 表示详情、款式选择或卖家评价接口处于风控冷却。详情冷却可提示用户在 GUI 的详情弹层中点击“在浏览器中验证”（会先尝试自动处理滑块），款式与评价冷却只能等待、不能通过详情验证恢复；都不要在冷却期内反复调用。`image_error` 表示图片下载失败、格式不受支持或超过大小限制。

### MCP 客户端接入建议

在给 AI 客户端的指令里可以这样写：

> 使用 `xianyu-crawler` 的 `search_items` 搜索我指定的关键词，优先按价格从低到高排序，并把商品标题、价格、所在地和商品链接列出来。需要更多结果时使用 `crawl_items`；先根据搜索结果的 `insights` 了解当前样本的价格分布，但不要把它当作全站行情。挑选候选后调用 `get_item_details` 批量查看描述、图片链接、参数和卖家公开资料，默认省略 `extra`；如果标题/主图描述某一物品但可能存在 CPU、主板、套装等不同款式，或需要确认实际价格/库存，必须调用 `get_item_skus`，以每个款式的 `price` 和 `stock` 为准，不能把页面标价当成标题物品的价格，也不能认为商品未下架就所有款式都有货。对最终 2–5 个候选使用 `compare_items`，区分共同值、差异和缺失数据，不要把“是区间或缺少价格”当成便宜；其价格排行只使用页面标价，未核对 SKU。想了解卖家口碑时调用 `get_seller_reviews`，可用 `filter=negative` 查看非好评，但要说明列表可能同时含买家与卖家角色，且平台可能隐藏或折叠评价，不能仅凭数量下结论。需要查看商品图片时，只有我明确要求查看某张图片或确实需要视觉信息时才调用 `get_item_image`，每次一张，不要自动遍历全部图片；如果客户端不支持或模型看不到图片内容，请直接说明。不要把搜索列表字段当作详情，也不要根据缺失字段推断质量。工具会按顺序请求并在风控时停止；详情冷却可提示我回到 GUI 完成平台验证，款式与评价冷却只能等待，遇到 `risk_control` 或 `risk_cooldown` 都不要在冷却期内反复重试。

## 命令行

```bash
python main.py status
python main.py login
python main.py search "iPhone 15 Pro" --pages 2 --sort price_asc --min-price 2000 --max-price 6000
python main.py search "机械键盘" --json
python main.py detail 910000000000
python main.py detail "https://www.goofish.com/item?id=910000000000" --json
python main.py mcp
```

- `status`：显示登录状态、用户 ID 和脱敏令牌。
- `login`：不启动 GUI，直接弹出浏览器等待登录；`--timeout 秒数` 可设置等待时间。
- `search`：在终端输出搜索结果，`--json` 输出完整 JSON；无登录态时会给出明确错误。
- `detail`：获取单个商品的公开详情，参数可以是商品 ID 或商品链接；`--json` 输出全部字段，包括 `extra`。
- `mcp`：启动 MCP 服务。

`search` 和 `detail` 在无登录态时无法工作，这是有意设计，避免在未授权状态下尝试抓取。

## 配置

复制 `.env.example` 为 `.env` 后按需修改，或直接使用环境变量。`.env` 已被 `.gitignore` 忽略。

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `XIANYU_HOST` | `127.0.0.1` | GUI 监听地址。不要随意改为 `0.0.0.0`。 |
| `XIANYU_PORT` | `8765` | GUI 端口。 |
| `XIANYU_DATA_DIR` | `./data` | 数据目录。 |
| `XIANYU_SESSION_FILE` | `<项目>/data/session.json` | 登录会话文件。GUI 与 MCP 必须使用同一个值。 |
| `XIANYU_LOGIN_TIMEOUT` | `300` | 等待浏览器登录的秒数。 |
| `XIANYU_VERIFY_TIMEOUT` | `300` | 等待浏览器验证完成的秒数；超时不会保存会话。 |
| `XIANYU_AUTO_VERIFY` | `1` | 是否在详情验证窗口中自动拖动 `nc` 滑块；设为 `0` 关闭。 |
| `XIANYU_AUTO_VERIFY_ATTEMPTS` | `3` | 自动拖动滑块的最大尝试次数。 |
| `XIANYU_AUTO_VERIFY_WAIT` | `20` | 打开验证页后检测并自动处理滑块的等待秒数。 |
| `XIANYU_VERIFY_HEADLESS` | `0` | 设为 `1` 时验证窗口无头运行；无头环境更难手动兜底，且更容易被平台拒绝。 |
| `XIANYU_REQUEST_TIMEOUT` | `25` | 单次接口请求超时（秒）。 |
| `XIANYU_REQUEST_DELAY` | `1.2` | 相邻请求的最小间隔（秒）；不建议调低。 |
| `XIANYU_VERIFY_SSL` | `1` | 设为 `0` 时关闭 HTTPS 证书校验（仅限本机调试，不建议）。 |
| `XIANYU_MCP_HOST` | `127.0.0.1` | MCP HTTP 监听地址。 |
| `XIANYU_MCP_PORT` | `8766` | MCP HTTP 端口。 |
| `XIANYU_USER_AGENT` | 自动 | 保留给高级用户覆盖请求 UA；通常不需要设置。 |

如果自定义了 `XIANYU_SESSION_FILE`，请确保 MCP 客户端启动的进程也能读到同一个环境变量或项目 `.env`。

## 项目结构

```text
.
├── main.py                       # 入口
├── xianyu_crawler/
│   ├── auth.py                   # Playwright 登录窗口与会话捕获
│   ├── analysis.py               # 样本统计、详情洞察与多商品对比（纯本地计算）
│   ├── captcha.py                # 阿里 nc 滑块的自动拖动
│   ├── cli.py                    # 命令行入口
│   ├── client.py                 # mtop 签名、搜索/详情/款式/评价请求与错误分类
│   ├── config.py                 # 路径与环境变量
│   ├── exceptions.py             # 稳定错误码
│   ├── images.py                 # 按需下载、大小校验与图片格式识别
│   ├── mcp_server.py             # MCP 工具与 stdio / HTTP 运行
│   ├── models.py                 # Pydantic 数据模型与参数校验
│   ├── parser.py                 # 请求体构造与搜索/详情/款式/评价响应解析
│   ├── service.py                # 多页聚合、去重、串行抓取、详情/款式/评价缓存与风控冷却
│   ├── session_store.py          # 会话文件读写与跨进程自动重载
│   ├── verification.py           # 浏览器验证窗口、自动验证与响应捕获
│   ├── web.py                    # FastAPI 路由与静态资源
│   └── static/                   # 无构建步骤的 GUI 页面
├── tests/                        # 不依赖真实账号的自动化测试
├── docs/preview.png              # 界面预览（模拟数据）
├── docs/detail-preview.png       # 商品详情弹层预览（模拟数据）
├── data/                         # 运行时生成，已被 .gitignore 忽略
├── requirements.txt
├── requirements-dev.txt
└── pyproject.toml
```

## 开发与测试

```bash
pip install -r requirements-dev.txt
python -m pytest -q
ruff check .
node --check xianyu_crawler/static/app.js
```

测试覆盖：

- mtop 搜索/详情/款式/评价请求体构造、签名与响应解析，包括详情 `extra` 的公开字段保留与敏感字段过滤，以及评价人昵称、头像、IP 的过滤；
- `_m_h5_tk` 过期刷新、令牌回写、风险校验与会话失效分类；
- 会话文件权限、Cookie 导入、跨进程自动重载；
- 多页聚合、去重与页数上限；
- 商品详情 URL/ID 归一化、60 秒缓存、未登录/商品不存在/风控错误映射、风控冷却与冷却清除；评价筛选、评价缓存与独立冷却；
- 款式选择器：多款式解析、款式分组到选项的映射、各款式价格/库存/默认款、单款式业务错误、缓存与独立冷却；
- 商品图片下载：优先 960px 变体、回退原图、大小限制、格式识别与不支持内容拒绝；
- 滑块自动拖动：轨迹连续性与过冲、主页面及 iframe 中的 `nc` 滑块、本地模拟滑块的成功拖动；
- 浏览器验证管理器：响应判定、状态机、真实 Chromium 对本地页面的自动成功、自动失败后人工完成、取消/超时、验证响应捕获与会话保存；
- 登录与验证窗口使用不暴露 `navigator.webdriver` 的 Chromium 启动参数；
- GUI 状态/校验/导入/退出、分页搜索、详情与验证 API；
- MCP 工具列表、未登录错误、搜索/抓取/详情结果、批量去重与缓存、部分失败继续、风控停止、价格与属性对比、卖家评价筛选、款式/SKU 结果、详情仅返回图片元数据与按需图片内容块；
- 统计与对比计算：缺失/零价、分位数、样本不足、属性差异、不可比提示；
- 浏览器登录检测条件与登录状态管理。

登录窗口和真实账号的搜索/详情仍依赖平台返回与人工登录，因此不在自动化测试范围内。浏览器验证的自动化测试使用本地模拟页面与无头 Chromium，覆盖主页面/iframe 滑块自动拖动、自动捕获成功响应、自动失败后人工完成、手动完成、取消和超时；它不代表真实闲鱼一定放行，也不替代真实账号下的验证。浏览器登录页的打开、登录窗口的启动/取消，以及 MCP 的 stdio/HTTP 传输均做过手工冒烟验证。实际搜索和详情依赖你的账号登录态，也受闲鱼风控策略影响。GUI 搜索与详情弹层使用模拟数据做过桌面端与移动端浏览器验收，覆盖加载、图片切换、全部字段 JSON、关闭方式、错误重试、登录提示，以及风控冷却、自动/人工验证的启动/取消/手动完成、验证中关闭弹层自动取消、轮询停止与移动端布局。

## 故障排查

**登录窗口没有出现**

- 确认本机有图形桌面环境并能打开普通窗口。
- 无桌面环境时使用“导入 Cookie”。
- 提示找不到 Chromium 时运行 `python -m playwright install chromium`。
- 主目录只读时把 Chromium 安装到项目的 `.browsers/`（见“快速开始”）。

**点击登录后状态一直是“等待扫码登录”**

- 检查弹出的浏览器窗口是否在后台，切换到该窗口完成扫码。
- 二维码过期时刷新页面重试。
- 等待超过 `XIANYU_LOGIN_TIMEOUT` 会超时，可重新点击登录。

**搜索或商品详情提示 RGV587 / 需要验证**

- 这是平台风控，按“遇到安全校验（RGV587）”处理；不要高频重试。
- 降低抓取页数和频率，不要并发调用搜索。
- 搜索正常但商品详情提示 `RGV587`：详情接口会进入冷却并隐藏普通“重试”。等待冷却结束后再试，或在详情弹层点击“在浏览器中验证”。
- 验证浏览器没有出现：确认本机有图形桌面环境；无桌面环境可使用“导入 Cookie”。提示找不到 Chromium 时运行 `python -m playwright install chromium`。
- 自动验证失败 / 停在“请在浏览器中手动完成”：界面会保留校验窗口，直接在其中完成平台提示的验证，再点击“我已完成验证”。如果识别到的是拼图/点选验证，程序会主动放弃自动拖动；可把 `XIANYU_AUTO_VERIFY=0` 关闭自动验证后只走人工流程。
- 自动拖动一直失败：可能是账号/IP 处于风控状态、页面结构变化或平台校验环境受限。请停止连续重试，等待一段时间，降低频率；也可以关闭自动验证后人工完成。Playwright 默认会暴露 `navigator.webdriver`，登录与验证窗口已通过 Chromium 启动参数移除该标记，但平台仍可能拒绝自动化环境。
- 等待验证超时（`XIANYU_VERIFY_TIMEOUT`）后可重新发起；取消、超时或关闭验证窗口不会写回会话。
- 手动点击“我已完成验证”后仍提示校验：说明平台尚未放行。不要连续点击或重启进程来绕过冷却，先降低频率、等待冷却，或稍后重新登录并再次验证。
- 在普通浏览器中完成验证不会自动同步给程序；请使用程序内的“在浏览器中验证”（程序会先尝试自动拖动），或通过“导入 Cookie”更新会话。
- 不要连续点击“重试”，也不要反复重启服务，以免进一步触发风控。

**MCP 一直提示未登录**

- 先通过 GUI 登录。
- 确认 MCP 客户端和 GUI 使用同一个 `XIANYU_SESSION_FILE`。
- 自定义数据目录或会话路径时，把环境变量同时传给 MCP 客户端。

**解析不到预期字段**

- 闲鱼网页端接口可能调整。可在 `xianyu_crawler/parser.py` 的搜索卡片或详情解析函数中适配字段，并补充对应测试。
- 详情弹层的“全部可获取字段（JSON）”包含所有公开字段；如果页面有数据但结构化区域缺少某个值，可直接检查该 JSON，确认是解析映射遗漏还是接口本身未返回。
- GUI 返回“非 JSON 内容”通常意味着触发了安全校验或页面结构变化，先重新登录并降低频率。

## 已知限制

- 使用的是闲鱼 PC 网页端接口，不是官方开放平台 API；接口和字段可能随时变化，平台也可能对账号或 IP 做风控。
- 只采集搜索结果、商品详情、公开款式和卖家主页公开展示的信息；不获取联系方式、聊天记录、买家数据，不发送消息、不实现私信/对话、不进行任何交易操作。卖家资料与评价是否出现、出现多少取决于平台返回。
- `get_item_skus` 依赖闲鱼商品页的只读款式选择器；它不创建订单、不锁库存。库存和价格最多缓存 60 秒，平台可能隐藏或未返回某些款式/库存。单看详情标题、主图和标价无法判断多款式商品的对应关系，必须查看各款式的返回数据，且仍以购买/结算页面为准。
- 卖家评价的可见范围、折叠规则和总数由平台决定，`negative` 只对应接口的 `rateType=2`，不能保证覆盖所有历史差评；结果也不包含评价人身份信息。列表可能同时含卖家和买家角色，判断前需看 `role`。
- `get_item_image` 会把图片数据返回给 MCP 客户端。客户端需支持图片内容块且模型具备视觉能力，否则无法看到画面；小图变体可能有压缩或裁剪，`image_error` 表示下载、格式或大小限制问题。
- 商品详情、搜索和款式选择接口都可能触发 `RGV587` 等平台风控。自动验证仅覆盖详情验证页中的 `nc` 滑块，并且可能因为账号/IP 风险、页面改版或平台行为检测而失败；搜索、款式和评价风控仍需要人工处理或等待。
- 详情风控冷却保存在当前服务进程的内存中：重启进程会清除冷却状态，GUI 与 MCP 进程之间也不共享。不要通过重启来绕过风控；冷却只是减少重复请求，不能保证平台放行。
- “在浏览器中验证”默认需要图形桌面环境（可设 `XIANYU_VERIFY_HEADLESS=1` 使用无头模式，但更易失败）；是否放行由平台决定。自动拖动最多尝试 `XIANYU_AUTO_VERIFY_ATTEMPTS` 次，不会无限重试；失败后保留人工兜底。程序只有在验证窗口中捕获到详情接口的成功响应才会自动继续；手动完成验证后只会重试一次，仍可能再次进入冷却。
- 商品详情的结构化展示只覆盖已映射字段；新增或未识别的公开字段会保留在 `extra` 中，仍可通过“全部可获取字段（JSON）”查看。
- 依赖用户本人登录，不能用于无人值守的批量账号运营。
- 登录窗口与真实搜索仍需用户本人完成平台操作；自动验证也不保证可用，自动化测试不替代真实账号下的验证。
- 多页抓取会在页与页之间节流，速度有意保持较慢。

## 许可

本项目未附带特定开源许可证；如用于公开分发，请先确认你拥有相关代码和使用方式所需的授权，并遵守闲鱼平台规则。
