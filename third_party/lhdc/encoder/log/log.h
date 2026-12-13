/* Android's log macros, for the LHDC encoder's C wrapper (lhdcv5BT_enc.c) built outside Android by huginn-lhdc:
 * the encoder's messages go to standard error, where PipeWire's journal picks them up. */
#pragma once
#include <stdio.h>

#ifndef LOG_TAG
#define LOG_TAG "lhdcv5"
#endif

#define HUGINN_ALOG(level, ...) do { fprintf(stderr, "%s: %s: ", LOG_TAG, level); fprintf(stderr, __VA_ARGS__); fputc('\n', stderr); } while (0)
#define ALOGE(...) HUGINN_ALOG("E", __VA_ARGS__)
#define ALOGW(...) HUGINN_ALOG("W", __VA_ARGS__)
#define ALOGI(...) HUGINN_ALOG("I", __VA_ARGS__)
#define ALOGD(...) do { } while (0)                     /* (debug chatter: not for the journal) */
