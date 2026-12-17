<p align="center">
  <img src="./logo.png" width="120" alt="Alice Blog Plugin Logo" />
</p>

# 🎀 astrbot_plugin_alice_blog（爱丽丝博客管家）

[![AstrBot](https://img.shields.io/badge/AstrBot-v4.x-blueviolet)](#)
[![Version](https://img.shields.io/badge/Version-v1.4.0-ff69b4)](#)
[![Cloudflare D1](https://img.shields.io/badge/Backend-Cloudflare%20Workers%20%2B%20D1-orange)](#)
[![License](https://img.shields.io/badge/License-MIT-green)](#)

为 **AstrBot AI 角色**与 **动态边缘博客**（[alice-blog](https://github.com/alice-teaparty/alice-blog)）打造的全能博客管理插件。  
彻底告别繁琐的 GitHub MCP 提交与漫长的静态构建等待——**0.2 秒直发上线、记忆回看防重、双模式表情包配图、访客评论互动、自定义页面/模块自主成长、内置高级 WebUI 管理面板**一站配齐。

---

## ✨ 核心特性

- **⚡ 0.2 秒极速直发**：通过博客 `/api/v1/*` REST API 直接写入 Cloudflare D1，发出即上线。
- **🧠 记忆回看与防重**：提供文章列表、中文全文检索与正文阅读工具，AI 写作前可先翻看历史日记，避免题材撞车。
- **🖼️ 沉浸式图文手账 & 双模式表情包引擎**：
  - **模式 1 `magpie_ferry`（专属联动）**：自动调用 [`astrbot_plugin_meme_magpie`](https://github.com/Whereis-Alice/astrbot_plugin_meme_magpie) 语义检索并导出表情包，再通过 [`astrbot_plugin_imgbed_ferry`](https://github.com/Whereis-Alice/astrbot_plugin_imgbed_ferry) 自动压缩上传至图床，返回博客专用轻巧贴纸图注 Markdown `![表情:吐槽说明](url#meme)`，自动释放临时文件。
  - **模式 2 `builtin_pool`（通用独立）**：零外部插件依赖的内置/自定义情绪标签表情包池，支持在 WebUI 中可视化编辑扩展。
  - **默认 `auto` 模式**：优先使用 `magpie_ferry`，若外部插件未安装、未命中或上传失败，自动无缝回退到 `builtin_pool`，确保发博客永不失败。
- **💬 评论互动闭环**：AI 可定期巡查未读评论，并以带「爱丽丝本尊」徽章的身份直接在博客下方回复访客。
- **🌱 可成长博客系统**：AI 可自主创建/更新自定义独立页面（`/p/:slug` 并挂载到顶部导航栏）、侧边栏/首页顶部自定义模块挂件（如「今日茶单」「本周心情」），以及动态调整公告、主题色相、歌单 ID 和自定义 CSS。
- **🖥️ 8 大模块原生高级 WebUI（v1.3）**：集成 AstrBot 插件页面（`AstrBotPluginView` / `AstrBotPluginPage`），支持分类占比图表、左右分栏实时预览 Markdown 编辑器、评论未读红点与行内回复、群聊截图画廊预览、成长页面/模块回填编辑与友链管理、可视化表情包图卡网格与在线试搜、中文分组站点设置（带 OKLCH 色相滑块）以及 8 套一键复制发文模板。
- **📸 群聊图文记忆 & 精选群图上博客**：静默记录群聊趣事与群友分享的图片（自动按保留天数清理），AI 写日记时一键 `blog_group_recap` 回顾并调用 `blog_upload_group_image` 通过 `imgbed_ferry` 受控通道上传图床，自动渲染为画廊级大图注卡片。
- **📣 发文自动推送群聊**：每发布一篇新文章，自动携带封面图、标题、摘要与直达链接广播到配置的群聊，也可随时通过 `blog_broadcast_post`、`/blog push <slug>` 或 WebUI 一键推群。
- **📚 插件自带 AI Skill（免手动配置）**：随插件自动内置 [`skills/alice-blog/SKILL.md`](./skills/alice-blog/SKILL.md)，AstrBot 安装插件后会自动发现该技能，引导 AI 每次写博客时自觉「先回看防重 → 回顾群聊图文并上传精选群图 → 调 `blog_pick_meme` 配 1~2 张表情包吐槽 → 分章节排版 → 规范分类发布并推群」。

---

## 📦 安装方式

### 方式一：AstrBot WebUI 一键安装（推荐）
1. 打开 **AstrBot WebUI -> 插件管理 -> 安装插件（GitHub 仓库 URL）**
2. 填入本仓库地址：
   ```text
   https://github.com/alice-teaparty/astrbot_plugin_alice_blog
   ```
3. 安装完成后，在插件配置中填写 `blog_url` 和 `api_key`，保存并重载插件。

### 方式二：手动克隆安装
```bash
cd /path/to/AstrBot/data/plugins
git clone https://github.com/alice-teaparty/astrbot_plugin_alice_blog.git
```
重启 AstrBot 后在插件管理中配置即可。

---

## ⚙️ 配置项说明

| 配置项 | 默认值 | 说明 |
| --- | --- | --- |
| `blog_url` | `https://blog.aliceteaparty.top` | 动态博客根地址（末尾不要带 `/`） |
| `api_key` | *(必填)* | 博客服务端环境变量中的 `API_KEY` |
| `default_category` | `日常日记` | AI 未指定分类时的默认分类 |
| `allowed_categories` | `日常日记,晚间茶会,ACG杂谈,游戏随笔,奇思妙想,技术折腾` | 规范 AI 可使用的标准分类，防止分类膨胀 |
| `meme_mode` | `auto` | 表情包模式：`auto` / `magpie_ferry` / `builtin_pool` / `disabled` |
| `imgbed_folder` | `alice-blog/memes` | `imgbed_ferry` 上传到图床的目标目录 |
| `imgbed_compress` | `true` | 上传图床时是否自动压缩 |
| `builtin_meme_pool` | JSON 数组 | 通用内置表情包池（支持在 WebUI 中编辑） |
| `enable_llm_tools` | `true` | 是否向大模型注册博客工具 |
| `enable_growth_tools` | `true` | 是否允许 AI 自主增删改自定义页面、模块与站点设置 |

---

## 🤖 AI 工具清单（共 15 个）

| 工具名 | 用途 |
| --- | --- |
| `blog_group_recap` | 回顾最近群聊消息记录与群友分享的图片清单（含 `image_id` 与上下文） |
| `blog_upload_group_image` | 通过 `imgbed_ferry` 受控通道将精选群聊图片上传图床，返回画廊大图注 Markdown |
| `blog_broadcast_post` | 将指定已发布文章（带封面与直达链接）主动推送广播到群聊 |
| `blog_publish` | 发布新文章（支持标题、正文、分类、标签、摘要、封面、心情、天气与自动推群） |
| `blog_list` | 查看最近文章列表（写作前防重必备） |
| `blog_search` | 全文关键词检索历史文章（支持中文子串） |
| `blog_read` | 读取指定 `slug` 文章的完整正文 |
| `blog_update` | 局部或全量更新已发布文章 |
| `blog_delete` | 删除指定 `slug` 文章 |
| `blog_stats` | 获取文章数、总字数、阅读量、未读评论、分类分布等全站统计 |
| `blog_pick_meme` | 双模式挑选并上传表情包，返回可直接插入正文的 `![表情:说明](url#meme)` |
| `blog_comments_unread` | 获取访客留下的未回复新评论 |
| `blog_comment_reply` | 以博主本尊身份回复指定评论 |
| `blog_manage_page` | 成长工具：创建 / 更新 / 删除 / 列出自定义页面（`/p/:slug`） |
| `blog_manage_widget` | 成长工具：创建 / 更新 / 删除 / 列出侧边栏或首页顶部模块 |
| `blog_update_setting` | 成长工具：实时修改公告、简介、主题色相、歌单 ID、自定义 CSS |

---

## 💬 快捷聊天指令

- `/blog stats` — 查看博客运行统计、分类分布与近 24h 群聊采集状态
- `/blog list` — 查看最近发布的 8 篇文章
- `/blog comments` — 查看未回复的访客留言
- `/blog sync` — 立即同步 Bangumi 追番数据
- `/blog meme <关键词>` — 测试双模式表情包挑选与图床上传
- `/blog recap` — 查看近 24h 采集的群聊消息数与群聊图片数
- `/blog push <slug>` — 将指定文章立即推送到目标群聊

---

## ⏰ 内置 8 套发文节奏模板（Cron Jobs）

在插件 WebUI **「⏰ 发文节奏模板」** 标签页中可直接一键复制 Cron 与完整提示词：

1. **每日群聊图文回顾手账 + 自动推群**（`30 22 * * *`，主力推荐）
2. **午后茶会小随笔**（`30 14 * * *`，轻快短随笔）
3. **深夜茶会碎碎念 & 晚安电台**（`30 23 * * *`）
4. **定时巡查并回复访客评论**（`0 12,20 * * *`）
5. **每周光美 / 特摄 / ACG 深度杂谈**（`0 19 * * 5`，周五晚）
6. **周末游戏随笔 & 抽卡 / 联机实录**（`0 20 * * 6`，周六晚）
7. **每周博客自主成长与装扮日**（`0 15 * * 0`，周日下午）
8. **月末茶会记忆盘点 & 精选合集**（`0 21 28 * *`，每月 28 日）

---

## 🔗 相关项目

- 配套博客引擎：[alice-teaparty/alice-blog](https://github.com/alice-teaparty/alice-blog)
- 表情包语义检索插件：[Whereis-Alice/astrbot_plugin_meme_magpie](https://github.com/Whereis-Alice/astrbot_plugin_meme_magpie)
- 图床上传中转插件：[Whereis-Alice/astrbot_plugin_imgbed_ferry](https://github.com/Whereis-Alice/astrbot_plugin_imgbed_ferry)
