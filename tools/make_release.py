"""把 PyInstaller 产物组装成可分发目录并压缩。

产物结构：
    译界/
      译界.exe
      _internal/            (PyInstaller onedir 运行时)
      使用说明.html
      安装到桌面.bat
      首次使用请看这里.txt
"""
import os
import shutil
import sys
import zipfile

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIST = os.path.join(PROJ, 'dist', '译界')
RELEASE = os.path.join(PROJ, 'release')
STAGE = os.path.join(PROJ, 'build', 'stage', '译界')
VERSION = '3.0.0'
# 交付目录：压缩包与说明书放在同一个文件夹，方便整体拷走
OUT_DIR = os.path.join(PROJ, '发布', f'译界-TransLens-v{VERSION}')
# 压缩包名直接提示「先看使用说明」，减少对方不看文档就被拦截吓退的情况
ZIP_PATH = os.path.join(OUT_DIR, f'译界-TransLens-v{VERSION}-便携版-先看使用说明.zip')

# 需要一起放进发布目录的附属文件
EXTRAS = ['使用说明.html', '安装到桌面.bat']

# 压缩包内优先排在最前面的文件（资源管理器解压后按名称/顺序展示）
PRIORITY = ['使用说明.html', '首次使用请看这里.txt', '安装到桌面.bat']


def main():
    if not os.path.isdir(DIST):
        sys.exit(f'没有找到打包产物：{DIST}')

    exe = os.path.join(DIST, '译界.exe')
    if not os.path.exists(exe):
        sys.exit(f'没有找到可执行文件：{exe}')

    # 1. 组stage目录
    if os.path.isdir(STAGE):
        shutil.rmtree(STAGE)
    os.makedirs(os.path.dirname(STAGE), exist_ok=True)
    shutil.copytree(DIST, STAGE)

    for name in EXTRAS:
        src = os.path.join(RELEASE, name)
        if not os.path.exists(src):
            sys.exit(f'缺少附属文件：{src}')
        shutil.copy2(src, os.path.join(STAGE, name))

    # 2. 放一份极简引导（防用户不看 html）
    guide = os.path.join(STAGE, '首次使用请看这里.txt')
    # newline='' 保证 \r\n 原样写入，否则 Windows 会把 \n 再转一次，空行翻倍
    with open(guide, 'w', encoding='utf-8-sig', newline='') as f:
        f.write(
            '译界 TransLens v%s\r\n'
            '========================================\r\n\r\n'
            '★★★ 第一次打开被 Windows 拦截？先看这段 ★★★\r\n\r\n'
            '这不是病毒。软件没有购买代码签名证书，Windows 对\r\n'
            '「从网上下载、又查不到发布者」的程序会先拦一下。\r\n\r\n'
            '最省事的做法：\r\n'
            '  解压之前，右键压缩包 → 属性 → 勾选最下方的\r\n'
            '  「解除锁定」→ 确定，然后再解压。\r\n\r\n'
            '已经解压了：\r\n'
            '  右键 译界.exe → 属性 → 勾「解除锁定」→ 确定。\r\n\r\n'
            '  蓝色窗口「Windows 已保护你的电脑」：点「更多信息」\r\n'
            '  再点「仍要运行」即可，只是提醒，不是报毒。\r\n\r\n'
            '带图解的完整说明见「使用说明.html」第一节。\r\n\r\n'
            '----------------------------------------\r\n\r\n'
            '第一次使用，按这两步走：\r\n\r\n'
            '  1) 双击「安装到桌面.bat」→ 桌面会出现「译界」图标\r\n'
            '  2) 双击桌面「译界」启动\r\n\r\n'
            '想先看功能说明：双击「使用说明.html」，用浏览器打开。\r\n'
            '软件首次启动也会自动弹出这份说明。\r\n\r\n'
            '注意：\r\n'
            '  · 不要把「译界.exe」单独拷走，它必须和 _internal 文件夹在一起。\r\n'
            '  · 换电脑或挪动文件夹后，重新双击一次「安装到桌面.bat」即可。\r\n'
            % VERSION
        )

    # 3. 压缩（UTF-8 文件名标志，Win10/11 自带解压可正确显示中文）
    os.makedirs(OUT_DIR, exist_ok=True)
    if os.path.exists(ZIP_PATH):
        os.remove(ZIP_PATH)
    count = 0
    written = set()
    with zipfile.ZipFile(ZIP_PATH, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        # 说明文件先入包，解压后一眼能看到
        for name in PRIORITY:
            full = os.path.join(STAGE, name)
            if os.path.exists(full):
                zf.write(full, os.path.join(os.path.basename(STAGE), name))
                written.add(name)
                count += 1
        for root, dirs, files in os.walk(STAGE):
            for name in files:
                if root == STAGE and name in written:
                    continue
                full = os.path.join(root, name)
                rel = os.path.relpath(full, os.path.dirname(STAGE))
                zf.write(full, rel)
                count += 1

    size = os.path.getsize(ZIP_PATH) / (1024 * 1024)
    print(f'打包完成：{ZIP_PATH}')
    print(f'  文件数：{count}')
    print(f'  压缩包：{size:.1f} MB')

    # 4. 说明书在交付目录里再放一份，与压缩包并列（不用解压就能看）
    manual = os.path.join(RELEASE, '使用说明.html')
    if os.path.exists(manual):
        shutil.copy2(manual, os.path.join(OUT_DIR, '使用说明.html'))
        print(f'  说明书：{os.path.join(OUT_DIR, "使用说明.html")}')
    print(f'交付目录：{OUT_DIR}')


if __name__ == '__main__':
    main()
