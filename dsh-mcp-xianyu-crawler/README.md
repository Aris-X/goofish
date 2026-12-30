# Xianyu crawler MCP server bundle

Configuration-only DSH bundle that connects the local Xianyu crawler project's MCP server over stdio.

- Server name: `xianyu-crawler`
- Command: `/home/aris/PycharmProjects/闲鱼爬虫/.venv/bin/python /home/aris/PycharmProjects/闲鱼爬虫/main.py mcp`
- Working directory: `/home/aris/PycharmProjects/闲鱼爬虫`
- Provided tools: `mcp__xianyu-crawler__get_login_status`, `mcp__xianyu-crawler__search_items`, `mcp__xianyu-crawler__crawl_items`, `mcp__xianyu-crawler__get_item_detail`, `mcp__xianyu-crawler__get_item_skus`, `mcp__xianyu-crawler__get_item_details`, `mcp__xianyu-crawler__compare_items`, `mcp__xianyu-crawler__get_seller_reviews`, `mcp__xianyu-crawler__get_item_image`

Before using the tools, sign in to Xianyu through the project's GUI (`python main.py gui`); credentials stay in the local session file.

`get_seller_reviews` can filter public seller reviews with `negative`; `get_item_image` returns one product image on demand as MCP image content. The image tool requires a client that supports image content blocks and a vision-capable model. After adding these tools, reconnect the MCP server so the client discovers the updated tool list.

`get_item_skus` checks the read-only style/SKU selector for per-variant price and stock. Use it before treating a listing's title, main image, or displayed price as describing one specific item (for example, a motherboard listing whose variants include CPU-only and combo options).
