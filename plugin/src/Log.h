#pragma once
#include <string>

// Tiny append-only log next to the .asi (gsm-sa.log). Truncated each game start.
namespace gsm::log {
void Init(const std::wstring& path);
void Write(const char* fmt, ...);
}

#define GSM_LOG(...) ::gsm::log::Write(__VA_ARGS__)
