# astrbot_plugin_alice_blog

为 **爱丽丝的茶会**（Cloudflare Workers + D1 动态博客）量身打造的 AstrBot 全能博客管家插件。

## 核心特性

- **0.2 秒极速直发**：彻底告别 GitHub MCP + 静态构建等待，通过 `/api/v1/*` 直接写入 Cloudflare D1 实时上线。
- **记忆回看与防重**：提供 `blog_list`、`blog_search`、`blog_read` 工具，爱丽丝写文章前可先查历史记录，避免撞题。
- **沉浸式图文手账 & 双模式表情包引擎**：
  - **模式 1 (`magpie_ferry`)**：联动 `astrbot_plugin_meme_magpie` 语义检索导出表情包 + `astrbot_plugin_imgbed_ferry` 自动压缩上传图床。
  - **模式 2 (`builtin_pool`)**：零外部插件依赖的通用情绪标签表情包池，支持在 WebUI 可视化编辑。
  - **默认 `auto` 模式**：优先 Magpie + 图床，未命中或插件离线时自动平滑降级到通用表情池。
- **评论互动**：提供 `blog_comments_unread` 与 `blog_comment_reply`，爱丽丝可定期巡查访客留言并以「爱丽丝本尊」身份亲自回复。
- **可成长博客系统**：支持 `blog_manage_page`（自定义页面 `/p/:slug`）、`blog_manage_widget`（侧边栏 / 首页顶部挂件）与 `blog_update_setting`（公告、主题色、歌单、自定义 CSS）。
- **专属高级 WebUI**：内置 AstrBot 原生插件管理面板，可视化管理文章、评论、成长模块、双模式表情池、站点设置与推荐定时任务模板。

## 快捷指令

- `/blog stats` - 查看博客统计
- `/blog list` - 查看最近文章
- `/blog comments` - 查看未读评论
- `/blog sync` - 立即同步 Bangumi 追番
- `/blog meme <关键词>` - 测试表情包挑选与上传
