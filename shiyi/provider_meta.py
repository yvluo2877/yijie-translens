"""翻译源元数据（轻量模块，不依赖 requests / numpy）。

设置界面、首次引导只需要各翻译源的名称 / 说明 / 是否需要密钥；
把元数据单独拆出来，避免启动时为了显示「翻译源」页就把整套翻译模块
（requests、线程池……）提前导入。
"""

PROVIDER_META = {
    'ai': {
        'name': 'AI 翻译', 'needs_key': True,
        'desc': '翻译质量最佳，支持上下文理解。需配置 API Key / 模型 / 地址',
    },
    'baidu': {
        'name': '百度翻译', 'needs_key': True,
        'desc': '国内速度快，需注册 AppID/密钥，免费额度 1万字符/月',
    },
    'youdao': {
        'name': '有道翻译', 'needs_key': True,
        'desc': '国内稳定，免费额度 48万字符/月，需注册 AppID/密钥',
    },
    'deepl': {
        'name': 'DeepL', 'needs_key': True,
        'desc': '翻译质量最高，适合长文/文学，需注册 API Key，免费 50万字符/月',
    },
    'mymemory': {
        'name': 'MyMemory 免费', 'needs_key': False,
        'desc': '无需配置即用，速度一般，适合快速体验（每日有额度限制）',
    },
    'google_free': {
        'name': 'Google 免费（需代理）', 'needs_key': False,
        'desc': '翻译质量好，但国内不可用，需自备代理。仅在能访问 Google 时选择',
    },
}
