# Campus Export — LiveAtlas 实景资源导出器

把 Minecraft Java 存档烘焙成 LiveAtlas 实景需要的数据，输出一个 zip：

```
assets/world/**          # world.json + 高度/远景/区块 LOD/近景方块/材质图集/俯视图
assets/landmarks.json    # 地标
assets/visit-points.json # 每个地标的步行落点
campus-assets.json       # 清单
```

解压后覆盖到 `campus/assets/`
