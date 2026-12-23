#!/bin/bash
# 在 Linux 上重新编译启动器 prm_launcher.exe。
# 需要 mingw-w64（x86_64-w64-mingw32-gcc-posix、windres）、python3 和 PyInstaller 6.22.3 源码包，先打补丁：
#   cd pyinstaller-6.22.3 && patch -p1 < 本目录/bootloader.patch
# 用法：bash build_launcher.sh /路径/pyinstaller-6.22.3
set -e
F=$(cd "$(dirname "$0")" && pwd); B=$(cd "$1" && pwd)/bootloader; CC=x86_64-w64-mingw32-gcc-posix
cp "$F/prm_splash.h" "$B/src/"
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
cd "$F"
$CC -O3 -w -D_WIN32_WINNT=0x0A00 -DUNICODE -I"$B/zlib" -c prm_splash.c -o "$T/prm_splash.o"
x86_64-w64-mingw32-windres prm.rc "$T/prm_res.o"
cd "$B"
# waf 不认识 prm_splash，最后一步链接必然报“未定义符号”，忽略即可；下面用它编好的目标文件重新链接
CC=$CC python3 ./waf distclean configure --target-arch=64bit build_releasew > "$T/waf.log" 2>&1 || true
[ -n "$(find build/releasew -name '*.o')" ] || { cat "$T/waf.log"; exit 1; }
$CC -O2 -municode -mwindows -s -static -Wl,--stack,2000000 -o "$F/prm_launcher.exe" $(find build/releasew -name '*.o' | sort) \
    "$T/prm_splash.o" "$T/prm_res.o" -lcomctl32 -lgdi32 -ladvapi32 -lshell32 -luser32 -lkernel32 -lm
ls -l "$F/prm_launcher.exe"
