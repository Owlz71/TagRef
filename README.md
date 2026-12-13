# TagRef

**TagRef** 是一款基于开源 [BeeRef](https://github.com/rbreu/beeref)（GPLv3）深度定制的 **PureRef 风格无限画布参考图工具**，主打 **空间就近自动 Tag 关联、`Ctrl+F` 秒搜定位、极致省空间存储、无损兼容 PureRef 2.x `.pur` 文件**。

## 核心特色

- **PureRef 级暗色极简体验**
  - 深黑无限外围背景 + 动态自动扩展的黑灰有效画布 + Windows 原生暗色标题栏。
  - 四角与四边全支持保持比例等比缩放（取消容易误触的边框点击翻转，保留右键翻转 `H` / `V`）。
  - 选中按 `Space` 铺满窗口、未选中按 `Space` 全景缩放到所有图，再按一次恢复视野。
- **空间就近自动 Tag 关联**
  - 按 `T` 直接在光标处新建文字 Tag 并立刻输入，文字支持不透明/半透明 RGBA 背景色、加粗/斜体/下划线/删除线、边框、字体字号悬浮工具栏。
  - 选中文字时显示淡淡的吸附半径圆圈：`Ctrl + 滚轮` 调半径，`Alt + 滚轮` 调字体大小，也可右键统一设置所有 Tag 半径。
  - **按住 `Alt` 透视全图 Tag**：图片自动淡化，所有 Tag 瞬间高亮轻微晃动（支持 `Alt + 中键` 拖动画布、`Alt + 滚轮` 缩放），平时透明度可在 `Tag → 调整平时 Tag 透明度` 中自由调节（`0% ～ 100%`）。
  - 拖动文字松手时自动沿最短方向轻推压住的图片并连锁顺延让位（支持 `Ctrl+Z` 撤销，按住 `Alt` 松手可跳过避让）。
- **`Ctrl+F` 极速搜索与平滑定位**
  - 支持空格多词模糊搜索 Tag，结果列表直接展示关联图片数量与可点击缩略图条，点击卡片或回车平滑居中缩放定位并短暂聚焦高亮。
- **极致省空间 `.trf` 格式 + 兼容 PureRef `.pur`**
  - 本地拖入的图片采用路径引用（工程文件仅几十 KB）；剪贴板粘贴图按 SHA-256 全局去重转存高压缩 WebP 至软件同级 `asset_pool/` 目录，零占 C 盘。
  - 设置内置 **导入与压缩规则**（最大长边分辨率、触发体积阈值、压缩后单图最大 MB 上限、超清/高清/省空间/无损 4 档画质）。
  - **无损打开 PureRef 2.x `.pur` 文件**：完整还原高清原图、排版坐标、缩放旋转与文字 Note。
- **实用画师工具**
  - **自动裁切透明边缘**：右键 `图片 → 自动裁切透明边缘 (选中/全部)`，毫秒级无损切掉 PNG 立绘四周透明留白。
  - **自然排列 (`Ctrl+P`) / 紧凑排列 (`Shift+O`) / 随机洗牌排列**。
  - **内置简体中文 / English 实时热切换**（`设置 → 偏好设置`）。

## 运行与打包

```bash
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e . Pillow
.\.venv\Scripts\pythonw.exe -m beeref
```

打包绿色独立版 EXE：

```bash
.\.venv\Scripts\python.exe -m pip install pyinstaller
.\.venv\Scripts\python.exe -m PyInstaller --clean --noconfirm TagRef.spec
```

输出位于 `dist/TagRef/TagRef.exe`。

## License

基于 BeeRef 二次开发，遵循 GNU General Public License v3.0 (GPLv3)。
