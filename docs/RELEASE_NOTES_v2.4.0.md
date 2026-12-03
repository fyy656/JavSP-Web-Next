# JavSP Next v2.4.0

产品定位收敛为**只刮削 JAV 单部影片**，新增影片详情页与图片墙。

## 重要：产品定位变化

本版移除剧集与普通电影 / 剧集（按标题刮削）相关能力。JavSP Next 现在只处理 JAV 单部影片。

- 刮削统一按番号识别；没有番号的影片需要先在「编辑资料」里补上番号，再创建任务。
- 预设类型固定为 JAV；TMDb 与「本地资料表」两个内置插件已移除（自定义插件仍可从 `data/crawlers` 加载）。
- 媒体库不再区分「电影 / 剧集」，只索引单部影片。

**升级前请备份 `data` 目录。** 老版本的剧集条目会在下次扫描时自动清理（剧集记录本身没有视频文件，不会误删影片）；老库残留的列不再读取，不影响启动。

## 新增

- **影片详情页**：点海报打开只读详情页 —— 横版大图（没有横版时用竖版海报）、番号 / 发行日期 / 时长 / 片商 / 发行商 / 导演、剧情简介、女优与片商（可点击跳到对应分类）、播放与「重读磁盘」。编辑资料改由详情页的「编辑资料」或卡片上的「资料」按钮进入。
- **图片墙与全屏看图**：详情页底部列出影片的全部本地图片，按「竖版海报 / 横版图 / 剧照 / 其它」分类标注，点击任意一张全屏查看。
- **资料页「清空输入」**：一键清空当前资料与原始 NFO 文本，方便从头重填。

## 接口变化（不兼容）

- 删除 `/api/library/series/{id}/seasons`、`/api/library/series/{id}/season-nfo`（GET / PUT）、`/api/library/series/{id}/season-scrape`、`/api/library/films/{id}/candidates`、`/api/library/films/{id}/choose`。
- `GET /api/library/films` 不再接受 `kind` / `parent` / `season` 参数。
- 媒体库创建 / 更新不再接受 `kind`；预设不再接受 `kind`。
- 新增 `GET /api/library/films/{id}/gallery`（图片清单）与 `GET /api/library/films/{id}/asset?path=`（按文件名取图，限制在影片目录与剧照目录内）。

## 其它

- 影片 NFO 根节点固定为 `<movie>`；媒体库卡片的类型文案固定为「影片库」。
- 清理了剧集相关的前端样式、调试导出与测试。

## 升级方式

- Windows：下载本页面的 `JavSP-Web-Next-2.4.0.exe`，保留原 `data` 目录直接替换旧版 exe。
- Docker：`docker pull ghcr.io/fyy656/javsp-web-next:2.4.0`（或 `:latest`）。
- Android：本版同时提供 `JavSP-for-Android-1.0.1.apk`（应用内版本号 1.0.1），已适配本次接口变化；1.0.0 客户端仍可浏览、播放与编辑 JAV 影片资料，剧集相关页面在新服务端下不会再有入口。

本版包含破坏性变更，请先备份 `data` 目录再升级。
