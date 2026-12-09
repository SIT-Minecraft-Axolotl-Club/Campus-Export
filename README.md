# Campus Export — LiveAtlas 实景资源导出器

把 Minecraft Java 存档（1.18 – 26.3 现代 Anvil 主世界）烘焙成 LiveAtlas 实景漫游所需的数据，输出一个可直接部署的 zip：

```
assets/world/**          # world.json + 高度/远景/区块 LOD/近景方块/材质图集/俯视图
assets/landmarks.json    # 地标与归一化 u/v 坐标
assets/visit-points.json # 每个地标的地面步行落点（自动避开屋顶、水体与树冠）
campus-assets.json       # 导出清单
```

## 快速开始

- **Windows 一键启动**：双击 `run.bat`（自动创建 `.venv`、安装依赖并启动在 `http://127.0.0.1:8780`）
- **命令行启动**：
  ```bash
  pip install -r requirements.txt
  python app.py --open
  ```
- **打包单文件 EXE**：`python scripts/build_exe.py --onefile`

## 部署到 LiveAtlas

解压导出的 zip 后将 `assets/` 覆盖到 LiveAtlas 仓库的 `pixel-campus/assets/`（或部署目录 `campus/assets/`），再执行 `node scripts/build-deploy.mjs` 重新打包站点。

## 配置文件（`config.json`）

- `metaVersion`：PrismarineJS 方块状态与碰撞数据版本（默认 `1.21.11`，打包 EXE 与源码模式均生效）
- `threads`：转换线程数上限（默认 `4`）
- `keepJobDirs`：导出完成后是否保留中间产物目录（默认 `false` 自动清理）
- `outputDir` / `host` / `port`：输出目录与本地服务监听地址
