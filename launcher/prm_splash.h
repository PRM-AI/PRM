/* PRM 启动动画：exe 启动器（onefile 父进程）里的分层窗口播放器 */
#pragma once
#ifdef _WIN32
#ifndef PRM_TEST
#include <windows.h>
#endif
int  prm_splash_boot(void);                  /* wWinMain 第一行调用；返回 1 = 只是预览动画，直接退出 */
void prm_splash_progress(int stage, float v);/* stage 0~6，v 为总进度 0~1 */
void prm_splash_close(void);                 /* 立即收起（子进程退出 / 出错时） */
#endif
