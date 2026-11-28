"""User-facing metadata shared by the native catalog and offline review workbench."""

ASSET_VERSION = 'v0.13 · 内置动作（12 组）'
CATALOG = {
    'idle': {'label': '待机', 'automatic': '普通待机循环', 'limit': '单次播放后回到默认待机。'},
    'headClick': {'label': '摸头回应', 'automatic': '仅手动点击', 'limit': '保留关键帧原有表情。'},
    'bodyClick': {'label': '身体互动', 'automatic': '仅手动点击', 'limit': '仅播放动作，不改变人物位置。'},
    'happy': {'label': '开心', 'automatic': '随机动作 / 专注结束 / 完成便签', 'limit': '只播放一次，不循环庆祝。'},
    'adjustGlasses': {'label': '扶眼镜', 'automatic': '随机动作 / 开始专注', 'limit': '单次播放后回到默认待机。'},
    'walk': {'label': '侧身步态', 'automatic': '开启自动散步后', 'limit': '图鉴原地播一轮并停步，不自动移动。'},
    'sleep': {'label': '坐下与打盹', 'automatic': '闲置后自动打盹', 'limit': '图鉴播放进入、一轮打盹与站起，不维持睡眠。'},
    'peek': {'label': '边缘探头', 'automatic': '贴边时循环', 'limit': '图鉴只看姿态；桌面贴边锁定时保留握点。'},
    'focusSit': {'label': '安静陪坐看书', 'automatic': '专注计时中自动陪坐', 'limit': '睁眼捧书陪读，区别于闭眼打盹；含坐下/起立过渡。'},
    'notice': {'label': '鼠标靠近注视', 'automatic': '鼠标靠近约 2 秒后', 'limit': '按指针方向轻注视；贴边与勿扰时自动抑制。'},
    'drinkTea': {'label': '悠闲喝热茶', 'automatic': '随机小动作 / 喝水提醒', 'limit': '捧杯小啜一次后回到待机。'},
    'wave': {'label': '挥手打招呼', 'automatic': '启动问候 / 随机小动作', 'limit': '轻轻挥手一次后回到待机。'},
}
ROLE_TRIGGERS = {'notice': '鼠标靠近约 2 秒后', 'focus_sit': '专注计时中', 'random': '随机动作变体'}


def catalog_entries(library):
    """Built-in entries plus loaded pack actions, each with a visible version source."""
    entries = {}
    for action, spec in CATALOG.items():
        if action in library.frames:
            source = library.sources.get(action, 'builtin')
            entries[action] = {**spec, 'source': ASSET_VERSION if source == 'builtin' else f'{source}（替换内置）'}
    for action, meta in library.meta.items():
        if not meta.get('pack') or action in entries or action.endswith(('Enter', 'Exit')) and not meta.get('role'):
            continue
        entries[action] = {'label': meta.get('label', action)[:20],
                           'automatic': ROLE_TRIGGERS.get(meta.get('role'), '仅手动播放'),
                           'limit': meta.get('note') or '动作包内容，已通过尺寸与引用校验。',
                           'source': '动作包 · ' + library.sources.get(action, '')}
    return entries
