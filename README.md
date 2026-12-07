# Campus Export — LiveAtlas 实景资源导出器

把 Minecraft Java 存档烘焙成 **LiveAtlas 实景（campus）只需要的数据**，输出一个 zip：

```
assets/world/**          # world.json + 高度/远景/区块 LOD/近景方块/材质图集/俯视图
assets/landmarks.json    # 地标（可由 Dynmap marker_world.json 直接转换，含 u/v）
assets/visit-points.json # 每个地标的步行落点（自动从高度图推导）
campus-assets.json       # 清单：边界、tile 数、地标数、来源存档
```

解压后覆盖到 `campus/assets/`，LiveAtlas 的实景地图就换掉了。**不导出** LiveAtlas 的页面/运行时，
也不导出 AnvilAtlas 那套独立站点——运行时始终是 LiveAtlas 仓库里的 `pixel-campus/`。

**下载**：[Releases](https://github.com/SIT-Minecraft-Axolotl-Club/Campus-Export/releases/latest) 提供单文件 `CampusExport.exe`，双击即用，不需要 Python 或 Minecraft 客户端。

烘焙管线来自 [Minecraft_AnvilAtlas](https://github.com/)（`tools/`，MIT，见 `LICENSE-AnvilAtlas.txt`）。

## 和 LiveAtlas 怎么配合

```
存档.zip ──▶ Campus Export（本仓库）──▶ assets/world + landmarks.json + visit-points.json
                                              │
                                              ▼
                         LiveAtlas: pixel-campus/assets/  ──▶ node scripts/build-deploy.mjs
                                              │
                                              ▼
                                    map.sitmc.club/campus/（实景） + LiveAtlas 地图前端
```

- 本仓库只负责「存档 → campus 数据」这一步，可以本地双击 exe 跑，不需要装 Minecraft；
- LiveAtlas 仓库负责前端与实景运行时（`pixel-campus/`、`scripts/build-deploy.mjs`、`preview/check.mjs`）；
- 2D 地图（`tiles/`、`standalone/`）仍然由服务器上的 Dynmap 负责，本工具不碰。

地标可以从 LiveAtlas 那座 Dynmap 的 `tiles/_markers_/marker_*.json` 粘贴进来，
这样 2D 地图上的点、3D 里的传送点、地图上的 `u/v` 是同一套坐标。

## 两种运行方式

### 1. 双击 exe（推荐）

发布页提供的是**单文件**版本 `CampusExport.exe`（约 127 MB），Python、numpy/scipy/numba、
Minecraft 26.3 资源、方块元数据全部内置：

- 双击后在**同目录**解压运行时（第一次几秒），随后起服务并自动打开浏览器
  `http://127.0.0.1:8780`；
- 请放在可写目录里运行：同目录会生成 `config.json`、`jobs/`、`out/`、`.tmp/`；
- 不需要装 Python，也不需要 Minecraft 客户端，可整包拷到别的电脑；
- 端口冲突：`CampusExport.exe --port 8781`；不想自动开浏览器：设 `CAMPUS_EXPORT_OPEN=0`。

自己构建（两种产物都支持）：

```powershell
python -m pip install pyinstaller
python scripts/build_exe.py --onefile   # 单文件 dist/CampusExport.exe
python scripts/build_exe.py             # 文件夹版 dist/CampusExport/CampusExport.exe（启动更快）
```

### 2. 源码运行（开发用）

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python app.py       # 或双击 run.bat
```

依赖：Python 3.10+（3.14 实测可用）、numpy / scipy / Pillow / numba / Flask。
首次转换会用内置的方块元数据（`assets/meta/`）；缺失时才会联网下载并缓存到 `.tmp/`。

## 使用流程

1. **上传**：Java 世界 ZIP（含主世界 `region/r.X.Z.mca`）。只读主世界，下界/末地自动忽略；
   基岩版、`.schem`、`.mcr` 会被拒绝并提示先转换。
2. **俯视图**：自动生成，支持矩形拖拽 / 多边形点击 / 滚轮缩放 / 平移。
3. **高度范围**：`-64..320`，跨度必须是 4 的倍数且 ≤252（选得越窄，转换越快、包越小）。
4. **地标（可选）**：粘贴 Dynmap 的 `tiles/_markers_/marker_*.json`，或简化列表：
   ```json
   [{"name":"图书馆","x":0,"z":-259,"y":40,"category":"图书馆","description":"..."}]
   ```
5. **生成**：进度与日志实时显示，完成后下载 zip。

## 支持的版本

| 项目 | 版本 | 说明 |
| --- | --- | --- |
| 存档格式 | **1.18 – 26.3** | 现代 Anvil 分段格式（`sections[].block_states`）；更老的要先在较新客户端里另存 |
| 原版材质 / 模型 / blockstates | **26.3** | 内置 `assets/client.jar`（5.1 MB，从 26.3 客户端裁出，不含 class 与音效） |
| 方块状态 ID / 碰撞表 | **1.21.11** | 来自 PrismarineJS `minecraft-data`（该数据集目前最新） |

> 26.3 之后新增的方块能正常渲染（材质来自 26.3），但可能没有碰撞体；日志里的
> `N/M block IDs resolved` 和 `states` 数量可以看出来。常用建筑方块都在覆盖范围内。

## 产物与 LiveAtlas 的对应

| 文件 | 用途 |
| --- | --- |
| `assets/world/world.json` | 世界边界、`tile=128`、palette、tiles 索引 |
| `assets/world/{heights,distant}.bin.gz`、`surface.webp`、`light.png`、`sunlight.png`、`blocks.png` | 远景/中景/贴图集/光照 |
| `assets/world/detail/{catalog.gz,atlas.png,<bundle>.gz}` | 近景方块 + 碰撞 + 门 |
| `assets/world/<x>_<z>.{bin,mid,shell}.gz` | 三级 LOD 区块 |
| `assets/world/overhead.webp` | 俯视图（`landmarks.map.image`；按世界边界铺满，**不要裁剪**） |
| `assets/landmarks.json` | `{landmarks, spawn, map}` |
| `assets/visit-points.json` | `{id: {walk: [x, y, z, dirX, dirZ]}}`，缺失时 LiveAtlas 会退回写死的奉贤南门坐标 |

替换后在 LiveAtlas 仓库里：

```powershell
robocopy <解压目录>\assets D:\path\to\LiveAtlas\pixel-campus\assets /MIR
cd D:\path\to\LiveAtlas
node scripts/build-deploy.mjs --dist=dist --campus=pixel-campus --out=deploy/site
node preview/check.mjs
```

## 配置 `config.json`

| 字段 | 说明 |
| --- | --- |
| `metaVersion` | PrismarineJS 元数据版本（影响方块状态/碰撞/门，默认 `1.21.11`） |
| `outputDir` | 导出 zip 的目录；留空 = `out/` |
| `threads` | 转换时 numba/BLAS 的线程数，默认 `4`（调大更快，但会明显抢占整机 CPU） |
| `keepJobDirs` | 默认 `false`：导出成功后自动删除 `jobs/<id>` 里的体素缓存与网格（大导出可能几十 GB） |
| `host` / `port` | 监听地址，默认 `127.0.0.1:8780`（只给本机用，不要对公网开放） |

## 目录

```
app.py              Flask 服务与任务队列（含 exe 的 --run-tool 分发）
pipeline.py         存档检查 / 俯视图 / 烘焙编排 / 打包 / 落点生成
landmarks.py        Dynmap / 列表 -> campus landmarks
assets/client.jar   内置 26.3 原版资源
assets/meta/        内置方块元数据（离线首跑不需要联网）
tools/              AnvilAtlas 烘焙管线（MIT）
templates/ static/  前端（含从 LiveAtlas 同步的微信/QQ 遮罩）
scripts/            build_exe.py / make_client_jar.py / inject_guard.py
dev/                合成测试存档与冒烟脚本
```

## 大范围导出（整个校园）

- 选区越大越慢、越占盘：中间产物 = 体素缓存 + 各 LOD 区块 + 近景方块包，全图级别可能到几十 GB；
- 导出成功后会自动清理 `jobs/<id>`（可用 `keepJobDirs: true` 保留）；**任务失败或被中断时目录会保留**，
  确认不要了可以手动删 `jobs/<id>`；
- 同一时间只跑一个转换（第二个会返回 409），避免两份任务把 CPU/内存/磁盘打满；
- `threads` 默认 4；导出前建议关掉游戏/浏览器等大内存程序。

## 已知限制

- 只支持现代 Anvil 分段格式（1.18+）；旧版存档请先在较新客户端另存。
- 步行落点是启发式的（向外找平坦、非屋顶、有地面的位置），悬空/纯室内地标可能不理想，
  可手改 `visit-points.json` 的 `walk`。
- 体积：2000×2000 的校园约 50 MB。
- 服务没有鉴权，默认只监听 `127.0.0.1`；如果需要局域网/公网使用，请自行加反向代理与访问控制。
