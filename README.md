# 爱丽丝博客管家 · 2.1.0

![月夜茶会](./pages/dashboard/midnight.webp)

在 AstrBot 里管理[爱丽丝的茶会](https://github.com/alice-teaparty/alice-blog)。插件通过博客的 `/api/v1` 接口读写数据。面板提供茶会概览、文章管理、评论互动、群聊记忆、页面与友链、表情图库、站点设置和发文模板。点击场景里的「窥视镜中」可以切换演出，按 Esc 返回。演出可以关闭，不影响编辑。

## 安装和升级

1. 先备份插件目录、`data/config/astrbot_plugin_alice_blog_config.json` 和 `data/plugin_data/astrbot_plugin_alice_blog`。运行中的 SQLite 数据库应使用 SQLite 备份接口制作一致性快照。
2. 博客 2.x 先按[博客迁移说明](https://github.com/alice-teaparty/alice-blog#安装和迁移)升级到 3.x。检查管理接口 `health` 和 `stats`，确认版本和统计正常。
3. 在 AstrBot 插件管理中用仓库地址 `https://github.com/alice-teaparty/astrbot_plugin_alice_blog` 安装或更新。使用 AstrBot 自己的 Python 环境安装 `requirements.txt` 中的依赖。本版在 AstrBot 4.30.5、Python 3.12 环境验证。
4. 设置 `blog_url` 和博客管理密钥 `api_key`。密钥与博客端 `API_KEY` 一致。保留原配置时核对采集范围、推送名单、图床和视觉模型，再重载本插件。面板的「茶会概览」会显示连接、识图队列和未完成的推送。

### 只读与额度提示

博客进入临时只读模式或 D1 当日额度用尽时，面板会标注状态。请保留编辑内容，恢复后先刷新列表核对是否已经保存。本地群聊记忆和表情管理仍可使用。插件不会在服务恢复后自行补发消息。

## 首页轮播图

在「茶会概览」点击「管理轮播图」，或者打开「站点设置」。选择「桌面横图」或「手机竖图」，点击缩略图预览尺寸与顺序。两端各有独立列表和保存按钮，手机端用于宽度不超过 768 像素的窗口。

- 「添加图片」可粘贴公开图片直链或以 `/assets/` 开头的站内图片路径。安装并启用 `astrbot_plugin_imgbed_ferry` 后也可以从本机选图。确认添加或替换时会上传至图床的 `alice-blog/banners`，点击「保存桌面轮播」或「保存手机轮播」后才更新首页。
- 本地选图支持不超过 8 MB、2400 万像素以内的 JPG、PNG、WebP 静态图。插件会按照片方向校正，移除元数据，最长边限制为 2560 像素，编码为 WebP。上传需要图床允许本插件作为来源，继续遵循图床权限和配额。
- 「前移」「后移」调整顺序，「替换」保持原位置。「删除」只移除引用，图床文件不受影响。每端最多 40 张，移除最后一张会保留主题背景和台词。保存前可以撤销。「恢复原图」会取回该端最初的四张图片。
- 如果另一位编辑或爱丽丝刚更新了轮播，保存时会提示冲突。保留准备使用的新地址，点「重新载入」核对该端的最新列表。另一端和其他设置的草稿不受影响。图床中已成功上传的文件不会随撤销或放弃草稿而删除。

### 让爱丽丝管理轮播

管理员可在对话里说「列出现在的手机轮播图」「把桌面第 2 张换成这张公开图片」「把手机第 3 张移到最前面」或「删除桌面轮播图的第 1 张」。工具 `blog_manage_banner` 用 `list` 查询，按各端的版本号执行 `add`、`replace`、`delete`、`move` 或 `reset`。编号从 1 开始。操作不会发布文章或发送群通知。

面板右上角的日夜开关和调色板只影响面板自身。未手动切换时跟随 AstrBot 主题，浏览器不允许存储偏好时仅在当前页面生效。访客的配色由博客前台独立保存。

## 发布与推送

文章可按关键词、分类和发布状态筛选。编辑器支持草稿、预览、Ctrl / Cmd + S 保存及离开提醒。两人同时修改时，旧版本提交会收到冲突提示。先备份编辑框中的文字，读取最新版本再合并。遇到超时先在列表核对结果，重复提交相同内容时复用原请求标识。

| 场景 | 推送范围 |
| --- | --- |
| 保存草稿或修改已公开的文章 | 不触发自动推送 |
| 本插件新建公开文章或将草稿公开 | `auto_push_on_publish` 开启时，发送到 `notify_groups` 中的群 |
| 明确指定一个收件群 | 无论自动推送开关是否开启，在 `blog_publish` 中同时传 `push_to_group=true` 和 `target_group="123456"`（替换为实际群号）。面板可填写「额外通知群」。目标不受可选名单限制，与必推群去重 |
| 不指定收件群 | 开启自动推送且 `push_to_group=true` 时仅额外通知可选名单 `optional_notify_groups` 中的当前群。设为 `false` 仍保留必推名单 |
| 面板推送、`/blog push <slug>` | 手动发送到 `notify_groups`。草稿不可推送 |
| `blog_broadcast_post` | 不填 `target_groups` 使用全量名单。显式指定时仅发送到给出的群，不受自动推送名单限制。调用前核对授权和收件群 |
| 概览里的补发 | 只选择该链接在本地记录中失败的目标。超时可能已经送达，补发前先核对 |

名单用逗号分隔。多平台环境建议填写完整的 `平台实例:GroupMessage:群号`，避免同号群混淆。`push_show_details` 控制是否附加标题、分类和摘要。通知以文章链接和目标会话为单位去重，结果存于 `deliveries.db`，定期清理超过 30 天的记录。手动发送有约 30 秒防连点保护。平台接收成功不等于群成员已读。博客原生后台或其他客户端直接写入 D1 时不会触发此插件的推送。

指定群的投递结果会单独显示。群号、推送开关和开场白在插件本地处理，不写入博客。重复提交相同稿件不会再次通知已成功的群。若同一群号对应多个平台，请用完整群会话标识。

## 让封面和正文各自配图

用 `blog_pick_meme(query="歪头不解", emotion="疑惑")` 说明这一段的动作和情绪。需要固定角色时再填 `character`。工具返回画面描述、图中文字、封面直链和正文贴纸 Markdown。对照描述决定是否采用。每处重新选图，正文保留 `#meme`。未命中时可以简化描述，或让这一段保持纯文字。

- 神偷负责搜索和导出。插件通过 `get_meme_integration_api()` 调用 `search_meme_candidates`，在当前会话中只请求公开资源。支持 `local_search` 时，博客用 `local_only=True` 搜索本地索引，检索总预算为 6 秒，不影响神偷的群聊向量搜索。旧版接口保留 55 秒检索预算，单次耗时超过 4 秒就停止扩搜。每次最多匹配 24 张，最多查 3 次。`emoji_1` 等编号仅在当前搜索有效。
- 优先匹配完整动作。找不到时，部分复合反应可退到相近的可见画面。例如“喝茶看戏”可用捧杯喝饮料的表情，工具和面板会标记“近似匹配”，图注按实际画面生成。明确指定的角色、额外物件和排除条件仍然生效。单独搜索“喝茶”时仍须找到茶相关画面。
- 选图时先核对角色、动作与情绪，再在匹配的图片中轮换。`export_meme_asset` 导出的图片必须与搜索结果的 SHA-256 和公开范围一致。图床摆渡通过 `upload_asset` 决定上传或复用并执行权限和配额检查。工具调用结束后释放资源句柄。无需把神偷的本机路径或原始图片交给模型。
- 同一轮工具调用会避开已选封面和贴纸。跨文章、重载后按图片内容和链接检查最近 7 天内的 18 次成功取图，优先未用图。候选少时优先复用最早的一张，24 小时内避免连续选同一张。即使稿件未发布，成功取图也会占用一次轮换记录。手动粘贴的旧链接不会自动改写。
- 管理面板「表情图库」显示神偷的检索方式，可以按画面、情绪、角色试搜。试搜只看神偷的公开描述或预览通用池，既不上传，也不计入轮换。默认通用池收录 14 张按画面核对过的表情，升级保留用户已配置的图库。旧版按临时编号保存的映射会原样保留并隔离。清除已核验记录只影响本地展示，图床文件、旧记录和轮换记录仍会保留。

## 现场配置

| 选项 | 行为 |
| --- | --- |
| `default_category`、`allowed_categories` | AI 未指定分类时使用默认值。`allow_ai_create_category` 开启才会将合法的新分类加入配置，可用名称最长 12 个字符 |
| `enable_llm_tools`、`enable_growth_tools` | 前者控制全部 19 个 AI 工具，后者单独控制页面、挂件、轮播图和站点设置 |
| `banner_edit_admin_only` | 默认开启，只有 AstrBot 管理员发起的对话可以修改轮播图。关闭后允许其他可使用成长工具的会话修改。查看列表仍需两个工具开关开启 |
| `enable_group_recap`、`recap_groups` | 控制新消息采集。名单留空表示全部群。按实际授权配置，关闭采集不会立即清空存量缓存 |
| `recap_retention_days`、`recap_default_messages` | 默认留存 3 天，每 6 小时清理一次。AI 回顾默认读取最近 300 条，查询窗口最长 168 小时 |
| `enable_image_vision`、`vision_provider_id` | 自动识图与模型选择。图片可能交给所选模型处理。自动识图关闭后仍可通过识图工具按需查看 |
| `vision_queue_size` | 默认 32，范围 4 至 256，修改后重载生效。两个后台任务复用识图结果，队列满时保留原图供后续查看 |
| `meme_mode`、`builtin_meme_pool` | `auto` 优先使用 Magpie 和 Ferry，失败后查本地表情池。也可选 `magpie_ferry`、`builtin_pool` 或 `disabled` |
| `group_image_folder`、`imgbed_folder`、`imgbed_compress` | 群图与表情的图床目录及压缩选项。图床摆渡须允许神偷作为表情资源来源。群图和轮播上传另需允许博客插件作为来源 |

群图、文本、识图描述及上传链接缓存在插件数据目录。AI 回顾、查图和群图上传同时匹配群号与来源会话。上传到图床的资源由图床独立保管，清理本地缓存不会删除图床内容。管理面板可跨群查看，限可信管理员使用。完整配置见 [配置定义](./_conf_schema.json)。

## 19 个 AI 工具

| 用途 | 工具 |
| --- | --- |
| 查看与统计 | `blog_list`、`blog_search`、`blog_read`、`blog_stats` |
| 管理文章 | `blog_publish`、`blog_update`、`blog_delete` |
| 群聊和配图 | `blog_group_recap`、`blog_inspect_group_image`、`blog_upload_group_image`、`blog_upload_web_image`、`blog_pick_meme` |
| 手动广播 | `blog_broadcast_post` |
| 留言互动 | `blog_comments_unread`、`blog_comment_reply` |
| 页面与外观 | `blog_manage_page`、`blog_manage_widget`、`blog_manage_banner`、`blog_update_setting` |

聊天指令包括 `/blog stats`、`/blog list`、`/blog comments`、`/blog recap`、`/blog sync`、`/blog meme <关键词>` 和 `/blog push <slug>`。同步、上传和推送会对外产生影响。面板内的模板可按需复制，不会自动建立计划任务。AI 使用说明见 [alice-blog 技能](./skills/alice-blog/SKILL.md)。

## 本地验证和扩展

在博客目录用 Node 24 执行 `npm ci`、`npm run build` 和 `node tests/fixture.mjs --serve`。另开终端，在已安装 AstrBot 及本插件依赖的环境里执行以下命令。请将插件目录命名为 `astrbot_plugin_alice_blog`。

```sh
python tests/test_workflow.py -v
python tests/test_memes.py -v
python tests/fixture.py
```

测试使用临时 SQLite 数据、合成群聊与模拟发送器。博客监听 `127.0.0.1:41783`，面板监听 `127.0.0.1:41784`。第三条命令会持续运行面板。另开终端，使用 Python Playwright 和 Chromium 运行 `python tests/browser_carousel.py` 验证轮播、面板切色、表情试搜、指定群、草稿和并发冲突。测试桥接和上传均为本机模拟，两个测试服务只供本地使用。`meme_match.py` 负责画面和情绪匹配，`meme_service.py` 负责插件接口和本地轮换。

新增博客能力时先在 `blog_client.py` 封装接口，再通过 `plugin_api.py` 和 `main.py` 暴露给管理面板和 AI。写入流程共用 `save_post`，发送记录由 `delivery.py` 维护。媒体读取、群聊存档与表情分别在 `media.py`、`group_archive.py`、`meme_service.py`。轮播的对话工具与图片处理在 `banners.py`，编辑器、配色和镜中演出的静态资源与博客后台共用同一套代码，发布时保持两端一致。面板自带本地字体与 OFL 许可，见 `pages/dashboard/OFL-*.txt`。
