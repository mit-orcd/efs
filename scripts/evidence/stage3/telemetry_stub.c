/* Fixture-only telemetry sink; keeps Linux-only log_ts out of macOS builds. */
#include "efs/telemetry.h"
#include <stdarg.h>
#include <stdio.h>
void efs_telemetry_log(int critical, const char *format, ...)
{
    (void)critical;
    va_list args;
    va_start(args, format);
    vfprintf(stderr, format, args);
    va_end(args);
}
