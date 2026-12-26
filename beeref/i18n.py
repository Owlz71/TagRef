# This file is part of TagRef (based on BeeRef).
# Licensed under GPLv3.

"""Bilingual (zh_CN / en) UI translation layer for TagRef."""

from beeref.config import BeeSettings


MENU_ZH = {
    '&File': '文件(&F)',
    'Open &Recent': '最近打开(&R)',
    '&Edit': '编辑(&E)',
    '&Tag': 'Tag(&G)',
    '&View': '视图(&V)',
    '&Insert': '插入(&I)',
    '&Transform': '变换(&T)',
    '&Normalize': '统一尺寸(&N)',
    '&Arrange': '自动排版(&A)',
    '&Images': '图片(&I)',
    '&Settings': '设置(&S)',
    '&Help': '帮助(&H)',
}

ACTION_ZH = {
    'new_scene': '新建画布(&N)',
    'new_window': '新建窗口(&W)',
    'open': '打开(&O)...',
    'close_scene': '关闭当前画布(&W)',
    'save': '保存(&S)',
    'save_as': '另存为(&A)...',
    'save_portable': '导出便携打包版 (内嵌WebP)(&P)...',
    'export_scene': '导出画布为图片(&X)...',
    'export_images': '批量导出图片(&I)...',
    'quit': '退出(&Q)',

    'undo': '撤销(&U)',
    'redo': '重做(&R)',
    'select_all': '全选(&A)',
    'deselect_all': '取消全选(&D)',
    'cut': '剪切(&T)',
    'copy': '复制(&C)',
    'paste': '粘贴(&P)',
    'delete': '删除(&D)',
    'raise_to_top': '置于顶层(&R)',
    'lower_to_bottom': '置于底层',

    'toggle_doc_tag_mode': '文档标签模式 (右键图片打标)(&D)',
    'search_tags': '搜索 Tag(&S)...',
    'select_tag_group': '选中此 Tag 关联的全部图片(&G)',
    'set_all_tag_radius': '统一设置所有 Tag 半径(&R)...',
    'set_tag_idle_opacity': '调整平时 Tag 透明度(&O)...',
    'toggle_tag_links': '常驻显示全部 Tag 连线(&L)',
    'fit_scene': '缩放至全部内容(&F)',
    'fit_selection': '缩放至选中项(&S)',
    'fullscreen': '全屏(&F)',
    'always_on_top': '窗口始终置顶(&A)',
    'show_scrollbars': '显示滚动条(&S)',
    'show_menubar': '显示菜单栏(&M)',
    'show_titlebar': '显示标题栏(&T)',
    'move_window': '移动窗口(&W)',

    'insert_images': '插入图片(&I)...',
    'insert_text': '插入文字 / Tag (按 T)(&T)',

    'crop': '裁剪(&C)',
    'flip_horizontally': '水平翻转(&H)',
    'flip_vertically': '垂直翻转(&V)',
    'reset_scale': '重置缩放(&S)',
    'reset_rotation': '重置旋转(&R)',
    'reset_flip': '重置翻转(&F)',
    'reset_crop': '重置裁剪(&P)',
    'reset_transforms': '重置全部变换(&A)',

    'normalize_height': '统一高度(&H)',
    'normalize_width': '统一宽度(&W)',
    'normalize_size': '统一面积大小(&S)',

    'arrange_natural': '自然排列 (按原位置)(&N)',
    'arrange_optimal': '紧凑自动排列(&O)',
    'arrange_random': '随机排列 (洗牌重排)(&R)',
    'arrange_horizontal': '水平排列 (按文件名)(&H)',
    'arrange_vertical': '垂直排列 (按文件名)(&V)',
    'arrange_square': '网格排列 (按文件名)(&S)',

    'annotate_image': '标注 / 编辑图片 (画笔·矩形·箭头)(&E)...',
    'restore_original_image': '还原编辑前原图(&R)',
    'change_opacity': '调整透明度(&O)...',
    'grayscale': '灰度显示(&G)',
    'trim_transparent_selected': '自动裁切透明边缘 (选中图片)(&T)',
    'trim_transparent_all': '自动裁切透明边缘 (全部图片)(&A)',
    'show_color_gamut': '显示色域图(&C)',
    'sample_color': '吸管取色 (按 S)',

    'settings': '偏好设置(&S)...',
    'keyboard_settings': '快捷键与鼠标(&K)...',
    'open_settings_dir': '打开配置文件夹(&O)',

    'help': '使用帮助(&H)',
    'about': '关于 TagRef(&A)',
    'debuglog': '查看调试日志(&D)',
}

UI_ZH = {
    'Settings': '偏好设置',
    '&Miscellaneous': '常规设置(&M)',
    '&Images && Arranging': '图片与排版(&I)',
    '&Import && Compression': '导入与压缩(&C)',
    'Max Resolution (Long Edge, px):': '导入最大分辨率（长边像素）：',
    'Images pasted from clipboard/web exceeding this long edge are smoothly downscaled with Lanczos (0 = unlimited).': '剪贴板/网页粘贴（如 Pixiv 复制原图）超过此长边时，用高锐度 Lanczos 算法等比缩放到此分辨率，保持超清不模糊（0 = 不限制）。',
    'Compression Size Threshold (KB):': '触发压缩的体积阈值 (KB)：',
    'Only apply compression preset when image exceeds this size in KB (0 = always apply).': '超过此体积（KB）才按下方档位压缩，未超过则保留近无损超清画质（0 = 全部按档位压缩）。',
    'Max Compressed Output Size (MB):': '压缩后单图最大体积上限 (MB)：',
    'Cap each saved image in asset_pool to at most this many MB (0 = unlimited). Adaptively adjusts quality to stay sharp.': '限制存入素材池的单张图片最大不超过多少 MB（0 = 不限制）。超限时会自动微调压缩率，尽量保持超清的同时严守上限。',
    'Compression Quality Preset:': '压缩画质档位（仅作用于粘贴/去重池，绝不改动本地原图）：',
    'Quality level used when saving pasted/imported images into asset_pool.': '剪贴板粘贴或导入图片存入素材池时的压缩档位（本地拖入的原文件不受影响）。',
    'Ultra HD (Recommended, WebP Q90)': '超清（推荐，WebP 质量 90，肉眼几乎无损）',
    'High Balanced (WebP Q82)': '高清均衡（WebP 质量 82，兼顾清晰与体积）',
    'Compact (WebP Q70)': '极致省空间（WebP 质量 70，体积最小）',
    'Lossless WebP (100% Pixel Exact)': '无损 WebP（100% 像素级无损，比 PNG 小）',
    'Auto-Trim Transparent Borders on Import:': '导入图片时自动裁切透明边缘：',
    'Automatically crop empty transparent margins on newly imported/pasted PNGs (non-destructive, can always restore via Crop).': '拖入或粘贴带透明背景的图片时，自动无损裁掉四周透明空白（随时可用 Ctrl+Shift+C 或重置裁剪恢复原图）。',
    'Auto-trim transparent borders': '导入时自动裁切透明区域',
    'Language / 语言:': '界面语言 / Language：',
    'Choose the interface language (applied immediately to menus).': '选择界面显示语言（切换后立即生效）。',
    'Auto-save existing board on close:': '关闭窗口时自动保存：',
    'Automatically save changes to the current .trf file when closing TagRef.': '关闭 TagRef（点右上角 × 或 Ctrl+Q）时，自动将改动静默保存到当前已打开的 .trf 文件中。',
    'Auto-save on close': '关闭时自动保存当前画布',
    'Confirm when closing an unsaved file:': '关闭未保存画布时提示确认：',
    'When about to close an unsaved file, should TagRef ask for confirmation?': '关闭或新建画布时，如果当前有未保存的改动，是否弹窗确认？',
    'Confirm when closing': '关闭前提醒保存',
    '&Tags && Notes': 'Tag 与备注(&T)',
    'Recent Tags Max Count:': '最近使用标签最大数量：',
    'Maximum number of recently used document tags kept and shown in the popup (1-100).': '文档标签模式弹窗中最多保留并显示的「最近使用」标签数量（1-100）。',
    'Recent Tags Visible Rows (before scroll):': '最近使用标签显示行数（超出滚动）：',
    'Maximum visible rows in the recent tags box; extra tags scroll inside it (1-12).': '最近使用标签区域最多直接显示的行数，超出部分自动出现滚动条（1-12）。',
    'Undo Toast Duration (seconds):': '删除标签撤销悬浮窗停留时间（秒）：',
    'How many seconds the clickable Undo popup stays visible after deleting a tag (1-15).': '删除标签后弹出的可点击「撤销」悬浮窗自动停留秒数（1-15）。',
    'Default Tag Proximity Radius (px):': '默认画布 Tag 吸附半径（像素）：',
    'Default adsorption radius used when creating new canvas Tags (120-50000).': '新建画布文字 Tag 时默认使用的吸附半径（120-50000 像素）。',
    'Canvas Tag Idle Opacity (%):': '平时画布 Tag 透明度（%）：',
    'Opacity of canvas Tags when Alt is not held (0 = hidden, 100 = always visible).': '未按住 Alt 时画布文字 Tag 的透明度（0 = 隐藏，100 = 常亮）。',
    'Document Note Idle Opacity (%):': '文档备注悬浮条平时透明度（%）：',
    'Opacity of floating note caption above images before hovering the note text (0-100).': '文档标签模式下图片悬浮备注条的平时透明度，选中后鼠标悬浮文字上自动变 100% 不透明。',
    'Document Note Position:': '文档备注悬浮条默认位置：',
    'Where the floating note caption appears relative to the image.': '文档标签模式下备注条相对图片的默认显示位置。',
    'Outside Top': '外上方',
    'Outside Bottom': '外下方',
    'Inside Top': '内上方',
    'Inside Bottom': '内下方',
    'Default Arrange Method:': '默认批量排版方式：',
    'How images are arranged when inserted in batch': '批量拖入或插入多张图片时的默认排列方式',
    'Optimal': '紧凑排列 (Optimal)',
    'Horizontal (by filename)': '水平排列 (按文件名)',
    'Vertical (by filename)': '垂直排列 (按文件名)',
    'Square (by filename)': '网格排列 (按文件名)',
    'Image Storage Format:': '内嵌图片格式（仅便携/内嵌模式生效）：',
    'How images are stored inside embedded files. Changes will only take effect on newly saved images.': '默认已启用超省空间路径引用与 WebP 去重池；此项仅在切换为传统内嵌模式时生效。',
    'Best Guess': '智能选择',
    'Always PNG': '总是 PNG（无损但体积大）',
    'Always JPG': '总是 JPG（体积小，无透明通道）',
    'Arrange Gap:': '排版间距：',
    'The gap between images when using arrange actions.': '使用自动排版功能时图片之间的像素间距。',
    'Maximum Image Size:': '单图最大解码内存 (MB)：',
    'The maximum image size that can be loaded (in megabytes). Set to 0 for no limitation.': '允许加载单张图片的最大内存限制（MB），设为 0 表示不限制。',
    'Restore Defaults': '恢复默认设置',
    'Close': '关闭',
}


def current_language() -> str:
    return BeeSettings().valueOrDefault('General/language')


def is_zh() -> bool:
    return current_language() == 'zh_CN'


def tr_menu(en_title: str) -> str:
    if is_zh():
        return MENU_ZH.get(en_title, en_title)
    return en_title


def tr_action(action_id: str, en_text: str) -> str:
    if is_zh():
        return ACTION_ZH.get(action_id, en_text)
    return en_text


def tr_ui(en_text: str) -> str:
    if is_zh():
        return UI_ZH.get(en_text, en_text)
    return en_text
